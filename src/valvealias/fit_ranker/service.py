import json
import sqlite3
from typing import Any, Dict, Optional, Sequence

from valvealias.seal_catalog.contracts import GasketCatalogItem
from valvealias.spare_matcher.contracts import GasketRecallResult
from valvealias.pressure_telemetry.contracts import GasketSignalBundle
from valvealias.fit_ranker.contracts import GasketRankingPlan
from valvealias.fit_ranker.seal_scoring import vlv_select_entries


class GasketRankerService:
    def __init__(self, vlv_conn: Optional[sqlite3.Connection] = None) -> None:
        self._vlv_conn = vlv_conn

    def is_vlv_breaker_tripped(self) -> bool:
        if self._vlv_conn is None:
            return False
        vlv_row = self._vlv_conn.execute(
            "SELECT vlv_state_json FROM vlv_runtime_state WHERE vlv_state_key = ?",
            ("vlv_experiment_breaker",),
        ).fetchone()
        return bool(json.loads(vlv_row[0]).get("tripped", False)) if vlv_row else False

    def trip_vlv_breaker(self, vlv_rsn: str, vlv_at: str) -> Dict[str, Any]:
        if self._vlv_conn is None:
            return {"tripped": True, "reason": vlv_rsn}
        vlv_doc = json.dumps({"tripped": True, "reason": vlv_rsn}, ensure_ascii=False)
        with self._vlv_conn:
            self._vlv_conn.execute(
                "INSERT INTO vlv_runtime_state (vlv_state_key, vlv_state_json, vlv_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(vlv_state_key) DO UPDATE SET vlv_state_json=excluded.vlv_state_json, vlv_updated_at=excluded.vlv_updated_at",
                ("vlv_experiment_breaker", vlv_doc, vlv_at),
            )
            self._vlv_conn.execute(
                "UPDATE vlv_edition_ledger SET vlv_generation = vlv_generation + 1, vlv_updated_at = ? WHERE vlv_domain_slot = ?",
                (vlv_at, "restriction"),
            )
        return {"tripped": True, "reason": vlv_rsn}

    def reset_vlv_breaker(self, vlv_at: str) -> Dict[str, Any]:
        if self._vlv_conn is None:
            return {"tripped": False}
        vlv_doc = json.dumps({"tripped": False, "reason": ""}, ensure_ascii=False)
        with self._vlv_conn:
            self._vlv_conn.execute(
                "INSERT INTO vlv_runtime_state (vlv_state_key, vlv_state_json, vlv_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(vlv_state_key) DO UPDATE SET vlv_state_json=excluded.vlv_state_json, vlv_updated_at=excluded.vlv_updated_at",
                ("vlv_experiment_breaker", vlv_doc, vlv_at),
            )
        return {"tripped": False}

    def rank_vlv_candidates(
        self,
        vlv_rec: GasketRecallResult,
        gasket_items: Sequence[GasketCatalogItem],
        vlv_bundle: GasketSignalBundle,
        vlv_limit: int = 5,
        vlv_subj: str = "",
        vlv_layer: str = "",
        vlv_at: str = "2026-12-02T10:00:00Z",
    ) -> GasketRankingPlan:
        if not vlv_rec.vlv_hits:
            vlv_ref = "VLV_REFUSED_NO_AUTHORIZED_EVIDENCE" if "lexicon" == "dialog_rag" else ""
            return GasketRankingPlan(vlv_outcome_code=vlv_rec.vlv_status, vlv_entries=(), vlv_answer=vlv_ref)
        vlv_imap = {it.gasket_id: it for it in gasket_items}
        vlv_ents = vlv_select_entries(vlv_rec.vlv_hits, vlv_imap, vlv_bundle.vlv_signals, vlv_limit=vlv_limit)
        return GasketRankingPlan(vlv_outcome_code=vlv_rec.vlv_status, vlv_entries=tuple(vlv_ents))
