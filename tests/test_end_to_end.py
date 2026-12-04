"""端到端集成测试：覆盖 HTTP API、CLI 子命令、乐观锁、回滚、陈旧回执 409 与重启持久化。"""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Tuple

from valvealias.cli import run_vlv_cli
from valvealias.db_store import MarineWalLedger
from valvealias.http_app import create_vlv_http_server
from valvealias.pipeline import GasketLookupPipeline
from valvealias.seed_loader import load_vlv_baseline_seed


class TestGasketEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "valvealias_e2e.sqlite3"
        self.store = MarineWalLedger(self.db_path)
        load_vlv_baseline_seed(self.store.connection)
        self.pipe = GasketLookupPipeline(self.store)
        self.server = create_vlv_http_server("127.0.0.1", 0, self.pipe)
        self.port = int(self.server.server_address[1])
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2.0)
        self.store.close()
        self._tmp.cleanup()

    def _http(self, method: str, path: str, body: Dict[str, Any] | None = None) -> Tuple[int, Dict[str, Any]]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return int(err.code), json.loads(err.read().decode("utf-8"))

    def test_http_healthz_routes_and_query(self) -> None:
        st, hz = self._http("GET", "/healthz")
        self.assertEqual(st, 200)
        self.assertEqual(hz["status"], "ok")
        self.assertEqual(hz["journal_mode"], "wal")

        st, rt = self._http("GET", "/routes")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(rt["routes"]), 10)

        st, qr = self._http(
            "POST",
            "/api/v1/gaskets",
            {'text': 'DN80 大闸皮圈 耐油', 'at': '2026-12-02T10:00:00Z', 'zone': '燃油管系'},
        )
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(qr["gasket_matches"]), 1)
        self.assertTrue(bool(qr["receipt"]["receipt_id"]))

    def test_http_stage_publish_restore_and_conflict(self) -> None:
        rows = [{'item_id': 'VLV-107', 'title': 'DN80 氟橡胶阀座密封圈 加强筋版', 'zone': '燃油管系', 'code': 'DN80-FKM-16R', 'tags': ['氟橡胶阀座密封圈', 'DN80', '耐油', '加强'], 'base_metric': 21.0, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}, {'item_id': '', 'title': '缺失编号的脏备件行', 'zone': '燃油管系', 'code': 'BAD-01', 'tags': ['坏行'], 'base_metric': -5.0, 'base_score': 0.5}, {'item_id': 'VLV-BAD', 'title': '负压力非法记录', 'zone': '燃油管系', 'code': 'BAD-02', 'tags': [], 'base_metric': -12.0, 'base_score': 1.8}]
        st, stg = self._http("POST", "/api/v1/catalog/stage", {"batch_id": "e2e-b1", "rows": rows, "at": "2026-12-02T11:00:00Z"})
        self.assertEqual(st, 200)
        self.assertEqual(stg["accepted_count"], 1)
        self.assertEqual(len(stg["rejected"]), 2)

        st_bad, _ = self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b1", "expected_generation": 9, "at": "2026-12-02T11:01:00Z"})
        self.assertEqual(st_bad, 409)

        st_ok, pub = self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b1", "expected_generation": 1, "at": "2026-12-02T11:02:00Z"})
        self.assertEqual(st_ok, 200)
        self.assertEqual(pub["generation"], 2)

        st_res, rest = self._http("POST", "/api/v1/catalog/restore", {"target_generation": 1, "expected_generation": 2, "at": "2026-12-02T11:03:00Z"})
        self.assertEqual(st_res, 200)
        self.assertEqual(rest["generation"], 3)

    def test_http_stale_receipt_returns_409_and_reload_persists(self) -> None:
        st, qr = self._http("POST", "/api/v1/gaskets", {'text': 'DN80 大闸皮圈 耐油', 'at': '2026-12-02T10:00:00Z', 'zone': '燃油管系'})
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]

        st_v1, v1 = self._http("GET", f"/api/v1/receipts/{rid}")
        self.assertEqual(st_v1, 200)
        self.assertTrue(v1["valid"])

        self._http(
            "POST",
            "/api/v1/lexicon",
            {
                "rule_id": "L-E2E-01",
                "source": "联调别名",
                "canonical": "联调规范词",
                "priority": 15,
                "equiv_group": "e2e-grp",
                "at": "2026-12-02T11:10:00Z",
            },
        )
        st_fb, fb = self._http("POST", f"/api/v1/receipts/{rid}/feedback", {"note": "stale", "at": "2026-12-02T11:11:00Z"})
        self.assertEqual(st_fb, 409)
        self.assertFalse(fb["check"]["valid"])

    def test_http_restriction_survives_restore(self) -> None:
        rows = [{'item_id': 'VLV-107', 'title': 'DN80 氟橡胶阀座密封圈 加强筋版', 'zone': '燃油管系', 'code': 'DN80-FKM-16R', 'tags': ['氟橡胶阀座密封圈', 'DN80', '耐油', '加强'], 'base_metric': 21.0, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self._http("POST", "/api/v1/catalog/stage", {"batch_id": "e2e-b2", "rows": rows, "at": "2026-12-02T11:00:00Z"})
        self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b2", "expected_generation": 1, "at": "2026-12-02T11:01:00Z"})
        self._http(
            "POST",
            "/api/v1/restrictions",
            {
                "item_id": "VLV-101",
                "reason": "VLV_E2E_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
                "at": "2026-12-02T11:02:00Z",
            },
        )
        self._http("POST", "/api/v1/catalog/restore", {"target_generation": 1, "expected_generation": 2, "at": "2026-12-02T11:03:00Z"})
        st, qr = self._http("POST", "/api/v1/gaskets", {'text': 'DN80 大闸皮圈 耐油', 'at': '2026-12-02T10:00:00Z', 'zone': '燃油管系'})
        self.assertEqual(st, 200)
        returned_ids = {item["gasket_id"] for item in qr["gasket_matches"]}
        self.assertNotIn("VLV-101", returned_ids)

    def test_cli_status_query_and_dirty_demo(self) -> None:
        cli_db = str(Path(self._tmp.name) / "cli_demo.sqlite3")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_vlv_cli(["--db", cli_db, "status"])
        self.assertEqual(rc, 0)
        st_data = json.loads(buf.getvalue())
        self.assertEqual(st_data["editions"]["catalog"], 1)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = run_vlv_cli(["--db", cli_db, "demo-dirty"])
        self.assertEqual(rc2, 0)
        dirty_out = json.loads(buf2.getvalue())
        self.assertGreaterEqual(len(dirty_out["stage_isolation"]["rejected"]), 1)

    def test_archetype_specific_flow(self) -> None:
        if "lexicon" == "experiment":
            late_q = dict({'text': 'DN80 大闸皮圈 耐油', 'at': '2026-12-02T10:00:00Z', 'zone': '燃油管系'})
            late_q["at"] = "2026-12-02T20:00:00Z"
            st, qr = self._http("POST", "/api/v1/gaskets", late_q)
            self.assertEqual(st, 200)
            self.assertTrue(qr["breaker_tripped"])
            self.assertEqual(qr["experiment_arm"], "control")
        elif "lexicon" == "dialog_rag":
            revoked_q = dict({'text': 'DN80 大闸皮圈 耐油', 'at': '2026-12-02T10:00:00Z', 'zone': '燃油管系'})
            revoked_q["user_id"] = "guest-expired"
            st, qr = self._http("POST", "/api/v1/gaskets", revoked_q)
            self.assertEqual(st, 200)
            self.assertEqual(len(qr["gasket_matches"]), 0)
            self.assertTrue(bool(qr["grounded_answer"]))
        else:
            st, ed = self._http("GET", "/api/v1/editions")
            self.assertEqual(st, 200)
            self.assertEqual(ed["editions"]["lexicon"], 1)

    def test_reopen_store_persists_editions_and_receipts(self) -> None:
        st, qr = self._http("POST", "/api/v1/gaskets", {'text': 'DN80 大闸皮圈 耐油', 'at': '2026-12-02T10:00:00Z', 'zone': '燃油管系'})
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]
        reopened = MarineWalLedger(self.db_path)
        try:
            pipe2 = GasketLookupPipeline(reopened)
            chk = pipe2.verify_vlv_receipt(rid)
            self.assertTrue(chk["valid"])
        finally:
            reopened.close()

    def test_http_bad_request_and_not_found_handled(self) -> None:
        st404, _ = self._http("GET", "/api/v1/does-not-exist")
        self.assertEqual(st404, 404)
        st400, _ = self._http("POST", "/api/v1/catalog/stage", {"batch_id": "bad", "rows": "not-a-list"})
        self.assertEqual(st400, 400)

    def test_http_unrelated_telemetry_keeps_receipt_and_zone_isolation(self) -> None:
        """无关备件试压不使回执失效；不同管系同询单各签 200 有效回执。"""
        st, qr1 = self._http("POST", "/api/v1/gaskets", {'text': 'DN80 大闸皮圈 耐油', 'at': '2026-12-02T10:00:00Z', 'zone': '燃油管系'})
        st2, qr2 = self._http("POST", "/api/v1/gaskets", {'text': 'DN80 大闸皮圈 耐油', 'at': '2026-12-02T10:00:00Z', 'zone': '压载管系'})
        self.assertEqual(st, 200)
        self.assertEqual(st2, 200)
        self.assertNotEqual(qr1["receipt"]["receipt_id"], qr2["receipt"]["receipt_id"])
        self.assertEqual(qr1["receipt"]["hull_system"], "燃油管系")
        self.assertEqual(qr2["receipt"]["hull_system"], "压载管系")

        for rid in (qr1["receipt"]["receipt_id"], qr2["receipt"]["receipt_id"]):
            st_v, v = self._http("GET", f"/api/v1/receipts/{rid}")
            self.assertEqual(st_v, 200)
            self.assertTrue(v["valid"])

        # 上报与两张回执绑定清单均无关的备件试压读数。
        bound = set(qr1["receipt"]["item_ids"]) | set(qr2["receipt"]["item_ids"])
        unrelated = "VLV-105"
        if unrelated in bound:
            unrelated = "VLV-104"
        self._http("POST", "/api/v1/telemetry", {"item_id": unrelated, "value": 99.0, "unit": "bar", "sampled_at": "2026-12-02T10:00:00Z", "ingested_at": "2026-12-02T10:00:00Z"})
        for rid in (qr1["receipt"]["receipt_id"], qr2["receipt"]["receipt_id"]):
            st_v2, v2 = self._http("GET", f"/api/v1/receipts/{rid}")
            self.assertEqual(st_v2, 200)
            self.assertTrue(v2["valid"])


if __name__ == "__main__":
    unittest.main()
