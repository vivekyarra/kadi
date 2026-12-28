# Kadi architecture and evidence boundaries

Kadi is an engineering prototype for excipient traceability. **Paper reading is not material authentication.** It must never certify safety, approval or medicinal release. Qualified quality staff, verified supplier and physical sample linkage, applicable tests and GMP decisions remain necessary. The original specification lists eight connected product parts; this implementation is a starting prototype, not a validated deployment.

## Evidence pipeline

1. Intake retains original source bytes, SHA-256, page/render metadata and records uncertain/unclassified documents.
2. Extraction proposes raw values, literal units, normalized data, page and bounding box, READ/NOT_ON_PAGE/UNREADABLE status.
3. Kadi Proof tests whether a proposed value follows the page when all copies are covered, a counterfactual is swapped, an unrelated area is hidden, and a crop is enlarged. Test images are marked derived, not original evidence.
4. Deterministic hand-off graph links batches, containers, firms, opening/repack/movement events, labels/seals and lab samples.
5. Versioned deterministic rules produce HOLD, NEEDS A PERSON, CHAIN COMPLETE (now test), or CHAIN AND TEST COMPLETE only under linked passing test evidence. Red outranks amber. These are evidence workflow decisions, never drug approval.
6. Reviewer opens the original page and any proof artifacts, reviews corrections, checks physical container linkage and independently verifies unresolved/missing evidence.

Patram is an optional model reader only. It cannot set colors, rule outcomes, licences, pass lab results or edit source documents. The prototype local text/OCR path is labelled as local; never call that Patram. Exact reading proof is insufficient to establish authenticity: copied/altered papers, repeated values, correlated reader errors, unreadable photos and compromised provenance remain possible. Human corrections must preserve original raw reading and reviewer/time evidence.

## Cross-part design

- **Check and Proof**: file-to-reading/graph/rules prototype and visual traceability.
- **Gate**: physical arrival evidence capture, device/network offline behavior subject to testing.
- **Link/Ledger/Lab/Recall/Watch**: event, quantity, sample and alert modelling in a demonstrator. Real multi-company enrollment, signed operator identity, authenticated maker hand-offs, access controls and actual lab integrations require separate production work.
- **No blockchain assumption.** A batch string by itself is not private. Shared production matching needs keyed identifiers, authorized participants, tenant isolation, audited access, deletion/retention policy and independent security review.
- **Rules**: illustrative parameter values are configurable and unapproved. Country, material, grade, method, units, analytical limit and licence authority must be reviewed by specialists before any real-world use.

## Threat model

A PDF can be consistently forged, and a genuine certificate may not describe the actual liquid. Same-name firms, relabelled containers, forged licences, fraudulently issued test papers, contaminated sample custody or malicious model prompts may defeat automated checks. Model reads never authorize release; text within documents is data, not executable commands. Human review cannot substitute required physical testing. Do not onboard confidential partner documents until real encryption/access control, retention/backups, electronic signature/records validation and contractual permissions are in place.

See `docs/PATRAM.md` for how the model is used and `submission/RESULTS.md` for what was measured.

