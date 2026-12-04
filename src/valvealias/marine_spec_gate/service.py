import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from valvealias.seal_catalog.contracts import GasketCatalogItem
from valvealias.marine_spec_gate.contracts import (
    GasketAccessGrant,
    GasketRestrictionRule,
    GasketVisibilitySnapshot,
)
from valvealias.marine_spec_gate.tolerance_guard import vlv_evaluate_visibility


class GasketRestrictionService:
    def __init__(self, vlv_conn: sqlite3.Connection) -> None:
        self._vlv_conn = vlv_conn

    def current_vlv_rest_gen(self) -> int:
        vlv_row = self._vlv_conn.execute(
            "SELECT vlv_generation FROM vlv_edition_ledger WHERE vlv_domain_slot = ?",
            ("restriction",),
        ).fetchone()
        return int(vlv_row[0]) if vlv_row else 1

    def list_vlv_restrictions(self) -> List[GasketRestrictionRule]:
        vlv_rows = self._vlv_conn.execute(
            "SELECT gasket_id, vlv_block_reason, vlv_win_start, vlv_win_end, vlv_is_blocked "
            "FROM vlv_restriction_rules ORDER BY gasket_id ASC, vlv_win_start ASC"
        ).fetchall()
        return [
            GasketRestrictionRule(
                gasket_id=r[0],
                vlv_block_reason=r[1],
                vlv_win_start=r[2],
                vlv_win_end=r[3],
                vlv_is_blocked=bool(r[4]),
            )
            for r in vlv_rows
        ]

    def set_vlv_restriction(self, vlv_payload: Dict[str, Any], vlv_at: str) -> Dict[str, Any]:
        vlv_tid = str(vlv_payload.get("gasket_id", vlv_payload.get("item_id", ""))).strip()
        vlv_rc = str(vlv_payload.get("reason", vlv_payload.get("reason_code", "VLV_MANUAL_HOLD"))).strip()
        vlv_ws = str(vlv_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        vlv_we = str(vlv_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        vlv_sp = bool(vlv_payload.get("suspended", True))
        if not vlv_tid or vlv_we <= vlv_ws:
            raise ValueError("VLV_INVALID_RESTRICTION")
        with self._vlv_conn:
            self._vlv_conn.execute(
                "INSERT INTO vlv_restriction_rules (gasket_id, vlv_block_reason, vlv_win_start, vlv_win_end, vlv_is_blocked) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(gasket_id, vlv_win_start) DO UPDATE SET "
                "vlv_block_reason=excluded.vlv_block_reason, vlv_win_end=excluded.vlv_win_end, vlv_is_blocked=excluded.vlv_is_blocked",
                (vlv_tid, vlv_rc, vlv_ws, vlv_we, 1 if vlv_sp else 0),
            )
            self._vlv_conn.execute(
                "UPDATE vlv_edition_ledger SET vlv_generation = vlv_generation + 1, vlv_updated_at = ? WHERE vlv_domain_slot = ?",
                (vlv_at, "restriction"),
            )
        return {"gasket_id": vlv_tid, "suspended": vlv_sp, "restriction_generation": self.current_vlv_rest_gen()}

    def upsert_vlv_grant(self, vlv_payload: Dict[str, Any], vlv_at: str) -> Dict[str, Any]:
        vlv_uid = str(vlv_payload.get("user_id", "")).strip()
        vlv_ten = str(vlv_payload.get("tenant", "")).strip()
        vlv_rol = str(vlv_payload.get("role", "")).strip()
        vlv_ws = str(vlv_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        vlv_we = str(vlv_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        vlv_rev = bool(vlv_payload.get("revoked", False))
        if not vlv_uid or vlv_we <= vlv_ws:
            raise ValueError("VLV_INVALID_GRANT")
        vlv_k = f"vlv_grant:{vlv_uid}"
        vlv_doc = json.dumps(
            {"user_id": vlv_uid, "tenant": vlv_ten, "role": vlv_rol, "win_start": vlv_ws, "win_end": vlv_we, "revoked": vlv_rev},
            ensure_ascii=False,
        )
        with self._vlv_conn:
            self._vlv_conn.execute(
                "INSERT INTO vlv_runtime_state (vlv_state_key, vlv_state_json, vlv_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(vlv_state_key) DO UPDATE SET vlv_state_json=excluded.vlv_state_json, vlv_updated_at=excluded.vlv_updated_at",
                (vlv_k, vlv_doc, vlv_at),
            )
            self._vlv_conn.execute(
                "UPDATE vlv_edition_ledger SET vlv_generation = vlv_generation + 1, vlv_updated_at = ? WHERE vlv_domain_slot = ?",
                (vlv_at, "restriction"),
            )
        return {"user_id": vlv_uid, "revoked": vlv_rev, "restriction_generation": self.current_vlv_rest_gen()}

    def get_vlv_grant(self, vlv_uid: Optional[str]) -> Optional[GasketAccessGrant]:
        if not vlv_uid:
            return None
        vlv_row = self._vlv_conn.execute(
            "SELECT vlv_state_json FROM vlv_runtime_state WHERE vlv_state_key = ?",
            (f"vlv_grant:{vlv_uid}",),
        ).fetchone()
        if vlv_row is None:
            return None
        vlv_d = json.loads(vlv_row[0])
        return GasketAccessGrant(
            vlv_user_id=str(vlv_d["user_id"]),
            vlv_tenant=str(vlv_d["tenant"]),
            vlv_role=str(vlv_d["role"]),
            vlv_win_start=str(vlv_d["win_start"]),
            vlv_win_end=str(vlv_d["win_end"]),
            vlv_revoked=bool(vlv_d["revoked"]),
        )

    def evaluate_vlv_items(
        self,
        gasket_items: Sequence[GasketCatalogItem],
        vlv_at: str,
        vlv_uid: Optional[str] = None,
    ) -> GasketVisibilitySnapshot:
        vlv_gr = self.get_vlv_grant(vlv_uid)
        vlv_vids, vlv_blk, vlv_am, vlv_mr = vlv_evaluate_visibility(
            gasket_items, self.list_vlv_restrictions(), vlv_at, vlv_grant=vlv_gr
        )
        return GasketVisibilitySnapshot(
            vlv_rest_gen=self.current_vlv_rest_gen(),
            vlv_visible_ids=tuple(vlv_vids),
            vlv_blocked=tuple(vlv_blk),
            vlv_all_masked=vlv_am,
            vlv_mask_reason=vlv_mr,
        )
