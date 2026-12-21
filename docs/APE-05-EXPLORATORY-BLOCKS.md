# APE-05 exploratory clustered and reversal controls

Run `python -m tools.g05_exploratory_blocks` from the checkout root. It accepts
no external inputs, writes no files, and emits only public synthetic results.
This extends the [public IID harness](APE-05-EXPLORATORY.md), not G05 acceptance.

## Frozen design

Public seed 20261222; 200 independent repetitions per condition using
deterministically separated research and evaluation streams. Each partition
has 32 independently generated chronological blocks, conceptually four
identical rows per block. Draw four independent fair binary features per
block. The block label agrees with feature zero with research/evaluation
probabilities 0.50/0.50 (clustered null), 0.80/0.80 (persistent strong), or
0.80/0.20 (reversal exactly at the partition boundary). Every feature and
outcome is perfectly dependent within a block. Code stores one representative
per equal-sized block, not 128 independent rows.

Rerun the eight-candidate search on the research prefix, then freeze the
winner and score it once on the evaluation suffix against the fair Brier
baseline. One representative per equal block yields the same Brier score
as equal weighting of the 128 nominal rows. Under the specified fair null,
conditional on the locked predictions, 32 independent block agreements are
Bernoulli(0.5). The exact one-sided tail uses 32, never 128. The public
positive screen uses the original exploratory alpha and observed relative
Brier threshold. Its null interpretation is limited to the specified
generator; it is not proof of inference validity for dependent markets.

Output includes all candidate research agreement counts and one evaluated
selection per trial, plus any positive discovery and adverse Brier rates with
95% Wilson intervals across whole reruns. Credit for correct planted
detection is defined only in the persistent setting. In reversal, adverse
Brier describes the cost of using a previously selected, now stale signal;
there is deliberately no refit or reverse-direction search after the split.

No hidden data, power claim for another protocol, gate update, or certification.
Fixed known clusters do not address overlapping, varying-length, or unknown
dependence; no general drift detector is claimed. G05 remains WAIT.
