"""Foundation fixtures; the shared runtime checker is a limited schema evaluator."""
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from ape.core import check, timestamp

def main():
    for kind in ("dataset","experiment","prediction","decision"):
        check(kind,json.loads((ROOT/"examples"/f"{kind}.json").read_text()))
    assert len(list((ROOT/"skills").glob("*/SKILL.md"))) == 15
    for doc in ["CHARTER","CONSTITUTION","ARCHITECTURE","RESEARCH_EVIDENCE","ACCEPTANCE","ROADMAP","OPERATIONS"]:
        assert (ROOT/"docs"/f"{doc}.md").stat().st_size > 100
    assert math.comb(45,6) == 8145060
    print("PASS: 4 foundation example contracts; 15 local skill drafts; 7 documents; lottery combinatorics.")
    print("LIMITATION: no scientific benchmark, dependency compatibility, live data, or validator custody tested.")

if __name__ == "__main__":
    main()
