# Kadi user guide — demonstrator

Use the tested run instructions in the project README. Start in synthetic demo mode. Keep actual pharmaceutical documents private; the prototype is not a regulated release system.

1. Choose a synthetic delivery packet or a document you have lawful authority to analyze.
2. Look at the top workflow status, then the earliest red link and evidence reason. A red required-evidence mismatch means HOLD. Amber means uncertainty or a human review requirement. No color means proof of authenticity.
3. Open the evidence page. The source page is immutable; its digest, literal reading, normalized value and proof state explain the finding. Derived cover/swap/control/zoom images are experiments, not certificates.
4. Review each unresolved value against the source. If the source is ambiguous, request an independently verified document; do not turn uncertainty into pass. Verify original maker and all intermediaries, versioned rule config, container label/seal state and sample linkage.
5. A complete document chain still requires appropriate physical and lab verification; chain-and-test completeness is not qualified staff release authorization.
6. For recall/alert workflows, confirmed vs possible links are distinct. Investigate flags using authorized quality and regulatory channels. Do not accuse suppliers from simulated rules.

## Read a document with real Patram

Follow [PATRAM.md](PATRAM.md), obtain required model access yourself, and use the Phase0 notebook or CLI. Default is no model run and no document sent to a remote provider. The local prototype can demonstrate evidence logic without model credentials. A failed model read, unreadable image or missing log is uncertain, never secretly converted to READ.

## Human checkpoint

Before trying a real pilot, quality, laboratory, legal/regulatory, software validation and security specialists must approve the rules, access controls, operator workflows, analytical procedures, calibration and monitoring. Run in parallel with existing process; no live production release based on the prototype.


## Reproduce generated-corpus and OCR baselines in a fresh extracted copy

Run from the project root. These commands generate synthetic PDFs and overwrite named result files in the working copy, so keep the frozen receipt/ZIP untouched. The larger generator and OCR bench may use meaningful disk/CPU time; run only where permitted.

```bash
python -m data.generator.generate --n 1000
python -m bench.run --phase all
python -m bench.physical --proof complete broken
python -m bench.pixel_challenges --per-mode 2
```

Perfect-reading logic and text-layer location are NOT optical/model-reading metrics. Physical and pixel subsets use actual local OCR, not Patram. Their tiny subset size, errors and scope are reported in separate receipts; never add them together as model accuracy.

