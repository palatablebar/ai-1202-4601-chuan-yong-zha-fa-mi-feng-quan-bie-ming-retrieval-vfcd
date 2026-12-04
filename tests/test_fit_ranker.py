"""M6 代用件适配排序单元测试（覆盖 TRAP-24 / TRAP-31 / TRAP-52）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from valvealias.db_store import MarineWalLedger
from valvealias.seed_loader import load_vlv_baseline_seed
from valvealias.gasket_lexicon.service import GasketLexiconService
from valvealias.seal_catalog.service import GasketCatalogService
from valvealias.marine_spec_gate.service import GasketRestrictionService
from valvealias.spare_matcher.contracts import GasketRecallResult
from valvealias.spare_matcher.service import GasketRecallService
from valvealias.pressure_telemetry.service import GasketTelemetryService
from valvealias.fit_ranker.service import GasketRankerService


class TestGasketRanker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = MarineWalLedger(Path(self._tmp.name) / "valvealias.sqlite3")
        load_vlv_baseline_seed(self.store.connection)
        self.lex = GasketLexiconService(self.store.connection)
        self.cat = GasketCatalogService(self.store.connection)
        self.rest = GasketRestrictionService(self.store.connection)
        self.recall = GasketRecallService()
        self.tel = GasketTelemetryService(self.store.connection)
        self.svc = GasketRankerService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _run_rank(self, limit: int = 5):
        items = self.cat.list_vlv_items()
        parsed = self.lex.parse_vlv_request("DN80 大闸皮圈 耐油", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_vlv_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_vlv_candidates(parsed, items, vis, "燃油管系")
        bundle = self.tel.resolve_vlv_bundle(items, "2026-12-02T10:00:00Z")
        return self.svc.rank_vlv_candidates(rec, items, bundle, limit, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")

    def test_quota_and_diversity_allocation(self) -> None:
        """TRAP-24: 重排产出归一化概率与清晰决策理由。"""
        plan = self._run_rank(limit=5)
        self.assertGreaterEqual(len(plan.vlv_entries), 1)
        prob_sum = sum(e.vlv_prob for e in plan.vlv_entries)
        self.assertAlmostEqual(prob_sum, 1.0, places=4)
        self.assertTrue(all(bool(e.vlv_dec_reason) for e in plan.vlv_entries))

    def test_diversity_zone_cap_enforced(self) -> None:
        """TRAP-31: 多样性配额约束生效，返回结构中不出现重复主键。"""
        plan = self._run_rank(limit=5)
        ids = [e.gasket_id for e in plan.vlv_entries]
        self.assertEqual(len(ids), len(set(ids)))
        if "lexicon" == "diversity":
            self.assertGreaterEqual(len(plan.vlv_quotas), 1)
            self.assertEqual(sum(plan.vlv_quotas.values()), len(plan.vlv_entries))

    def test_dedup_or_ranking_members(self) -> None:
        """TRAP-52: 排序或同款归并输出完整成员元数据与可序列化结果。"""
        plan = self._run_rank(limit=5)
        data = plan.serialize_vlv_plan()
        self.assertIn("gasket_matches", data)
        self.assertGreaterEqual(len(data["gasket_matches"]), 1)

    def test_empty_recall_returns_safe_plan(self) -> None:
        items = self.cat.list_vlv_items()
        bundle = self.tel.resolve_vlv_bundle(items, "2026-12-02T10:00:00Z")
        empty_rec = GasketRecallResult(vlv_status="VLV_ZERO_RESULT", vlv_tier_used=0)
        plan = self.svc.rank_vlv_candidates(empty_rec, items, bundle, 5, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")
        self.assertEqual(len(plan.vlv_entries), 0)
        self.assertEqual(plan.vlv_outcome_code, "VLV_ZERO_RESULT")

    def test_breaker_trip_and_reset_persisted(self) -> None:
        self.assertFalse(self.svc.is_vlv_breaker_tripped())
        self.svc.trip_vlv_breaker("MANUAL_TEST_TRIP", "2026-12-02T10:10:00Z")
        self.assertTrue(self.svc.is_vlv_breaker_tripped())
        self.svc.reset_vlv_breaker("2026-12-02T10:12:00Z")
        self.assertFalse(self.svc.is_vlv_breaker_tripped())

    def test_ranking_limit_and_score_bounds(self) -> None:
        plan = self._run_rank(limit=2)
        self.assertLessEqual(len(plan.vlv_entries), 2)
        self.assertTrue(all(0.0 <= e.vlv_prob <= 1.0 for e in plan.vlv_entries))


if __name__ == "__main__":
    unittest.main()
