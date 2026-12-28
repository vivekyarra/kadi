# Kadi (कड़ी)

**The certificate was real. Was the drum?**

**Built on [Patram 1.5](https://huggingface.co/bharatgenai/Patram1.5-7B) by BharatGen**, for the Patram Innovision Hackathon, Track 4.

Kadi checks the papers that arrive with a medicine ingredient. It rebuilds the chain from maker to factory, shows which hand-off is broken, and tests whether each deciding value was really read from the page.

![Kadi showing a broken link](submission/shots/2-broken-link.png)

**[Watch the 2-minute video](https://vivekyarra.github.io/kadi/kadi_demo.mp4)** · **[Open the online demo](https://vivekyarra.github.io/kadi/)**

## The problem

A drum of propylene glycol can pass through several traders before it reaches a syrup factory. The certificate can be genuine while the drum has been opened, repacked or relabelled on the way. Reuters reported this kind of paper trail in the 2025 Coldrif cough syrup case, in which at least 24 children died: a sealed 215 kg drum was opened and repacked, and 50 kg reached the factory in unsealed containers through firms without drug licences. How that contamination happened is not established, and we do not claim Kadi would have prevented it.

Most tools check the certificate. Kadi checks whether the certificate still belongs to the drum.

## Run it

Needs Python 3.11 or 3.12. No GPU needed for the app.

```
python -m pip install -r requirements.txt
python -m kadi
```

Open http://127.0.0.1:8000 and drop in delivery papers, or choose the sample **Four firms, one drum**. Reading 13 pages takes about 30 seconds on a laptop. On Windows you can double-click `RUN_KADI.cmd`.

Drop in your own papers the same way: no forms. Use only documents you are allowed to use.

## How it works

1. **Read.** Patram 1.5, by BharatGen, is at the centre of Kadi. It reads every field on a page in one call. It must answer `NOT_ON_PAGE` or `UNREADABLE` rather than guess. A local OCR reader does the same job when no GPU is available, and `/api/config` reports which reader is active.
2. **Prove.** For each deciding value, Kadi hides it, changes it, zooms in on it, and hides something unrelated, then asks again. A reader that is really looking will lose the answer, follow the change, agree on the zoom, and ignore the unrelated edit.
3. **Decide.** Plain code applies 15 rules. No model output sets a result.

| Result | Meaning |
|---|---|
| HOLD | A hand-off is missing evidence, or papers contradict each other |
| NEEDS A PERSON | A deciding value could not be proved, or two names are only probably the same |
| CHAIN COMPLETE: now do the lab test | Every hand-off has matching paper |
| CHAIN AND TEST COMPLETE | A passing lab result is also linked to this drum's sample |

Kadi never says "safe". A qualified person makes the release decision.

## Results

See [submission/RESULTS.md](submission/RESULTS.md), generated from the saved files in `results/`. It covers scanned test packets, 41 real public certificates with answers we read by eye, and Patram.

The real certificates are not in this repository. [data/public_index/real_answers.json](data/public_index/real_answers.json) lists each publisher's link, the file's fingerprint and our answers.

```
python -m bench.run --phase all            # rules on 1,000 packets with perfect readings
python -m bench.scans --packets 40         # scans in, decisions out, local OCR
python -m bench.real_certs --fetch certs   # 41 real public certificates, fetched from their publishers
python -m bench.patram_run --hours 3       # the same on Patram, needs a GPU
python submission/make.py                  # rebuild every table
python -m pytest -q                        # tests
```

`notebooks/bharatgen.ipynb` runs the Patram benchmark on Kaggle (GPU T4 x2, internet on, secret `HF_TOKEN`, after accepting the terms on the [model page](https://huggingface.co/bharatgenai/Patram1.5-7B)).

## Use Patram in the app

Start a local vLLM server for `bharatgenai/Patram1.5-7B`, then set `KADI_READER=patram`, `KADI_PATRAM_BACKEND=vllm`, `KADI_PATRAM_ENDPOINT` and `KADI_PATRAM_REVISION`. Details are in [docs/PATRAM.md](docs/PATRAM.md). If Patram fails, Kadi reports it and does not quietly switch readers.

## Also in the app

Gate photos of drums and seals, supplier hand-off records, a shared batch ledger, lab sample links, recall tracing, and matching against pasted safety alerts. These work locally with fictional firms. They have not been tested by real companies.

## Limits

- A complete, consistent set of forged papers can pass. Kadi reads paper; it cannot test the liquid.
- Kadi Proof shows that a value came from the page, not that it was read correctly. A steady misreading, such as `I` for `1`, can still pass.
- Test packets are synthetic, with invented firms. Accuracy on real packets may be lower.
- The limits and licence rules are examples. A pharmaceutical quality expert must approve them before real use.
- This is a single-computer prototype without user accounts.

## Related work

Checking whether a model's answer depends on the evidence is an active research area, including CoEV (arXiv 2606.18609), DocTrace (2608.03292) and DeFacto (2509.20912). Kadi applies the idea to a safety decision and measures what it catches and what it costs.
