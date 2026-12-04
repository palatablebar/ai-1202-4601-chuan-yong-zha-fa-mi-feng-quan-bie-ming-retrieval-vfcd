"""M3 耐压公差与禁装校核单元测试（覆盖 TRAP-19 / TRAP-43）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from valvealias.db_store import MarineWalLedger
from valvealias.seed_loader import load_vlv_baseline_seed
from valvealias.seal_catalog.service import GasketCatalogService
from valvealias.marine_spec_gate.service import GasketRestrictionService


class TestGasketRestriction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = MarineWalLedger(Path(self._tmp.name) / "valvealias.sqlite3")
        load_vlv_baseline_seed(self.store.connection)
        self.cat = GasketCatalogService(self.store.connection)
        self.svc = GasketRestrictionService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_half_open_window_boundary(self) -> None:
        """TRAP-19: 左闭右开有效窗 [start, end) 在起点生效、终点精确释放。"""
        self.svc.set_vlv_restriction(
            {
                "item_id": "VLV-101",
                "reason": "VLV_WINDOW_TEST",
                "win_start": "2026-12-02T11:00:00Z",
                "win_end": "2026-12-02T12:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:50:00Z",
        )
        items = self.cat.list_vlv_items()
        vis_start = self.svc.evaluate_vlv_items(items, "2026-12-02T11:00:00Z", None)
        vis_end = self.svc.evaluate_vlv_items(items, "2026-12-02T12:00:00Z", None)
        self.assertNotIn("VLV-101", vis_start.vlv_visible_ids)
        self.assertIn("VLV-101", vis_end.vlv_visible_ids)

    def test_restriction_survives_catalog_restore(self) -> None:
        """TRAP-43: 独立禁售约束不随目录回滚至旧世代而复活已禁售项。"""
        valid_rows = [{'item_id': 'VLV-107', 'title': 'DN80 氟橡胶阀座密封圈 加强筋版', 'zone': '燃油管系', 'code': 'DN80-FKM-16R', 'tags': ['氟橡胶阀座密封圈', 'DN80', '耐油', '加强'], 'base_metric': 21.0, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.cat.stage_vlv_batch("b-r1", valid_rows, "2026-12-02T11:00:00Z")
        self.cat.publish_vlv_batch("b-r1", 1, "2026-12-02T11:05:00Z")
        self.svc.set_vlv_restriction(
            {
                "item_id": "VLV-101",
                "reason": "VLV_PERSISTENT_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:06:00Z",
        )
        self.cat.restore_vlv_generation(1, 2, "2026-12-02T11:07:00Z")
        vis = self.svc.evaluate_vlv_items(self.cat.list_vlv_items(), "2026-12-02T11:08:00Z", None)
        self.assertNotIn("VLV-101", vis.vlv_visible_ids)
        self.assertNotIn("VLV-105", vis.vlv_visible_ids)

    def test_set_restriction_increments_generation(self) -> None:
        g0 = self.svc.current_vlv_rest_gen()
        res = self.svc.set_vlv_restriction(
            {
                "item_id": "VLV-101",
                "reason": "VLV_TEMP_BLOCK",
                "win_start": "2026-02-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:00:00Z",
        )
        self.assertEqual(res["restriction_generation"], g0 + 1)

    def test_release_restriction_restores_visibility(self) -> None:
        self.svc.set_vlv_restriction(
            {
                "item_id": "VLV-105",
                "reason": "VLV_RELEASED",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": False,
            },
            "2026-12-02T10:00:00Z",
        )
        vis = self.svc.evaluate_vlv_items(self.cat.list_vlv_items(), "2026-12-02T10:10:00Z", None)
        self.assertIn("VLV-105", vis.vlv_visible_ids)

    def test_grant_expiry_and_revocation(self) -> None:
        self.svc.upsert_vlv_grant(
            {
                "user_id": "auditor-temp",
                "tenant": "default",
                "role": "reviewer",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "revoked": True,
            },
            "2026-12-02T10:00:00Z",
        )
        grant = self.svc.get_vlv_grant("auditor-temp")
        self.assertIsNotNone(grant)
        vis = self.svc.evaluate_vlv_items(self.cat.list_vlv_items(), "2026-12-02T10:05:00Z", "auditor-temp")
        self.assertTrue(vis.vlv_all_masked)
        self.assertEqual(len(vis.vlv_visible_ids), 0)

    def test_invalid_restriction_window_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.set_vlv_restriction(
                {
                    "item_id": "VLV-101",
                    "win_start": "2026-12-10T00:00:00Z",
                    "win_end": "2026-12-01T00:00:00Z",
                },
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
