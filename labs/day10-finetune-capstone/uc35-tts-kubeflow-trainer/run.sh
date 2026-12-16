#!/usr/bin/env bash
# UC35 (walkthrough): fine-tune SpeechT5 text-to-speech for another language with a Kubeflow Trainer v2
# TrainJob on the RHOAI `torch-distributed` runtime. Reading + rendering is the lab; submitting is optional
# (1 GPU for ~1-2 h, downloads the VoxPopuli audio dataset).
#   ./run.sh          prepare (render) + print the walkthrough
#   ./run.sh --auto   also submit the TrainJob
source "$(cd "$(dirname "$0")/../../.." && pwd)/common/lib.sh"
lab_mode "$@"
HERE="$(cd "$(dirname "$0")" && pwd)"; U="$(rel "$HERE")"
cd "$REPO_ROOT"
export TTS_LANG="${TTS_LANG:-nl}"
export TTS_DATASET="${TTS_DATASET:-facebook/voxpopuli}"
export TTS_BASE_MODEL="${TTS_BASE_MODEL:-microsoft/speecht5_tts}"
export TTS_MAX_STEPS="${TTS_MAX_STEPS:-4000}"
export TRAINING_RUNTIME="${TRAINING_RUNTIME:-torch-distributed}"   # exists on this cluster (CUDA torch, RH image)
require_login
need_capability HAS_TRAINJOB "Kubeflow Trainer v2 (TrainJob)" "Set trainer: Managed in the DataScienceCluster."
R="$(render_dir "$HERE/manifests")"; RR="$(rel "$R")"

step_sh "See which training runtimes the platform offers" \
  "ClusterTrainingRuntimes are the platform team's blueprints: image, torchrun policy, replicated jobs. RHOAI ships torch-distributed (CUDA), -cpu, -rocm and training-hub variants. A TrainJob only says which runtime + what to run." \
  "oc get clustertrainingruntimes; oc get clustertrainingruntime ${TRAINING_RUNTIME} -o yaml | sed -n '/^spec:/,\$p' | head -40"

step_sh "Read the TrainJob and the training script" \
  "trainer.command installs the audio deps and runs finetune_tts.py: VoxPopuli (${TTS_LANG}) -> SpeechT5Processor tokenisation, x-vector speaker embeddings (speechbrain), Seq2SeqTrainer. podTemplateOverrides mounts the code ConfigMap and an output PVC into the runtime's 'node' job." \
  "cat $RR/20-trainjob.yaml; sed -n '1,60p' $U/scripts/finetune_tts.py"

step_sh "Validate the TrainJob against the cluster without creating it" \
  "Server-side dry run: the API server checks the TrainJob schema and the runtime reference." \
  "oc create configmap tts-finetune-code -n ${NS_TRAINING} --from-file=$U/scripts/finetune_tts.py --dry-run=client -o yaml > $RR/tts-code-cm.yaml; oc apply --dry-run=server -f $RR/20-trainjob.yaml -n ${NS_TRAINING} 2>&1 || echo '(namespace ${NS_TRAINING} must exist: it is created by UC33)'"

step_sh "Optional: submit it (1 GPU, ~1-2 h)" \
  "Creates the PVC, code ConfigMap and TrainJob; the controller creates a JobSet with one 'node' pod. Watch trainjob/jobset/pods; the model lands in tts-output:/speecht5-${TTS_LANG}." \
  "oc apply -f $RR/10-pvc.yaml -f $RR/tts-code-cm.yaml -f $RR/20-trainjob.yaml && oc get trainjob,jobset,pods -n ${NS_TRAINING} -l app=tts-finetune"
