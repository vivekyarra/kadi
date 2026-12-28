# Data

| Set | What it is | Where |
|---|---|---|
| Test packets | 1,000 synthetic packets, 8,206 pages, invented firms. Half are broken in one of 19 ways | `data/synthetic`, answers in `data/answer_keys` |
| Demo packets | Seven small packets for the app | `data/demo` |
| Real certificates | 41 public propylene glycol certificates, 23 of them scans | Links, fingerprints and our answers in `data/public_index/real_answers.json` |

The real PDFs belong to their publishers and are not copied here. `python -m bench.real_certs --fetch certs` downloads them and skips any file that has changed since we wrote the answers.

The answers were read by eye before the reader was run on these files. `null` means the value is not printed. `?` means we did not score it, because the page was ambiguous, handwritten or not fully viewed.

No real Aadhaar, PAN, bank or medical records are used anywhere.
