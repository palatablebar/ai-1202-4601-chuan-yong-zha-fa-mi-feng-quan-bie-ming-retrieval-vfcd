import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

from valvealias.gasket_lexicon.contracts import GasketParsedQuery
from valvealias.marine_spec_gate.contracts import GasketVisibilitySnapshot
from valvealias.fit_ranker.contracts import GasketRankingPlan
from valvealias.requisition_audit.contracts import GasketEditionVector, GasketReceiptCheck, RequisitionSlip
from valvealias.requisition_audit.slip_ledger import (
    vlv_atomic_write_json,
    vlv_build_receipt_id,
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

    def issue_vlv_receipt(
        self,
        vlv_parsed: GasketParsedQuery,
        vlv_vis: GasketVisibilitySnapshot,
        vlv_plan: GasketRankingPlan,
        vlv_cat_gen: int,
        vlv_tel_gen: int,
        vlv_at: str,
        vlv_export: Optional[Path] = None,
    ) -> RequisitionSlip:
        vlv_editions = GasketEditionVector(
            vlv_lex_g=vlv_parsed.vlv_lex_gen,
            vlv_cat_g=vlv_cat_gen,
            vlv_res_g=vlv_vis.vlv_rest_gen,
            vlv_tel_g=vlv_tel_gen,
        )
        vlv_iids = tuple(e.gasket_id for e in vlv_plan.vlv_entries)
        vlv_dig = vlv_compute_edition_digest(vlv_editions, vlv_iids, vlv_plan.vlv_outcome_code)
        vlv_rid = vlv_build_receipt_id(vlv_at, vlv_parsed.gasket_query, vlv_dig)
        with self._vlv_conn:
            self._vlv_conn.execute(
                "INSERT OR REPLACE INTO vlv_issued_receipts "
                "(vlv_receipt_id, vlv_issued_at, vlv_query_text, vlv_outcome_code, vlv_editions_json, vlv_edition_digest, vlv_result_ids_json, vlv_feedback_cnt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT vlv_feedback_cnt FROM vlv_issued_receipts WHERE vlv_receipt_id = ?), 0))",
                (
                    vlv_rid,
                    vlv_at,
                    vlv_parsed.gasket_query,
                    vlv_plan.vlv_outcome_code,
                    json.dumps(vlv_editions.serialize_vlv_editions(), sort_keys=True),
                    vlv_dig,
                    json.dumps(list(vlv_iids), ensure_ascii=False),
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
        )
        if vlv_export is not None:
            vlv_atomic_write_json(vlv_export, vlv_slip.serialize_vlv_receipt())
        return vlv_slip

    def load_vlv_receipt(self, vlv_receipt_id: str) -> Optional[RequisitionSlip]:
        vlv_row = self._vlv_conn.execute(
            "SELECT vlv_receipt_id, vlv_issued_at, vlv_query_text, vlv_outcome_code, vlv_editions_json, vlv_edition_digest, vlv_result_ids_json, vlv_feedback_cnt "
            "FROM vlv_issued_receipts WHERE vlv_receipt_id = ?",
            (vlv_receipt_id,),
        ).fetchone()
        if vlv_row is None:
            return None
        vlv_ed = json.loads(vlv_row[4])
        return RequisitionSlip(
            vlv_receipt_id=vlv_row[0],
            vlv_issued_at=vlv_row[1],
            vlv_query_text=vlv_row[2],
            vlv_outcome_code=vlv_row[3],
            vlv_editions=GasketEditionVector(
                vlv_lex_g=int(vlv_ed["lexicon"]),
                vlv_cat_g=int(vlv_ed["catalog"]),
                vlv_res_g=int(vlv_ed["restriction"]),
                vlv_tel_g=int(vlv_ed["telemetry"]),
            ),
            vlv_edition_digest=vlv_row[5],
            vlv_item_ids=tuple(json.loads(vlv_row[6])),
            vlv_feedback_cnt=int(vlv_row[7]),
        )

    def verify_vlv_receipt(self, vlv_receipt_id: str) -> GasketReceiptCheck:
        vlv_slip = self.load_vlv_receipt(vlv_receipt_id)
        if vlv_slip is None:
            return GasketReceiptCheck(vlv_receipt_id=vlv_receipt_id, vlv_valid=False, vlv_block_reason="VLV_RECEIPT_NOT_FOUND")
        vlv_live = self.read_vlv_editions()
        return vlv_compare_editions(vlv_receipt_id, vlv_slip.vlv_editions, vlv_live)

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
