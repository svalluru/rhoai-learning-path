# UC34 — A small specialized model for structured outputs

**Goal:** follow the Atos approach. Fine-tune a 2B model to turn noisy alert text into a strict
`IncidentTriage` JSON record, then compare it with an 8B general model, with and without vLLM
structured decoding, on accuracy and cost.

## Layout
| Path | Purpose |
|---|---|
| `data/incident_schema.json` | Target JSON schema (enums for service, severity, component, action and priority) |
| `scripts/make_dataset.py` | 300 training and 60 eval alerts. Labels come straight from the scenario that generated each alert, so ground truth is exact |
| `train-config.env` | Overrides for the shared UC33 Ray and PEFT pipeline (adapter `acme-incident`) |
| `scripts/eval_structured.py` | Parse rate, schema-valid rate, exact-record and per-field accuracy, latency, and estimated $ per 1k requests |

## Walkthrough

`./run.sh` prepares the config (namespaces, Secrets from `.env`, rendered manifests in `rendered/`, image builds) and prints the steps below; run them yourself from the repo root. `./run.sh --auto` prepares and runs every step.

1. **Look at the schema and data**
   `cat data/incident_schema.json`
   300/60 alerts, exact labels.

2. **Train acme-incident (UC33 RayJob)**
   `oc apply -f rendered/20-rayjob-acme-incident.yaml`
   1 GPU, 2 epochs.

3. **Wait for training**
   `oc get rayjob lora-acme-incident`
   

4. **Copy the adapter**
   `../uc33-lora-ray/scripts/copy_adapter.sh acme-incident`
   

5. **Register it on the UC33 vLLM**
   `oc patch isvc granite-3-1-2b-instruct-lora --type=json --patch-file rendered/isvc-patch.json`
   One base model serves base, acme-it and acme-incident.

6. **Compare five targets**
   `python scripts/eval_structured.py ...`
   2B base / 2B+LoRA / 2B+LoRA+guided vs llama-scout-17b plain/guided (the remote 'large model': 100% schema-valid in both modes on a live 5-sample check).

## The five targets
| Target | Shows |
|---|---|
| 2b-base, plain | How far prompting alone gets a small model |
| 2b-lora, plain | Gain from fine-tuning, so the model learns the label rules (for example "critical means P1") |
| 2b-lora, guided | Fine-tuning plus a grammar: parse rate fixed at 1.0 |
| 8b-base, plain | The large general model with prompting only |
| 8b-guided | The large model with structured decoding, the strongest no-training baseline |

Structured decoding guarantees *valid* JSON, not *correct* JSON. Exact-record accuracy is where
fine-tuning pays off. The cost column is an upper bound (one request at a time). The ratio between
the 2B and 8B models is what matters: the 2B model typically matches or beats the 8B on this narrow
task at a fraction of the GPU time per request.

## VERIFY
- Resolved: `response_format: json_schema` works through the remote endpoint (live check) and on the RHOAI vLLM image (v0.24 runtime).

<!-- ui-walkthrough:start -->
## UI walkthrough

Follow these in the browser to see what the lab built. Replace `${APPS_DOMAIN}` with your cluster's apps domain (`common/detect-cluster.sh` writes it to `common/env.local.sh`); the generated `lab-guide.html` shows the links resolved.

1. **Terminal (repo root):** After UC33: run the structured-output evaluation.
   - What this step does: Measures how reliably a small fine-tuned model returns valid JSON compared with a larger general model.
   - Input:

     ```bash
     Run steps from labs/day10-finetune-capstone/uc34-structured-outputs/README.md
     ```

   - Expect: Not run on the lab cluster. With the remote Scout baseline, plain and guided decoding were 100% schema-valid on 5 samples.

<!-- ui-walkthrough:end -->
