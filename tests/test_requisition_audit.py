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


class TestGasketRelevantReceiptLifespan(unittest.TestCase):
    """场景级：回执按实际绑定备件做相关性核验，而非四维世代逐位相等。"""

    AT = "2026-12-02T10:00:00Z"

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

    def _issue(self, zone: str = "燃油管系"):
        items = self.cat.list_vlv_items()
        parsed = self.lex.parse_vlv_request("DN80 大闸皮圈 耐油", self.AT)
        vis = self.rest.evaluate_vlv_items(items, self.AT, None)
        rec = self.recall.retrieve_vlv_candidates(parsed, items, vis, zone)
        bundle = self.tel.resolve_vlv_bundle(items, self.AT)
        plan = self.ranker.rank_vlv_candidates(rec, items, bundle, 5, "subj", "layer", self.AT)
        return self.svc.issue_vlv_receipt(
            parsed, vis, plan, self.cat.current_vlv_cat_gen(), bundle.vlv_tel_gen, self.AT,
            vlv_zone=zone, vlv_bundle=bundle,
        )

    def test_unrelated_telemetry_keeps_receipt_valid(self) -> None:
        """无关备件上报试压推进全局遥测世代，但原回执绑定备件的读数未变，回执仍可用。"""
        slip = self._issue()
        self.tel.ingest_vlv_point(
            {"item_id": "VLV-105", "value": 12.0, "unit": "bar", "sampled_at": self.AT, "ingested_at": self.AT},
            self.AT,
        )
        self.assertNotIn("VLV-105", slip.vlv_item_ids)
        chk = self.svc.verify_vlv_receipt(slip.vlv_receipt_id)
        self.assertTrue(chk.vlv_valid)
        res = self.svc.submit_vlv_feedback(slip.vlv_receipt_id, "ok", "2026-12-02T10:05:00Z")
        self.assertTrue(res["accepted"])

    def test_bound_item_telemetry_change_invalidates_receipt(self) -> None:
        """绑定备件自身读数更新才使原回执失效。"""
        slip = self._issue()
        self.tel.ingest_vlv_point(
            {"item_id": "VLV-101", "value": 20.0, "unit": "bar", "sampled_at": self.AT, "ingested_at": self.AT},
            self.AT,
        )
        chk = self.svc.verify_vlv_receipt(slip.vlv_receipt_id)
        self.assertFalse(chk.vlv_valid)
        self.assertIn("telemetry", chk.vlv_mismatched)

    def test_unrelated_new_restriction_keeps_receipt_valid(self) -> None:
        """禁装规则改动但未命中清单内备件时，原回执仍可用。"""
        slip = self._issue()
        self.rest.set_vlv_restriction(
            {"item_id": "VLV-105", "reason": "VLV_NEW_HOLD", "win_start": "2026-01-01T00:00:00Z",
             "win_end": "2027-01-01T00:00:00Z", "suspended": True},
            "2026-12-02T10:20:00Z",
        )
        self.assertNotIn("VLV-105", slip.vlv_item_ids)
        self.assertTrue(self.svc.verify_vlv_receipt(slip.vlv_receipt_id).vlv_valid)

    def test_newly_blocked_bound_item_invalidates_receipt_and_feedback(self) -> None:
        """清单内备件被新禁装后回执失效，领料反馈退回（陈旧拦截）。"""
        slip = self._issue()
        self.rest.set_vlv_restriction(
            {"item_id": "VLV-101", "reason": "VLV_CLASS_HOLD", "win_start": "2026-01-01T00:00:00Z",
             "win_end": "2027-01-01T00:00:00Z", "suspended": True},
            "2026-12-02T10:20:00Z",
        )
        self.assertIn("VLV-101", slip.vlv_item_ids)
        chk = self.svc.verify_vlv_receipt(slip.vlv_receipt_id)
        self.assertFalse(chk.vlv_valid)
        self.assertIn("restriction", chk.vlv_mismatched)
        self.assertEqual(chk.vlv_invalid_item_ids, ("VLV-101",))
        with self.assertRaises(GasketStaleReceiptError):
            self.svc.submit_vlv_feedback(slip.vlv_receipt_id, "stale", "2026-12-02T10:25:00Z")

    def test_unrelated_catalog_publish_keeps_receipt_valid(self) -> None:
        """目录上新更合规格的代用件（不在旧清单内）不使原回执失效。"""
        slip = self._issue()
        new_row = {
            "item_id": "VLV-201", "title": "DN80 氟橡胶阀座密封圈 高规格代用件", "zone": "燃油管系",
            "code": "DN80-FKM-25", "tags": ["氟橡胶阀座密封圈", "DN80", "耐油"],
            "base_metric": 25.0, "base_score": 0.95, "exposure_pos": 1, "is_new": True,
            "window_start": "2026-01-01T00:00:00Z", "window_end": "2027-06-01T00:00:00Z",
        }
        self.cat.stage_vlv_batch("scn-new", [new_row], "2026-12-02T10:30:00Z")
        self.cat.publish_vlv_batch("scn-new", self.cat.current_vlv_cat_gen(), "2026-12-02T10:31:00Z")
        self.assertTrue(self.svc.verify_vlv_receipt(slip.vlv_receipt_id).vlv_valid)

    def test_bound_item_mutated_or_removed_invalidates_receipt(self) -> None:
        """绑定备件被回滚下线或本体规格变化时，原回执失效。"""
        slip = self._issue()
        bound = slip.vlv_item_ids[0]
        # 以只含非绑定备件的批次发布后再回滚到基线，会使绑定件消失。
        self.store.connection.execute("DELETE FROM vlv_active_gaskets WHERE gasket_id = ?", (bound,))
        self.store.connection.commit()
        chk = self.svc.verify_vlv_receipt(slip.vlv_receipt_id)
        self.assertFalse(chk.vlv_valid)
        self.assertIn("catalog", chk.vlv_mismatched)
        self.assertEqual(chk.vlv_invalid_item_ids, (bound,))

    def test_same_query_across_systems_issues_separate_receipts(self) -> None:
        """同一管系无关的不同管系同时提交同一句询单，各签一张回执。"""
        slip_a = self._issue("燃油管系")
        slip_b = self._issue("压载管系")
        self.assertNotEqual(slip_a.vlv_receipt_id, slip_b.vlv_receipt_id)
        self.assertEqual(slip_a.vlv_zone, "燃油管系")
        self.assertEqual(slip_b.vlv_zone, "压载管系")
        self.assertEqual(self.svc.load_vlv_receipt(slip_a.vlv_receipt_id).vlv_zone, "燃油管系")
        self.assertEqual(self.svc.load_vlv_receipt(slip_b.vlv_receipt_id).vlv_zone, "压载管系")
        self.assertTrue(self.svc.verify_vlv_receipt(slip_a.vlv_receipt_id).vlv_valid)
        self.assertTrue(self.svc.verify_vlv_receipt(slip_b.vlv_receipt_id).vlv_valid)


if __name__ == "__main__":
    unittest.main()
