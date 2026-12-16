# Evaluation datasets

| File | Used by | Format |
|---|---|---|
| `classification.jsonl` | UC11 accuracy gate (macro F1) | `{text, label}`, 60 rows, 5 balanced labels |
| `classification_labels.json` | UC11 | task text, label list, label descriptions (used in the prompt) |
| `tools.json` | UC14 | OpenAI `tools` array (6 banking tools) |
| `tool_calling.jsonl` | UC14 | `{prompt, expected_tool (null = no tool), expected_args, arg_match}`. `arg_match` overrides exact matching per arg, e.g. `"contains_any:a,b"` |
| `reasoning.jsonl` | UC14 | `{question, answer}` short-answer arithmetic and logic, exact match after normalisation |
