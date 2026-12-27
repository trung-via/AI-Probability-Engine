# P148–149: Offline V2/V3 shadow fixture

`ape.shadow_prospective_v3` is deliberately pure; it adds no live scheduler,
forecast publisher, source connector, ledger, timestamp authority or model
promotion. Callers supply a prebuilt synthetic manifest from `ape.prospective`,
a simulated timestamp and a separately retained SHA pin. Hashes alone cannot
establish before-outcome chronology in the real world. V2 and V3 labels in the
fixture are distinct mock model commitments, not actual evidence of model skill.

`freeze_shadow` validates that simulated observation follows issue and precedes
all target windows; `verify_shadow` compares against the external expected SHA.
`assess_shadow` waits until all targets end, then admits only supplied rows
available by the fixture clock; exact repeats coalesce, conflicting revision
identities or backwards revision availability reject; missing values remain
UNKNOWN. A revision creates a new as-of assessment, never a replacement of a
frozen assessment. `compare_shadows` requires common target, cutoff, issue,
protocol, source, baseline, kind/shape and distinct model hashes. It uses the
unchanged existing scorer and returns separate synthetic projections, numeric scores and native digest pins, never an exportable M12 prospective receipt. The dashboard must reject the projection as an actual receipt; no inference of live
skill, no external time evidence, and no automatic choice.

Run `python -m unittest tests.test_shadow_prospective_v3 -v`. The tests cover
invalid time, model swap, altered manifest, exact duplicate and order invariance,
future-available revisions, unknown and not-due, conflicting revisions,
common-target/baseline mismatch and deterministic differing synthetic evaluations.
P150-H remains future only, independent of this fixture; do not modify or invoke
PROSPECTIVE-02/NEXT-05 from here.

