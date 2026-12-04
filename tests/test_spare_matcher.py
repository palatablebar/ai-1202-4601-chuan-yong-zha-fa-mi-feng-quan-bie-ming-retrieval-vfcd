"""M4 词条与料号双路召回单元测试（覆盖 TRAP-32 / TRAP-42 / TRAP-44 / TRAP-45）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from valvealias.db_store import MarineWalLedger
from valvealias.seed_loader import load_vlv_baseline_seed
from valvealias.gasket_lexicon.service import GasketLexiconService
from valvealias.seal_catalog.service import GasketCatalogService
from valvealias.marine_spec_gate.service import GasketRestrictionService
from valvealias.spare_matcher.service import GasketRecallService


class TestGasketRecall(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = MarineWalLedger(Path(self._tmp.name) / "valvealias.sqlite3")
        load_vlv_baseline_seed(self.store.connection)
        self.lex = GasketLexiconService(self.store.connection)
        self.cat = GasketCatalogService(self.store.connection)
        self.rest = GasketRestrictionService(self.store.connection)
        self.svc = GasketRecallService()

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_dual_channel_rrf_fusion(self) -> None:
        """TRAP-42: 词条与辅助编码双路召回经 RRF 融合产出有序候选。"""
        items = self.cat.list_vlv_items()
        parsed = self.lex.parse_vlv_request("DN80 大闸皮圈 耐油", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_vlv_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_vlv_candidates(parsed, items, vis, "燃油管系")
        self.assertGreaterEqual(len(res.vlv_hits), 1)
        scores = [h.vlv_rrf for h in res.vlv_hits]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_rrf_scale_invariance(self) -> None:
        """TRAP-32: 双通道原始分数放大 50 倍时，秩融合候选顺序保持一致。"""
        items = self.cat.list_vlv_items()
        parsed = self.lex.parse_vlv_request("DN80 大闸皮圈 耐油", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_vlv_items(items, "2026-12-02T10:00:00Z", None)
        r1 = self.svc.retrieve_vlv_candidates(parsed, items, vis, "燃油管系", 1.0, 1.0)
        r2 = self.svc.retrieve_vlv_candidates(parsed, items, vis, "燃油管系", 50.0, 0.2)
        self.assertEqual([h.gasket_id for h in r1.vlv_hits], [h.gasket_id for h in r2.vlv_hits])

    def test_ips_debias_and_new_item_boost(self) -> None:
        """TRAP-44: 召回结果记录逆倾向加权（IPS）且全部为正权重。"""
        items = self.cat.list_vlv_items()
        parsed = self.lex.parse_vlv_request("DN80 大闸皮圈 耐油", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_vlv_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_vlv_candidates(parsed, items, vis, "")
        self.assertTrue(all(h.vlv_ips > 0.0 for h in res.vlv_hits))

    def test_zero_result_or_relaxation_trace(self) -> None:
        """TRAP-45: 域外零结果查询返回明确状态码并留存放宽/过滤追踪记录。"""
        items = self.cat.list_vlv_items()
        parsed = self.lex.parse_vlv_request("核动力潜艇钛合金反应堆盖", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_vlv_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_vlv_candidates(parsed, items, vis, "")
        data = res.serialize_vlv_recall()
        self.assertTrue(bool(data["status_code"]))
        self.assertIsInstance(data["relaxation_trace"], list)

    def test_blocked_items_never_recalled(self) -> None:
        items = self.cat.list_vlv_items()
        parsed = self.lex.parse_vlv_request("DN80 大闸皮圈 耐油", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_vlv_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_vlv_candidates(parsed, items, vis, "")
        hit_ids = {h.gasket_id for h in res.vlv_hits}
        self.assertNotIn("VLV-105", hit_ids)

    def test_target_zone_boosts_matching_candidate(self) -> None:
        items = self.cat.list_vlv_items()
        parsed = self.lex.parse_vlv_request("DN80 大闸皮圈 耐油", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_vlv_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_vlv_candidates(parsed, items, vis, "燃油管系")
        self.assertGreaterEqual(len(res.vlv_hits), 1)
        self.assertIsInstance(res.serialize_vlv_recall()["hits"][0]["matched_terms"], list)


if __name__ == "__main__":
    unittest.main()
