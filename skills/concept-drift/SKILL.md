---
name: concept-drift
description: Prospective monitoring
---
# Prospective monitoring
Status: draft, proficiency not tested.
## Procedure
Freeze prediction before event; reconcile once; monitor proper loss and distribution drift; compare champion/challenger.
## Reject / stop
No model promotion from drift signal alone.
## Evidence
docs/CONSTITUTION.md
## Competency test
Simulate regime switch and verify alerts without retroactive edit.
