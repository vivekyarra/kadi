# How Kadi uses Patram 1.5

Model: [`bharatgenai/Patram1.5-7B`](https://huggingface.co/bharatgenai/Patram1.5-7B), Apache-2.0, gated. Accept its terms with your own account first.

## Three uses

1. **Read a page.** `PageReader.page_fields` sends one image and a list of fields. Patram returns one JSON object. A missing field must be `NOT_ON_PAGE`; one that cannot be read must be `UNREADABLE`. Broken or partial JSON counts as unreadable and is never repaired.
2. **Prove a value.** For batch, quantity, seller, original maker, seal, DEG and EG, Kadi sends the printed row again after hiding the value, changing it, enlarging it, or hiding something unrelated. The answer must vanish, follow the change, agree, and stay.
3. **Agree with a second reader.** OCR locates each value on the page. If Patram and OCR read different values, a person decides.

Patram never sets a result. Fifteen rules in plain code do. Decoding is fixed (`do_sample=False`), and every raw reply is saved with its prompt version, image fingerprint and model revision.

## Run it on Kaggle

1. Import `notebooks/bharatgen.ipynb`.
2. Settings: accelerator **GPU T4 x2**, internet on.
3. Add-ons, Secrets: add `HF_TOKEN` and tick it for the notebook.
4. Run all. The notebook checks that Patram is reading correctly before it spends more GPU time. The T4 has no native BF16, so it starts with FP16 and falls back if needed.

It saves `patram/summary.json`, `patram/rows.jsonl`, `patram/precision.json` and every raw reply. Copy the `patram` folder into `results/`, then run `python submission/make.py`.

## Run it in the app

Serve the model with vLLM on this computer, then:

```
KADI_READER=patram
KADI_PATRAM_BACKEND=vllm
KADI_PATRAM_ENDPOINT=http://127.0.0.1:8088/v1/chat/completions
KADI_PATRAM_SERVER_MODEL=patram
KADI_PATRAM_REVISION=<40-character model commit>
```

Only a local address is accepted, so documents stay on the machine. If Patram fails, the app says so and does not switch to OCR.
