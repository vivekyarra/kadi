# Results

Generated from `results/` by `submission/make.py`.

## Scanned test packets

| Scanned, held-out packets | Local OCR + Kadi Proof (40 packets, 328 pages) |
|---|---|
| Broken packets wrongly marked complete | 0 of 20 (0.0%) |
| Broken packets with the right reason named | 20 of 20 (100.0%) |
| Clean packets wrongly put on hold | 0 of 20 (0.0%) |
| Clean packets sent to a person | 7 of 20 (35.0%) |
| Broken packets sent to a person instead of held | 4 of 20 (20.0%) |
| Values accepted automatically that were correct | 2781 of 2839 (98.0%) |
| Printed values accepted automatically | 2839 of 2943 (96.5%) |

## Real certificates

Answers were read by eye before the reader was run. The fixes were made using these same documents, so only the first-contact column is an unseen score.

| 41 real public certificates | OCR, first contact | OCR, after fixes |
|---|---|---|
| Printed values read exactly, all 41 | 74 of 153 (48.4%) | 128 of 153 (83.7%) |
| … on the 23 scans | 25 of 83 (30.1%) | 62 of 83 (74.7%) |
| … on the 18 digital files | 49 of 70 (70.0%) | 66 of 70 (94.3%) |
| Wrong answers | 16 | 1 |
| Left for a person | 63 | 24 |
| Printed value wrongly called absent | 0 | 0 |
| Absent value correctly not invented | 83 of 83 (100.0%) | 83 of 83 (100.0%) |

| Field | OCR, first contact | OCR, after fixes |
|---|---|---|
| Batch | 19 of 36 | 30 of 36 |
| Date made | 21 of 37 | 32 of 37 |
| Expiry date | 16 of 21 | 20 of 21 |
| Retest date | 4 of 4 | 4 of 4 |
| DEG result | 7 of 28 | 20 of 28 |
| EG result | 7 of 27 | 22 of 27 |

## Patram

| Patram 1.5, first run (small sample) | Result |
|---|---|
| Values read exactly on 2 real certificates | 10 of 12. The 2 misses are product names where Patram kept the printed “U.S.P.” |
| Still answered after we hid the value | 0 of 2 |
| Answered a field that was never on the page | 0 of 2 |
| Values read correctly on 4 scanned pages | 100% |
| One full page, every field | 13.7 s on 2 x Tesla T4, float16 |
| One proof question | 2.2 s |

| Precision | Fields correct | Median s/page | Pages/min | Peak GPU memory |
|---|---|---|---|---|
| not run yet |  |  |  |  |

**Rule check with perfect readings (1,000 packets):** 500 of 500 planted breaks found, 0 of 500 marked complete, 0 of 500 clean packets held. This tests the rules only, not reading.
