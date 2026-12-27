import copy
import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path

from ape.core import canonical_json, fingerprint
from ape.research_memory import (ingest_research_inventory, rank_research_proposals,
                                 seal_research_memory, verify_research_memory,
                                 verify_research_memory_archive, research_replay_key)


def receipt(n=101, body="Original receipt text, not raw study data"):
    return {"id": n, "url": f"https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-{n}",
            "created_at": "2026-12-01T00:00:00Z", "body": body}


def digest(b):
    return hashlib.sha256(b).hexdigest()


def row(rid="FF01", rec=None):
    rec = receipt() if rec is None else rec
    return {"id": rid, "family": "LOTTERY", "method": "uniform baseline",
            "cohort": "historical cohort A", "summary": "retain uniform",
            "receipt_evidence": [rec], "primary_terminal": rec["id"],
            "receipt_body_sha256": digest(rec["body"].encode()),
            "variants": [{"id": rid + "-aborted", "status": "NO_SCORE", "receipt": rec["id"]}],
            "condition_and_result_source": "Read exact receipt only",
            "dependence_or_variant_limit": "New independent cohort required",
            "integration": {"algorithm_status": "REFERENCE_ONLY"},
            "reported_library_ids": ["libfile_fixture"], "reported_digest_tokens": ["aA" * 32]}


def archive(path, rows=None, *, tamper=False, unsafe=False, dup=False, override_count=None):
    rows = [row(), row("FF02")] if rows is None else rows
    inv = {"version": "APE.P91.ResearchInventory.v1", "base": "abc", "research": rows,
           "core_count": len(rows), "original_receipt_count": len({q["id"] for r in rows for q in r["receipt_evidence"]}) if override_count is None else override_count,
           "variants_count": sum(len(r["variants"]) for r in rows)}
    blobs = {
        "research_inventory.json": canonical_json(inv).encode(),
        "algorithm_capability_matrix.json": canonical_json({"base": "abc", "capabilities": [{"id": "UNIFORM", "scope": "reference only"}]}).encode(),
        "integration_backlog.json": b"{}", "research_gap_report.md": b"fixture",
    }
    hashes = {name: digest(b) for name, b in blobs.items()}
    blobs["verification.json"] = canonical_json({"artifact_sha256": hashes}).encode()
    blobs["build_inventory.py"] = b"# fixture, never execute"
    if tamper:
        blobs["research_gap_report.md"] = b"altered"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, b in blobs.items():
            z.writestr(name, b)
        if unsafe:
            z.writestr("../escape", b"unsafe")
        if dup:
            # deliberately create duplicate entries; parser must refuse
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                z.writestr("research_inventory.json", b"{}")
    return digest(path.read_bytes())


def supplemental(r=None):
    r = receipt(102, "Negative result was observed.") if r is None else r
    return {"research_id": "P97", "family": "LOTTERY", "method": "uniform baseline",
            "cohort": "historical cohort B", "summary": "negative",
            "receipt": r, "configuration_source": "exact text only",
            "transfer_scope": "independent cohort",
            "reported_artifact_ids": ["libfile_fixture2"], "reported_digest_tokens": ["b" * 64],
            "claims": [
                {"kind": "OBSERVATION", "text": "Candidate failed", "receipt_id": r["id"],
                 "falsification": "Replay only permitted frozen bytes", "control_evidence": None},
                {"kind": "HYPOTHESIS", "text": "Overfitting may explain failure", "receipt_id": r["id"],
                 "falsification": "Test new independent cohort", "control_evidence": None}]}


def proposal(pid, cohort, method="uniform baseline", family="LOTTERY", info=2, transfer=2, cost=1,
             novelty=True, replay=None):
    return {"proposal_id": pid, "family": family, "method": method, "cohort": cohort,
            "novelty": "new hypothesis if material, otherwise explicit review of prior context",
            "material_novelty": novelty, "replay_of": replay, "decision": "retain baseline if negative",
            "cheap_test": "inspect existing public receipt first", "information": info, "transfer": transfer, "cost": cost}


class ResearchInventoryMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name) / "fixture.zip"

    def tearDown(self):
        self.tmp.cleanup()

    def memory(self):
        sha = archive(self.p)
        return ingest_research_inventory(self.p, sha, [supplemental()])

    def test_roundtrip_dedup_and_reference_provenance(self):
        m = self.memory()
        self.assertEqual((m["p91_unique_receipts"], m["p91_associations"], m["p91_variants"]), (1, 2, 2))
        self.assertEqual(len(m["records"]), 3)
        self.assertEqual(len(m["receipts"]), 2)
        self.assertEqual(m["provenance_status"], "STRUCTURAL_ONLY_NOT_ARCHIVE_ATTESTED")
        self.assertEqual(m["receipts"][0]["text_sources"], ["P91_INVENTORY_REFERENCE"])
        self.assertEqual(verify_research_memory_archive(m, self.p)["status"], "P91_LOCAL_BYTES_AND_PROJECTION_VERIFIED")
        self.assertEqual(m["receipts"][1]["text_sources"], ["SUPPLIED_RECEIPT_TEXT"])
        self.assertTrue(all(r["original_study_artifacts"] == "REFERENCE_ONLY_NOT_REOPENED" for r in m["records"]))
        self.assertEqual(verify_research_memory(m), m)
        self.assertEqual(ingest_research_inventory(self.p, digest(self.p.read_bytes()), [supplemental()]), m)

    def test_wrong_archive_hash_and_manifest_mismatch(self):
        archive(self.p)
        with self.assertRaises(ValueError):
            ingest_research_inventory(self.p, "0" * 64)
        sha = archive(self.p, tamper=True)
        with self.assertRaises(ValueError):
            ingest_research_inventory(self.p, sha)

    def test_zip_traversal_and_duplicate_refused(self):
        for options in ({"unsafe": True}, {"dup": True}):
            with self.subTest(options=options):
                sha = archive(self.p, **options)
                with self.assertRaises(ValueError):
                    ingest_research_inventory(self.p, sha)
        self.assertFalse((self.p.parent / "escape").exists())

    def test_conflicting_receipt_and_count_refused(self):
        sha = archive(self.p, [row(), row("FF02", receipt(101, "conflicting"))])
        with self.assertRaises(ValueError):
            ingest_research_inventory(self.p, sha)
        sha = archive(self.p, override_count=99)
        with self.assertRaises(ValueError):
            ingest_research_inventory(self.p, sha)
        sha = archive(self.p)
        with self.assertRaises(ValueError):
            ingest_research_inventory(self.p, sha, [supplemental(receipt(101, "conflicting"))])

    def test_duplicate_association_and_primary_digest(self):
        r = row()
        r["receipt_evidence"] *= 2
        sha = archive(self.p, [r])
        with self.assertRaises(ValueError):
            ingest_research_inventory(self.p, sha)
        r = row()
        r["receipt_body_sha256"] = "0" * 64
        sha = archive(self.p, [r])
        with self.assertRaises(ValueError):
            ingest_research_inventory(self.p, sha)

    def test_source_truth_and_tamper(self):
        m = self.memory()
        changed = copy.deepcopy(m)
        changed["records"][0]["summary"] = "fabricated result"
        with self.assertRaises(ValueError):
            verify_research_memory(changed)
        for field, value in (("original_study_artifacts", "VERIFIED"), ("origin", "P91")):
            changed = copy.deepcopy(m)
            changed["records"][-1][field] = value
            body = {k: v for k, v in changed.items() if k != "memory_sha256"}
            # Even a freshly recomputed fingerprint cannot pass semantic mismatch.
            changed["memory_sha256"] = fingerprint(body)
            with self.assertRaises(ValueError):
                verify_research_memory(changed)

    def test_version_and_claim_boundary(self):
        m = self.memory()
        changed = copy.deepcopy(m)
        changed["version"] = "APE.ResearchMemory.v0"
        with self.assertRaises(ValueError):
            verify_research_memory(changed)
        changed = copy.deepcopy(m)
        changed["records"][-1]["claims"][1]["kind"] = "VERIFIED_CAUSE"
        with self.assertRaises(ValueError):
            seal_research_memory({k: v for k, v in changed.items() if k != "memory_sha256"})

    def test_duplicate_distinct_and_stable_order(self):
        m = self.memory()
        key = research_replay_key(m, "P97")
        proposals = [proposal("duplicate", "Historical   Cohort B", novelty=False,
                              replay={"research_id": "P97", "replay_key": key}), proposal("new-b", "cohort C"),
                     proposal("new-a", "cohort D"), proposal("new-family", "cohort E", family="OTHER", info=1)]
        r = rank_research_proposals(m, proposals)
        self.assertEqual(r, rank_research_proposals(m, list(reversed(proposals))))
        self.assertEqual([x["proposal"]["proposal_id"] for x in r["proposals"]], ["new-a", "new-b", "new-family", "duplicate"])
        self.assertEqual(r["proposals"][-1]["status"], "DUPLICATE_REVIEW_EXISTING")
        self.assertEqual(r["proposals"][0]["status"], "DISTINCT_REVIEW_ONLY")
        self.assertTrue(any(x["relation"] == "SAME_METHOD_NEW_COHORT" for x in r["proposals"][0]["matches"]))
        self.assertTrue(all(x["automatic_dispatch"] is False for x in r["proposals"]))
        self.assertFalse(r["formal_gates_advanced"])
        with self.assertRaises(ValueError):
            rank_research_proposals(m, [proposals[0], proposals[0]])

    def test_proposal_input_bounds(self):
        m = self.memory()
        p = proposal("x", "cohort E", info=9)
        with self.assertRaises(ValueError):
            rank_research_proposals(m, [p])
        p = proposal("x", "cohort E", info=True)
        with self.assertRaises(ValueError):
            rank_research_proposals(m, [p])

    def test_bounded_archive_and_exact_cross_source_dedup(self):
        from unittest.mock import patch
        sha = archive(self.p)
        for constant in ("_MEMORY_ARCHIVE_CAP", "_MEMORY_MEMBER_CAP", "_MEMORY_TOTAL_CAP"):
            with self.subTest(constant=constant), patch("ape.research_memory." + constant, 1):
                with self.assertRaises(ValueError):
                    ingest_research_inventory(self.p, sha)
        m = ingest_research_inventory(self.p, sha, [supplemental(receipt())])
        self.assertEqual(len(m["receipts"]), 1)
        self.assertEqual(m["receipts"][0]["text_sources"], ["P91_INVENTORY_REFERENCE", "SUPPLIED_RECEIPT_TEXT"])
        self.assertEqual(m["p91_unique_receipts"], 1)
        self.assertEqual(len(m["records"]), 3)


    def test_verified_cause_never_admitted_from_supplied_claim(self):
        s = supplemental()
        s["receipt"]["body"] = "No causal control performed."
        s["claims"][1]["kind"] = "VERIFIED_CAUSE"
        s["claims"][1]["control_evidence"] = {"receipt_id": 102, "description": "invented control"}
        sha = archive(self.p)
        with self.assertRaises(ValueError):
            ingest_research_inventory(self.p, sha, [s])
        # Even a distinct, actually supplied receipt is not a reopened control artifact.
        s["claims"][1]["control_evidence"]["receipt_id"] = 101
        with self.assertRaises(ValueError):
            ingest_research_inventory(self.p, sha, [s])
        s["claims"][1]["kind"] = "SOURCE_REPORTED_CAUSE_UNVERIFIED"
        s["claims"][1]["control_evidence"] = None
        m = ingest_research_inventory(self.p, sha, [s])
        self.assertEqual(m["records"][-1]["claims"][1]["kind"], "SOURCE_REPORTED_CAUSE_UNVERIFIED")

    def test_reseal_is_not_archive_attestation(self):
        m = self.memory()
        forged = copy.deepcopy(m)
        forged["receipts"][0]["body"] = "invented receipt body"
        forged["receipts"][0]["body_sha256"] = digest(b"invented receipt body")
        forged["records"][0]["summary"] = "invented positive result"
        structural = seal_research_memory({k: v for k, v in forged.items() if k != "memory_sha256"})
        self.assertEqual(verify_research_memory(structural)["provenance_status"],
                         "STRUCTURAL_ONLY_NOT_ARCHIVE_ATTESTED")
        with self.assertRaises(ValueError):
            verify_research_memory_archive(structural, self.p)
        body = {k: v for k, v in structural.items() if k != "memory_sha256"}
        body["provenance_status"] = "P91_LOCAL_BYTES_AND_PROJECTION_VERIFIED"
        with self.assertRaises(ValueError):
            seal_research_memory(body)
        # Unchanged source P91, supplemental text is explicitly outside archive check.
        self.assertEqual(verify_research_memory_archive(m, self.p)["supplemental_status"],
                         "SUPPLIED_TEXT_NOT_ARCHIVE_VERIFIED")

    def test_malformed_text_source_fails_value_error(self):
        m = self.memory()
        changed = copy.deepcopy(m)
        changed["receipts"][0]["text_sources"] = [{}]
        with self.assertRaises(ValueError):
            seal_research_memory({k: v for k, v in changed.items() if k != "memory_sha256"})

    def test_novel_same_context_not_demoted_to_replay(self):
        m = self.memory()
        key = research_replay_key(m, "P97")
        prior = {"research_id": "P97", "replay_key": key}
        exact = proposal("replay", "historical cohort B", novelty=False, replay=prior)
        new = proposal("new delayed", "historical cohort B", novelty=True, replay=prior)
        new["novelty"] = "material new delayed-label and drift hypothesis; fresh evaluation needed"
        unbound = proposal("unbound", "historical cohort B", novelty=False)
        r = rank_research_proposals(m, [exact, new, unbound])
        by_id = {x["proposal"]["proposal_id"]: x for x in r["proposals"]}
        self.assertEqual(by_id["replay"]["status"], "DUPLICATE_REVIEW_EXISTING")
        self.assertEqual(by_id["new delayed"]["status"], "SAME_CONTEXT_REVIEW")
        self.assertEqual(by_id["unbound"]["status"], "SAME_CONTEXT_REVIEW")
        self.assertEqual(r["proposals"][-1]["proposal"]["proposal_id"], "replay")
        self.assertTrue(all(x["automatic_dispatch"] is False for x in r["proposals"]))
        wrong = proposal("wrong", "historical cohort B", novelty=False,
                         replay={"research_id": "P97", "replay_key": "0" * 64})
        with self.assertRaises(ValueError):
            rank_research_proposals(m, [wrong])
