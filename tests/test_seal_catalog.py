"""M2 密封件目录暂存与回滚单元测试（覆盖 TRAP-05 / TRAP-23）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from valvealias.db_store import MarineWalLedger
from valvealias.seed_loader import load_vlv_baseline_seed
from valvealias.seal_catalog.service import GasketCatalogConflictError, GasketCatalogService


class TestGasketCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = MarineWalLedger(Path(self._tmp.name) / "valvealias.sqlite3")
        load_vlv_baseline_seed(self.store.connection)
        self.svc = GasketCatalogService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_stage_isolates_dirty_rows(self) -> None:
        """TRAP-05: 暂存批次自动隔离缺编号或非法坏行，同时保留合法行且不改在线目录。"""
        before_ids = {it.gasket_id for it in self.svc.list_vlv_items()}
        rows = [{'item_id': 'VLV-107', 'title': 'DN80 氟橡胶阀座密封圈 加强筋版', 'zone': '燃油管系', 'code': 'DN80-FKM-16R', 'tags': ['氟橡胶阀座密封圈', 'DN80', '耐油', '加强'], 'base_metric': 21.0, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}, {'item_id': '', 'title': '缺失编号的脏备件行', 'zone': '燃油管系', 'code': 'BAD-01', 'tags': ['坏行'], 'base_metric': -5.0, 'base_score': 0.5}, {'item_id': 'VLV-BAD', 'title': '负压力非法记录', 'zone': '燃油管系', 'code': 'BAD-02', 'tags': [], 'base_metric': -12.0, 'base_score': 1.8}]
        summary = self.svc.stage_vlv_batch("batch-dirty-01", rows, "2026-12-02T11:00:00Z")
        self.assertEqual(summary.vlv_accepted_n, 1)
        self.assertEqual(len(summary.vlv_rejected_rows), 2)
        after_ids = {it.gasket_id for it in self.svc.list_vlv_items()}
        self.assertEqual(before_ids, after_ids)

    def test_optimistic_lock_and_monotonic_restore(self) -> None:
        """TRAP-23: 发布与回滚强制校验预期世代，回滚后目录世代继续单调递增。"""
        valid_rows = [{'item_id': 'VLV-107', 'title': 'DN80 氟橡胶阀座密封圈 加强筋版', 'zone': '燃油管系', 'code': 'DN80-FKM-16R', 'tags': ['氟橡胶阀座密封圈', 'DN80', '耐油', '加强'], 'base_metric': 21.0, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.svc.stage_vlv_batch("batch-v2", valid_rows, "2026-12-02T11:00:00Z")
        with self.assertRaises(GasketCatalogConflictError):
            self.svc.publish_vlv_batch("batch-v2", expected_gen := 99, "2026-12-02T11:01:00Z")
        pub = self.svc.publish_vlv_batch("batch-v2", 1, "2026-12-02T11:02:00Z")
        self.assertEqual(pub.vlv_generation, 2)
        with self.assertRaises(GasketCatalogConflictError):
            self.svc.restore_vlv_generation(1, 1, "2026-12-02T11:03:00Z")
        rest = self.svc.restore_vlv_generation(1, 2, "2026-12-02T11:04:00Z")
        self.assertEqual(rest.vlv_generation, 3)
        self.assertEqual(self.svc.current_vlv_cat_gen(), 3)

    def test_publish_updates_active_catalog_and_snapshot(self) -> None:
        valid_rows = [{'item_id': 'VLV-107', 'title': 'DN80 氟橡胶阀座密封圈 加强筋版', 'zone': '燃油管系', 'code': 'DN80-FKM-16R', 'tags': ['氟橡胶阀座密封圈', 'DN80', '耐油', '加强'], 'base_metric': 21.0, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        new_id = valid_rows[0]["item_id"]
        self.svc.stage_vlv_batch("batch-live", valid_rows, "2026-12-02T11:00:00Z")
        ed = self.svc.publish_vlv_batch("batch-live", 1, "2026-12-02T11:05:00Z")
        self.assertEqual(ed.vlv_generation, 2)
        ids = {it.gasket_id for it in self.svc.list_vlv_items()}
        self.assertIn(new_id, ids)

    def test_publish_empty_batch_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.publish_vlv_batch("non-existent-batch", 1, "2026-12-02T11:05:00Z")

    def test_restore_missing_generation_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.restore_vlv_generation(999, 1, "2026-12-02T11:05:00Z")

    def test_stage_empty_batch_id_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.stage_vlv_batch("   ", [], "2026-12-02T11:05:00Z")


if __name__ == "__main__":
    unittest.main()
