"""M7 领料回执与版本核验单元测试（覆盖 TRAP-26 / TRAP-35 / TRAP-53）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from valvealias.db_store import MarineWalLedger
from valvealias.seed_loader import load_vlv_baseline_seed
from valvealias.gasket_lexicon.service import GasketLexiconService
from valvealias.seal_catalog.service import GasketCatalogService
from valvealias.marine_spec_gate.service import GasketRestrictionService
from valvealias.spare_matcher.service import GasketRecallService
from valvealias.pressure_telemetry.service import GasketTelemetryService
from valvealias.fit_ranker.service import GasketRankerService
from valvealias.requisition_audit.service import GasketAuditService, GasketStaleReceiptError


class TestGasketAudit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "valvealias.sqlite3"
        self.store = MarineWalLedger(self.db_path)
        load_vlv_baseline_seed(self.store.connection)
        self.lex = GasketLexiconService(self.store.connection)
        self.cat = GasketCatalogService(self.store.connection)
        self.rest = GasketRestrictionService(self.store.connection)
        self.recall = GasketRecallService()
        self.tel = GasketTelemetryService(self.store.connection)
        self.ranker = GasketRankerService(self.store.connection)
        self.svc = GasketAuditService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _issue_sample(self, export_path: Path | None = None):
        items = self.cat.list_vlv_items()
        parsed = self.lex.parse_vlv_request("DN80 大闸皮圈 耐油", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_vlv_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_vlv_candidates(parsed, items, vis, "燃油管系")
        bundle = self.tel.resolve_vlv_bundle(items, "2026-12-02T10:00:00Z")
        plan = self.ranker.rank_vlv_candidates(rec, items, bundle, 5, "subj-audit", "layer_a", "2026-12-02T10:00:00Z")
        return self.svc.issue_vlv_receipt(
            parsed, vis, plan, self.cat.current_vlv_cat_gen(), bundle.vlv_tel_gen, "2026-12-02T10:00:00Z", export_path
        )

    def test_atomic_receipt_export_and_reload(self) -> None:
        """TRAP-26: 原子 JSON 导出回执且重建数据库连接后可完整回读。"""
        out_file = Path(self._tmp.name) / "receipt_export.json"
        slip = self._issue_sample(export_path=out_file)
        self.assertTrue(out_file.is_file())
        exported = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(exported["receipt_id"], slip.vlv_receipt_id)
        reopened = MarineWalLedger(self.db_path)
        try:
            reloaded = GasketAuditService(reopened.connection).load_vlv_receipt(slip.vlv_receipt_id)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded.vlv_edition_digest, slip.vlv_edition_digest)
        finally:
            reopened.close()

    def test_stale_receipt_rejected_after_mutation(self) -> None:
        """TRAP-35: 上游词典变更推进世代后，沿用旧回执提交反馈立即触发陈旧异常。"""
        slip = self._issue_sample()
        self.lex.upsert_vlv_rule(
            {
                "rule_id": "L-MUT-01",
                "source": "变更验证词",
                "canonical": "新版标准词",
                "priority": 12,
                "equiv_group": "grp-mut",
                "eff_start": "2026-01-01T00:00:00Z",
                "eff_end": "2027-01-01T00:00:00Z",
            },
            "2026-12-02T10:30:00Z",
        )
        chk = self.svc.verify_vlv_receipt(slip.vlv_receipt_id)
        self.assertFalse(chk.vlv_valid)
        self.assertIn("lexicon", chk.vlv_mismatched)
        with self.assertRaises(GasketStaleReceiptError):
            self.svc.submit_vlv_feedback(slip.vlv_receipt_id, "stale-note", "2026-12-02T10:35:00Z")

    def test_edition_vector_propagation(self) -> None:
        """TRAP-53: 限制项更新推进 restriction 世代并反映在四维版本向量中。"""
        ed0 = self.svc.read_vlv_editions()
        self.rest.set_vlv_restriction(
            {
                "item_id": "VLV-101",
                "reason": "VLV_PROP_TEST",
                "win_start": "2026-05-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:20:00Z",
        )
        ed1 = self.svc.read_vlv_editions()
        self.assertEqual(ed1.vlv_res_g, ed0.vlv_res_g + 1)

    def test_feedback_accepted_on_live_receipt(self) -> None:
        slip = self._issue_sample()
        res = self.svc.submit_vlv_feedback(slip.vlv_receipt_id, "confirm_ok", "2026-12-02T10:05:00Z")
        self.assertTrue(res["accepted"])
        self.assertEqual(res["feedback_count"], 1)

    def test_missing_receipt_returns_not_found(self) -> None:
        chk = self.svc.verify_vlv_receipt("REQ-MISSING-000")
        self.assertFalse(chk.vlv_valid)
        self.assertEqual(chk.vlv_block_reason, "VLV_RECEIPT_NOT_FOUND")

    def test_receipt_digest_deterministic(self) -> None:
        s1 = self._issue_sample()
        s2 = self._issue_sample()
        self.assertEqual(s1.vlv_edition_digest, s2.vlv_edition_digest)
        self.assertEqual(s1.vlv_receipt_id, s2.vlv_receipt_id)


if __name__ == "__main__":
    unittest.main()
