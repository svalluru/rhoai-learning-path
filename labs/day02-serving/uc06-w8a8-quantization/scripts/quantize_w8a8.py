#!/usr/bin/env python3
"""W8A8 INT8 quantization with llm-compressor (SmoothQuant + GPTQ).

Runs inside the quantize Job (GPU). Weights and activations become INT8; SmoothQuant first migrates
activation outliers into the weights so activation quantization loses less accuracy.
"""
import argparse
import os

from datasets import load_dataset
from llmcompressor import oneshot
from llmcompressor.modifiers.quantization import GPTQModifier
from llmcompressor.modifiers.smoothquant import SmoothQuantModifier
from transformers import AutoModelForCausalLM, AutoTokenizer


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default=os.environ.get("MODEL_HF_ID", "ibm-granite/granite-3.1-8b-instruct"))
    ap.add_argument("--output", default="/models/granite-w8a8")
    ap.add_argument("--samples", type=int, default=256)   # 256 x 2048 tokens fits an L4 (24 GB)
    ap.add_argument("--seq-len", type=int, default=2048)
    ap.add_argument("--smoothing", type=float, default=0.8)
    ap.add_argument("--device-map", default=None,
                    help="default: load on CPU and let llm-compressor's sequential pipeline onload one "
                         "layer at a time to the GPU (an 8B model in bf16 + calibration would not fit a 24 GB L4)")
    a = ap.parse_args()

    # VERIFY: sequential onloading is the default GPTQ pipeline in llm-compressor >= 0.6 (the version in the
    # RHOAI runtime-pytorch-llmcompressor image); if the job OOMs, lower --samples or --seq-len.
    model = AutoModelForCausalLM.from_pretrained(a.model, torch_dtype="auto", device_map=a.device_map)
    tok = AutoTokenizer.from_pretrained(a.model)

    ds = load_dataset("HuggingFaceH4/ultrachat_200k", split=f"train_sft[:{a.samples}]").shuffle(seed=42)
    ds = ds.map(lambda ex: {"text": tok.apply_chat_template(ex["messages"], tokenize=False)})
    ds = ds.map(lambda ex: tok(ex["text"], padding=False, max_length=a.seq_len, truncation=True,
                               add_special_tokens=False), remove_columns=ds.column_names)

    recipe = [
        SmoothQuantModifier(smoothing_strength=a.smoothing),
        GPTQModifier(targets="Linear", scheme="W8A8", ignore=["lm_head"]),
    ]
    oneshot(model=model, dataset=ds, recipe=recipe, max_seq_length=a.seq_len,
            num_calibration_samples=a.samples)

    model.save_pretrained(a.output, save_compressed=True)
    tok.save_pretrained(a.output)
    print(f"saved quantized model to {a.output}")


if __name__ == "__main__":
    main()
