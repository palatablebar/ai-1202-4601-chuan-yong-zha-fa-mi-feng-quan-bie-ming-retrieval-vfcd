import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

from valvealias.gasket_lexicon.contracts import GasketParsedQuery
from valvealias.marine_spec_gate.contracts import GasketVisibilitySnapshot
from valvealias.fit_ranker.contracts import GasketRankingPlan
from valvealias.seal_catalog.contracts import GasketCatalogItem
from valvealias.pressure_telemetry.contracts import GasketSignalBundle
from valvealias.requisition_audit.contracts import GasketEditionVector, GasketReceiptCheck, RequisitionSlip
from valvealias.requisition_audit.slip_ledger import (
    vlv_atomic_write_json,
    vlv_build_receipt_id,
    vlv_compare_bound_fingerprints,
    vlv_compare_editions,
    vlv_compute_edition_digest,
)


class GasketStaleReceiptError(RuntimeError):
    def __init__(self, vlv_chk: GasketReceiptCheck) -> None:
        super().__init__(vlv_chk.vlv_block_reason)
        self.vlv_check = vlv_chk


class GasketAuditService:
    def __init__(self, vlv_conn: sqlite3.Connection) -> None:
        self._vlv_conn = vlv_conn

    def read_vlv_editions(self) -> GasketEditionVector:
        vlv_rows = self._vlv_conn.execute("SELECT vlv_domain_slot, vlv_generation FROM vlv_edition_ledger").fetchall()
        vlv_vals = {str(sl): int(gn) for sl, gn in vlv_rows}
        return GasketEditionVector(
            vlv_lex_g=vlv_vals.get("lexicon", 1),
            vlv_cat_g=vlv_vals.get("catalog", 1),
            vlv_res_g=vlv_vals.get("restriction", 1),
            vlv_tel_g=vlv_vals.get("telemetry", 1),
        )

    def _vlv_fetch_items(self, vlv_ids: Sequence[str]) -> Dict[str, GasketCatalogItem]:
        vlv_out: Dict[str, GasketCatalogItem] = {}
        for vlv_row in self._vlv_conn.execute(
            "SELECT gasket_id, gasket_title, hull_system, gasket_code, gasket_tags_json, seal_pressure_bar, "
            "vlv_base_score, gasket_exp_pos, gasket_is_new, vlv_win_start, vlv_win_end, gasket_meta_json "
            "FROM vlv_active_gaskets"
        ).fetchall():
            if str(vlv_row[0]) in vlv_ids:
                vlv_out[str(vlv_row[0])] = GasketCatalogItem(
                    gasket_id=str(vlv_row[0]),
                    gasket_title=vlv_row[1],
                    hull_system=vlv_row[2],
                    gasket_code=vlv_row[3],
                    vlv_tags=tuple(json.loads(vlv_row[4])),
                    seal_pressure_bar=float(vlv_row[5]),
                    vlv_base_score=float(vlv_row[6]),
                    gasket_exp_pos=int(vlv_row[7]),
                    gasket_is_new=bool(vlv_row[8]),
                    vlv_win_start=vlv_row[9],
                    vlv_win_end=vlv_row[10],
                    vlv_meta=json.loads(vlv_row[11]),
                )
        return vlv_out

    def _vlv_blocked_reasons(self, vlv_ids: Sequence[str], vlv_at: str) -> Dict[str, str]:
        """按回执签发时点，基于独立禁装表还原每个绑定备件的禁装原因（无则空串）。"""
        vlv_reasons: Dict[str, str] = {}
        for vlv_row in self._vlv_conn.execute(
            "SELECT gasket_id, vlv_block_reason, vlv_win_start, vlv_win_end, vlv_is_blocked "
            "FROM vlv_restriction_rules ORDER BY gasket_id ASC, vlv_win_start ASC"
        ).fetchall():
            vlv_iid = str(vlv_row[0])
            if vlv_iid not in vlv_ids or vlv_iid in vlv_reasons:
                continue
            if bool(vlv_row[4]) and vlv_row[2] <= vlv_at < vlv_row[3]:
                vlv_reasons[vlv_iid] = str(vlv_row[1])
        return vlv_reasons

    def vlv_build_bound_fingerprints(
        self,
        vlv_iids: Sequence[str],
        vlv_sigs: Mapping[str, Any],
        vlv_at: str,
    ) -> Dict[str, Dict[str, Any]]:
        """固化回执签发时每个绑定备件在本体中库中的目录/禁装/遥测指纹。"""
        vlv_fps: Dict[str, Dict[str, Any]] = {}
        vlv_items = self._vlv_fetch_items(vlv_iids)
        vlv_blocked = self._vlv_blocked_reasons(vlv_iids, vlv_at)
        for vlv_iid in sorted(vlv_iids):
            vlv_item = vlv_items.get(vlv_iid)
            vlv_sig = vlv_sigs.get(vlv_iid)
            if vlv_sig is None:
                # 未显式传入召回期的遥测包时，按同一签发时点回落在本体内最新读数。
                vlv_sig = self.vlv_live_signal(vlv_iid, vlv_at)
            vlv_fps[vlv_iid] = {
                "present": vlv_item is not None,
                "title": vlv_item.gasket_title if vlv_item else "",
                "spec_code": vlv_item.gasket_code if vlv_item else "",
                "seal_pressure_bar": vlv_item.seal_pressure_bar if vlv_item else -1.0,
                "win_start": vlv_item.vlv_win_start if vlv_item else "",
                "win_end": vlv_item.vlv_win_end if vlv_item else "",
                "blocked_reason": vlv_blocked.get(vlv_iid, ""),
                "telemetry": self._vlv_signal_fingerprint(vlv_sig),
            }
        return vlv_fps

    @staticmethod
    def _vlv_signal_fingerprint(vlv_sig: Any) -> str:
        if vlv_sig is None:
            return ""
        vlv_val = round(float(vlv_sig.vlv_canon_val), 6)
        return f"{vlv_sig.vlv_src_kind}|{vlv_sig.vlv_schema_ver}|{vlv_val:.6f}"

    def _vlv_live_fingerprints(self, vlv_iids: Sequence[str], vlv_at: str) -> Dict[str, Dict[str, Any]]:
        """由当前主目录、独立禁装表与试压流水实时组装绑定备件的在线指纹。"""
        vlv_items = self._vlv_fetch_items(vlv_iids)
        vlv_blocked = self._vlv_blocked_reasons(vlv_iids, vlv_at)
        vlv_out: Dict[str, Dict[str, Any]] = {}
        for vlv_iid in sorted(vlv_iids):
            vlv_item = vlv_items.get(vlv_iid)
            if vlv_item is None:
                vlv_out[vlv_iid] = {"present": False, "blocked_reason": vlv_blocked.get(vlv_iid, ""), "telemetry": ""}
                continue
            vlv_sig = self.vlv_live_signal(vlv_iid, vlv_at)
            if vlv_sig is None:
                # 与召回期一致：无可用实测时回落为目录标称值。
                vlv_sig = _VL_Signal(vlv_item.seal_pressure_bar, "catalog_fallback", "nominal")
            vlv_out[vlv_iid] = {
                "present": True,
                "title": vlv_item.gasket_title,
                "spec_code": vlv_item.gasket_code,
                "seal_pressure_bar": vlv_item.seal_pressure_bar,
                "win_start": vlv_item.vlv_win_start,
                "win_end": vlv_item.vlv_win_end,
                "blocked_reason": vlv_blocked.get(vlv_iid, ""),
                "telemetry": self._vlv_signal_fingerprint(vlv_sig),
            }
        return vlv_out

    def vlv_live_signal(self, vlv_iid: str, vlv_at: str) -> Optional[Any]:
        """读取该备件在签发时点之后仍可用的最新一条试压读数（按采样/到达双时点约束）。"""
        from valvealias.pressure_telemetry.contracts import GasketTelemetryPoint
        from valvealias.pressure_telemetry.bar_readings import vlv_convert_to_canonical_unit

        vlv_rows = self._vlv_conn.execute(
            "SELECT gasket_id, vlv_obs_val, vlv_obs_unit, vlv_schema_ver, vlv_sampled_at, vlv_arrived_at, "
            "vlv_exp_arm, vlv_arm_impr, vlv_arm_fail FROM vlv_telemetry_feed WHERE gasket_id = ?",
            (vlv_iid,),
        ).fetchall()
        vlv_best = None
        for vlv_row in vlv_rows:
            vlv_pt = GasketTelemetryPoint(
                gasket_id=str(vlv_row[0]),
                vlv_obs_val=float(vlv_row[1]),
                vlv_obs_unit=str(vlv_row[2]),
                vlv_schema_ver=str(vlv_row[3]),
                vlv_sampled_at=str(vlv_row[4]),
                vlv_arrived_at=str(vlv_row[5]),
                vlv_exp_arm=str(vlv_row[6]),
                vlv_arm_impr=int(vlv_row[7]),
                vlv_arm_fail=int(vlv_row[8]),
            )
            if not (vlv_pt.vlv_sampled_at <= vlv_at and vlv_pt.vlv_arrived_at <= vlv_at):
                continue
            if vlv_best is None or (vlv_pt.vlv_sampled_at, vlv_pt.vlv_arrived_at) >= (
                vlv_best.vlv_sampled_at,
                vlv_best.vlv_arrived_at,
            ):
                vlv_best = vlv_pt
        if vlv_best is None:
            return None
        try:
            vlv_cv, _ = vlv_convert_to_canonical_unit(vlv_best.vlv_obs_val, vlv_best.vlv_obs_unit)
        except ValueError:
            return None
        return _VL_Signal(vlv_cv, "telemetry_live", vlv_best.vlv_schema_ver)

    def issue_vlv_receipt(
        self,
        vlv_parsed: GasketParsedQuery,
        vlv_vis: GasketVisibilitySnapshot,
        vlv_plan: GasketRankingPlan,
        vlv_cat_gen: int,
        vlv_tel_gen: int,
        vlv_at: str,
        vlv_export: Optional[Path] = None,
        vlv_zone: str = "",
        vlv_bundle: Optional[GasketSignalBundle] = None,
    ) -> RequisitionSlip:
        vlv_editions = GasketEditionVector(
            vlv_lex_g=vlv_parsed.vlv_lex_gen,
            vlv_cat_g=vlv_cat_gen,
            vlv_res_g=vlv_vis.vlv_rest_gen,
            vlv_tel_g=vlv_tel_gen,
        )
        vlv_iids = tuple(e.gasket_id for e in vlv_plan.vlv_entries)
        vlv_sigs = vlv_bundle.vlv_signals if vlv_bundle is not None else {}
        vlv_fps = self.vlv_build_bound_fingerprints(vlv_iids, vlv_sigs, vlv_at)
        vlv_dig = vlv_compute_edition_digest(vlv_editions, vlv_iids, vlv_plan.vlv_outcome_code, vlv_zone)
        vlv_rid = vlv_build_receipt_id(vlv_at, vlv_parsed.gasket_query, vlv_dig, vlv_zone)
        with self._vlv_conn:
            self._vlv_conn.execute(
                "INSERT OR REPLACE INTO vlv_issued_receipts "
                "(vlv_receipt_id, vlv_issued_at, vlv_query_text, vlv_hull_system, vlv_outcome_code, vlv_editions_json, vlv_edition_digest, vlv_result_ids_json, vlv_item_fps_json, vlv_feedback_cnt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT vlv_feedback_cnt FROM vlv_issued_receipts WHERE vlv_receipt_id = ?), 0))",
                (
                    vlv_rid,
                    vlv_at,
                    vlv_parsed.gasket_query,
                    vlv_zone,
                    vlv_plan.vlv_outcome_code,
                    json.dumps(vlv_editions.serialize_vlv_editions(), sort_keys=True),
                    vlv_dig,
                    json.dumps(list(vlv_iids), ensure_ascii=False),
                    json.dumps(vlv_fps, sort_keys=True, ensure_ascii=False),
                    vlv_rid,
                ),
            )
        vlv_slip = RequisitionSlip(
            vlv_receipt_id=vlv_rid,
            vlv_issued_at=vlv_at,
            vlv_query_text=vlv_parsed.gasket_query,
            vlv_outcome_code=vlv_plan.vlv_outcome_code,
            vlv_editions=vlv_editions,
            vlv_edition_digest=vlv_dig,
            vlv_item_ids=vlv_iids,
            vlv_feedback_cnt=0,
            vlv_zone=vlv_zone,
            vlv_item_fps=vlv_fps,
        )
        if vlv_export is not None:
            vlv_atomic_write_json(vlv_export, vlv_slip.serialize_vlv_receipt())
        return vlv_slip

    def load_vlv_receipt(self, vlv_receipt_id: str) -> Optional[RequisitionSlip]:
        vlv_row = self._vlv_conn.execute(
            "SELECT vlv_receipt_id, vlv_issued_at, vlv_query_text, vlv_hull_system, vlv_outcome_code, vlv_editions_json, vlv_edition_digest, vlv_result_ids_json, vlv_item_fps_json, vlv_feedback_cnt "
            "FROM vlv_issued_receipts WHERE vlv_receipt_id = ?",
            (vlv_receipt_id,),
        ).fetchone()
        if vlv_row is None:
            return None
        vlv_ed = json.loads(vlv_row[5])
        return RequisitionSlip(
            vlv_receipt_id=vlv_row[0],
            vlv_issued_at=vlv_row[1],
            vlv_query_text=vlv_row[2],
            vlv_outcome_code=vlv_row[4],
            vlv_editions=GasketEditionVector(
                vlv_lex_g=int(vlv_ed["lexicon"]),
                vlv_cat_g=int(vlv_ed["catalog"]),
                vlv_res_g=int(vlv_ed["restriction"]),
                vlv_tel_g=int(vlv_ed["telemetry"]),
            ),
            vlv_edition_digest=vlv_row[6],
            vlv_item_ids=tuple(json.loads(vlv_row[7])),
            vlv_feedback_cnt=int(vlv_row[9]),
            vlv_zone=str(vlv_row[3]),
            vlv_item_fps=json.loads(vlv_row[8]) if vlv_row[8] else {},
        )

    def verify_vlv_receipt(self, vlv_receipt_id: str) -> GasketReceiptCheck:
        vlv_slip = self.load_vlv_receipt(vlv_receipt_id)
        if vlv_slip is None:
            return GasketReceiptCheck(vlv_receipt_id=vlv_receipt_id, vlv_valid=False, vlv_block_reason="VLV_RECEIPT_NOT_FOUND")
        vlv_live = self._vlv_live_fingerprints(vlv_slip.vlv_item_ids, vlv_slip.vlv_issued_at)
        vlv_bound_ed = vlv_slip.vlv_editions.serialize_vlv_editions()
        vlv_live_ed = self.read_vlv_editions().serialize_vlv_editions()
        if not vlv_slip.vlv_item_fps:
            # 旧版回执缺少逐件指纹：退化为严格四维世代比对，避免空指纹绕过核验。
            return vlv_compare_editions(vlv_receipt_id, vlv_slip.vlv_editions, self.read_vlv_editions())
        return vlv_compare_bound_fingerprints(
            vlv_receipt_id,
            vlv_slip.vlv_item_fps,
            vlv_live,
            vlv_bound_ed,
            vlv_live_ed,
        )

    def submit_vlv_feedback(self, vlv_receipt_id: str, vlv_note: str, vlv_at: str) -> Dict[str, Any]:
        vlv_chk = self.verify_vlv_receipt(vlv_receipt_id)
        if not vlv_chk.vlv_valid:
            raise GasketStaleReceiptError(vlv_chk)
        with self._vlv_conn:
            self._vlv_conn.execute(
                "UPDATE vlv_issued_receipts SET vlv_feedback_cnt = vlv_feedback_cnt + 1 WHERE vlv_receipt_id = ?",
                (vlv_receipt_id,),
            )
            self._vlv_conn.execute(
                "INSERT INTO vlv_runtime_state (vlv_state_key, vlv_state_json, vlv_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(vlv_state_key) DO UPDATE SET vlv_state_json=excluded.vlv_state_json, vlv_updated_at=excluded.vlv_updated_at",
                (f"vlv_fb:{vlv_receipt_id}", json.dumps({"note": vlv_note, "at": vlv_at}, ensure_ascii=False), vlv_at),
            )
        vlv_upd = self.load_vlv_receipt(vlv_receipt_id)
        return {
            "receipt_id": vlv_receipt_id,
            "accepted": True,
            "feedback_count": vlv_upd.vlv_feedback_cnt if vlv_upd else 1,
            "live_editions": vlv_chk.vlv_live_ed,
        }


class _VL_Signal:
    """用于组装在线检核的最小信号视图（与 GasketResolvedSignal 字段兼容）。"""

    __slots__ = ("vlv_canon_val", "vlv_src_kind", "vlv_schema_ver")

    def __init__(self, vlv_canon_val: float, vlv_src_kind: str, vlv_schema_ver: str) -> None:
        self.vlv_canon_val = vlv_canon_val
        self.vlv_src_kind = vlv_src_kind
        self.vlv_schema_ver = vlv_schema_ver
