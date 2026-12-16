#!/usr/bin/env python3
"""LoRA fine-tuning with Ray Train + Hugging Face Transformers + PEFT (shared by UC33 and UC34).

Runs as the entrypoint of a KubeRay RayJob (distributed DDP across GPU workers), or with --no-ray
for a single process (debugging on one GPU or a laptop with a tiny model).

Data: JSONL with {"messages": [...]} chat examples; loss is masked to the final assistant turn.
Output: a PEFT adapter directory (adapter_config.json + adapter_model.safetensors) that vLLM can
load with --enable-lora --lora-modules <name>=<dir>.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def load_jsonl(path: str) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]


def build_dataset(tokenizer, rows, max_len):
    from datasets import Dataset

    def encode(ex):
        msgs = ex["messages"]
        prompt = tokenizer.apply_chat_template(msgs[:-1], tokenize=False, add_generation_prompt=True)
        full = tokenizer.apply_chat_template(msgs, tokenize=False)
        p_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
        f_ids = tokenizer(full, add_special_tokens=False, truncation=True, max_length=max_len)["input_ids"]
        labels = [-100] * min(len(p_ids), len(f_ids)) + f_ids[len(p_ids):]
        return {"input_ids": f_ids, "attention_mask": [1] * len(f_ids), "labels": labels[: len(f_ids)]}

    return Dataset.from_list([{"messages": r["messages"]} for r in rows]).map(encode, remove_columns=["messages"])


def train_func(cfg: dict) -> None:
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import (AutoModelForCausalLM, AutoTokenizer, DataCollatorForSeq2Seq, Trainer,
                              TrainingArguments)

    tok = AutoTokenizer.from_pretrained(cfg["base_model"])
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(
        cfg["base_model"], torch_dtype=torch.bfloat16 if torch.cuda.is_available() else torch.float32)
    model = get_peft_model(model, LoraConfig(
        r=cfg["lora_r"], lora_alpha=cfg["lora_alpha"], lora_dropout=0.05, task_type="CAUSAL_LM",
        target_modules=cfg["target_modules"].split(",")))
    model.print_trainable_parameters()

    train_ds = build_dataset(tok, load_jsonl(cfg["train"]), cfg["max_len"])
    eval_ds = build_dataset(tok, load_jsonl(cfg["eval"]), cfg["max_len"]) if cfg.get("eval") else None
    args = TrainingArguments(
        output_dir=os.path.join(cfg["output_dir"], "checkpoints"),
        per_device_train_batch_size=cfg["batch_size"], gradient_accumulation_steps=cfg["grad_accum"],
        num_train_epochs=cfg["epochs"], learning_rate=cfg["lr"], lr_scheduler_type="cosine",
        warmup_ratio=0.05, logging_steps=5, save_strategy="no",
        eval_strategy="epoch" if eval_ds is not None else "no",
        bf16=torch.cuda.is_available(), report_to="none", ddp_find_unused_parameters=False,
        gradient_checkpointing=cfg["grad_ckpt"],
    )
    trainer = Trainer(model=model, args=args, train_dataset=train_ds, eval_dataset=eval_ds,
                      data_collator=DataCollatorForSeq2Seq(tok, padding=True, label_pad_token_id=-100))
    if cfg["use_ray"]:
        from ray.train.huggingface.transformers import RayTrainReportCallback, prepare_trainer
        trainer.add_callback(RayTrainReportCallback())
        trainer = prepare_trainer(trainer)
    trainer.train()
    if trainer.is_world_process_zero():
        out = Path(cfg["output_dir"]) / cfg["adapter_name"]
        trainer.model.save_pretrained(out)
        tok.save_pretrained(out)
        (out / "training_meta.json").write_text(json.dumps(
            {k: v for k, v in cfg.items() if k != "use_ray"}, indent=2))
        print(f"adapter saved to {out}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-model", default=os.environ.get("BASE_MODEL", "ibm-granite/granite-3.1-2b-instruct"))
    ap.add_argument("--train", required=True)
    ap.add_argument("--eval")
    ap.add_argument("--output-dir", default="/mnt/output")
    ap.add_argument("--adapter-name", default="acme-it")
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--grad-accum", type=int, default=2)
    ap.add_argument("--max-len", type=int, default=1024)
    ap.add_argument("--lora-r", type=int, default=16)
    ap.add_argument("--lora-alpha", type=int, default=32)
    ap.add_argument("--target-modules", default="q_proj,k_proj,v_proj,o_proj")
    ap.add_argument("--grad-ckpt", action="store_true")
    ap.add_argument("--num-workers", type=int, default=int(os.environ.get("NUM_WORKERS", "1")))
    ap.add_argument("--no-ray", action="store_true")
    a = ap.parse_args()
    cfg = {k: v for k, v in vars(a).items() if k not in ("no_ray", "num_workers")}
    cfg["use_ray"] = not a.no_ray

    if a.no_ray:
        train_func(cfg)
        return
    import ray
    from ray.train import RunConfig, ScalingConfig
    from ray.train.torch import TorchTrainer
    ray.init()
    use_gpu = bool(ray.cluster_resources().get("GPU", 0))
    result = TorchTrainer(
        train_func, train_loop_config=cfg,
        scaling_config=ScalingConfig(num_workers=a.num_workers, use_gpu=use_gpu),
        run_config=RunConfig(storage_path=os.path.join(a.output_dir, "ray-results"), name=a.adapter_name),
    ).fit()
    print("ray result:", result.metrics)


if __name__ == "__main__":
    main()
