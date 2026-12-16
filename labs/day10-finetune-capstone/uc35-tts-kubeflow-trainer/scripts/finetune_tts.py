#!/usr/bin/env python3
"""Fine-tune SpeechT5 TTS for a new language (reference script for UC35, runs inside the TrainJob).

Pipeline (the part to understand even without audio data):
  1. Load (text, audio) pairs for one language (VoxPopuli by default), resample to 16 kHz.
  2. Normalise text to characters the SpeechT5 tokenizer knows (new languages often need a
     character-mapping step; unknown chars become <unk> and the model mumbles).
  3. Compute an x-vector speaker embedding per utterance (speechbrain) -> conditions the voice.
  4. Targets are log-mel spectrograms produced by the processor; the HiFi-GAN vocoder is not trained.
  5. Seq2SeqTrainer with a reduction-factor-aware collator.
"""
from __future__ import annotations

import argparse
import os
from dataclasses import dataclass

import torch


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--language", default="nl")
    ap.add_argument("--dataset-dir", default="facebook/voxpopuli", help="local dir or HF dataset id")
    ap.add_argument("--model-dir", default="microsoft/speecht5_tts", help="local dir or HF model id")
    ap.add_argument("--output-dir", default="/mnt/output/speecht5")
    ap.add_argument("--max-steps", type=int, default=4000)
    ap.add_argument("--max-samples", type=int, default=20000)
    a = ap.parse_args()

    from datasets import Audio, load_dataset
    from speechbrain.inference.speaker import EncoderClassifier
    from transformers import (Seq2SeqTrainer, Seq2SeqTrainingArguments, SpeechT5ForTextToSpeech,
                              SpeechT5Processor)

    src = a.dataset_dir          # a local directory or a Hugging Face dataset id (load_dataset takes both)
    ds = load_dataset(src, a.language, split="train")
    ds = ds.cast_column("audio", Audio(sampling_rate=16000)).select(range(min(a.max_samples, len(ds))))

    model_src = a.model_dir      # a local directory or a Hugging Face model id
    processor = SpeechT5Processor.from_pretrained(model_src)
    model = SpeechT5ForTextToSpeech.from_pretrained(model_src)
    model.config.use_cache = False

    # Step 2: character normalisation for chars missing from the tokenizer vocab.
    vocab = set(processor.tokenizer.get_vocab())
    replacements = {"à": "a", "ç": "c", "è": "e", "ë": "e", "í": "i", "ï": "i", "ö": "o", "ü": "u"}

    def clean(t: str) -> str:
        t = t.lower()
        for k, v in replacements.items():
            t = t.replace(k, v)
        return "".join(c if c in vocab or c == " " else "" for c in t)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    spk = EncoderClassifier.from_hparams(source="speechbrain/spkrec-xvect-voxceleb", run_opts={"device": device},
                                         savedir="/tmp/spkrec")

    def prepare(ex):
        audio = ex["audio"]
        out = processor(text=clean(ex["normalized_text"]), audio_target=audio["array"],
                        sampling_rate=audio["sampling_rate"], return_attention_mask=False)
        out["labels"] = out["labels"][0]
        with torch.no_grad():
            emb = spk.encode_batch(torch.tensor(audio["array"]).unsqueeze(0))
            emb = torch.nn.functional.normalize(emb, dim=2).squeeze().cpu().numpy()
        out["speaker_embeddings"] = emb
        return out

    ds = ds.map(prepare, remove_columns=ds.column_names)
    ds = ds.filter(lambda x: len(x["input_ids"]) < 200)
    split = ds.train_test_split(test_size=0.05, seed=0)

    @dataclass
    class Collator:
        def __call__(self, feats):
            inp = processor.pad(input_ids=[{"input_ids": f["input_ids"]} for f in feats],
                                labels=[{"input_values": f["labels"]} for f in feats], return_tensors="pt")
            inp["labels"] = inp["labels"].masked_fill(inp.decoder_attention_mask.unsqueeze(-1).ne(1), -100)
            del inp["decoder_attention_mask"]
            rf = model.config.reduction_factor
            if rf > 1:
                L = inp["labels"].shape[1] - inp["labels"].shape[1] % rf
                inp["labels"] = inp["labels"][:, :L]
            inp["speaker_embeddings"] = torch.tensor([f["speaker_embeddings"] for f in feats])
            return inp

    args = Seq2SeqTrainingArguments(
        output_dir=a.output_dir, per_device_train_batch_size=8, gradient_accumulation_steps=4,
        learning_rate=1e-5, warmup_steps=500, max_steps=a.max_steps, gradient_checkpointing=True,
        fp16=torch.cuda.is_available(), eval_strategy="steps", eval_steps=1000, save_steps=1000,
        per_device_eval_batch_size=4, report_to="none", label_names=["labels"], load_best_model_at_end=True,
        greater_is_better=False)
    trainer = Seq2SeqTrainer(model=model, args=args, train_dataset=split["train"], eval_dataset=split["test"],
                             data_collator=Collator(), processing_class=processor)
    trainer.train()
    trainer.save_model(a.output_dir)
    processor.save_pretrained(a.output_dir)
    print("saved", a.output_dir)


if __name__ == "__main__":
    main()
