import json
import sqlite3
from typing import Any, Dict, List, Sequence

from valvealias.seal_catalog.contracts import GasketCatalogItem, GasketEditionRecord, GasketStageSummary
from valvealias.seal_catalog.edition_store import (
    vlv_deserialize_catalog,
    vlv_serialize_catalog,
    vlv_validate_stage_rows,
)


class GasketCatalogConflictError(RuntimeError):
    pass


class GasketCatalogService:
    def __init__(self, vlv_conn: sqlite3.Connection) -> None:
        self._vlv_conn = vlv_conn

    def current_vlv_cat_gen(self) -> int:
        vlv_row = self._vlv_conn.execute(
            "SELECT vlv_generation FROM vlv_edition_ledger WHERE vlv_domain_slot = ?",
            ("catalog",),
        ).fetchone()
        return int(vlv_row[0]) if vlv_row else 1

    def list_vlv_items(self) -> List[GasketCatalogItem]:
        vlv_rows = self._vlv_conn.execute(
            "SELECT gasket_id, gasket_title, hull_system, gasket_code, gasket_tags_json, seal_pressure_bar, "
            "vlv_base_score, gasket_exp_pos, gasket_is_new, vlv_win_start, vlv_win_end, gasket_meta_json "
            "FROM vlv_active_gaskets ORDER BY gasket_id ASC"
        ).fetchall()
        return [
            GasketCatalogItem(
                gasket_id=r[0],
                gasket_title=r[1],
                hull_system=r[2],
                gasket_code=r[3],
                vlv_tags=tuple(json.loads(r[4])),
                seal_pressure_bar=float(r[5]),
                vlv_base_score=float(r[6]),
                gasket_exp_pos=int(r[7]),
                gasket_is_new=bool(r[8]),
                vlv_win_start=r[9],
                vlv_win_end=r[10],
                vlv_meta=json.loads(r[11]),
            )
            for r in vlv_rows
        ]

    def stage_vlv_batch(self, vlv_batch_id: str, vlv_rows: Sequence[Dict[str, Any]], vlv_at: str) -> GasketStageSummary:
        vlv_bid = vlv_batch_id.strip()
        if not vlv_bid:
            raise ValueError("VLV_EMPTY_BATCH_ID")
        vlv_ok, vlv_bad = vlv_validate_stage_rows(vlv_rows)
        with self._vlv_conn:
            self._vlv_conn.execute("DELETE FROM vlv_staged_gaskets WHERE vlv_batch_id = ?", (vlv_bid,))
            for gasket_item in vlv_ok:
                self._vlv_conn.execute(
                    "INSERT INTO vlv_staged_gaskets (vlv_batch_id, gasket_id, vlv_snapshot_json, vlv_updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (vlv_bid, gasket_item.gasket_id, json.dumps(gasket_item.serialize_vlv_item(), ensure_ascii=False), vlv_at),
                )
        return GasketStageSummary(vlv_batch_id=vlv_bid, vlv_accepted_n=len(vlv_ok), vlv_rejected_rows=tuple(vlv_bad))

    def _save_vlv_snapshot(self, vlv_gen: int, vlv_act: str, vlv_at: str) -> GasketEditionRecord:
        vlv_cur = self.list_vlv_items()
        vlv_blob = vlv_serialize_catalog(vlv_cur)
        self._vlv_conn.execute(
            "INSERT OR REPLACE INTO vlv_catalog_snapshots (vlv_generation, vlv_source_action, vlv_updated_at, vlv_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (vlv_gen, vlv_act, vlv_at, vlv_blob),
        )
        return GasketEditionRecord(vlv_generation=vlv_gen, vlv_item_n=len(vlv_cur), vlv_source_action=vlv_act, vlv_pub_at=vlv_at)

    def _upsert_vlv_row(self, gasket_item: GasketCatalogItem) -> None:
        self._vlv_conn.execute(
            "INSERT INTO vlv_active_gaskets "
            "(gasket_id, gasket_title, hull_system, gasket_code, gasket_tags_json, seal_pressure_bar, "
            "vlv_base_score, gasket_exp_pos, gasket_is_new, vlv_win_start, vlv_win_end, gasket_meta_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(gasket_id) DO UPDATE SET "
            "gasket_title=excluded.gasket_title, hull_system=excluded.hull_system, gasket_code=excluded.gasket_code, "
            "gasket_tags_json=excluded.gasket_tags_json, seal_pressure_bar=excluded.seal_pressure_bar, "
            "vlv_base_score=excluded.vlv_base_score, gasket_exp_pos=excluded.gasket_exp_pos, "
            "gasket_is_new=excluded.gasket_is_new, vlv_win_start=excluded.vlv_win_start, "
            "vlv_win_end=excluded.vlv_win_end, gasket_meta_json=excluded.gasket_meta_json",
            (
                gasket_item.gasket_id,
                gasket_item.gasket_title,
                gasket_item.hull_system,
                gasket_item.gasket_code,
                json.dumps(list(gasket_item.vlv_tags), ensure_ascii=False),
                gasket_item.seal_pressure_bar,
                gasket_item.vlv_base_score,
                gasket_item.gasket_exp_pos,
                1 if gasket_item.gasket_is_new else 0,
                gasket_item.vlv_win_start,
                gasket_item.vlv_win_end,
                json.dumps(gasket_item.vlv_meta, ensure_ascii=False),
            ),
        )

    def publish_vlv_batch(self, vlv_batch_id: str, vlv_exp_gen: int, vlv_at: str) -> GasketEditionRecord:
        vlv_live = self.current_vlv_cat_gen()
        if int(vlv_exp_gen) != vlv_live:
            raise GasketCatalogConflictError(f"VLV_STALE_GENERATION: expected={vlv_exp_gen} live={vlv_live}")
        vlv_staged = self._vlv_conn.execute(
            "SELECT vlv_snapshot_json FROM vlv_staged_gaskets WHERE vlv_batch_id = ? ORDER BY gasket_id ASC",
            (vlv_batch_id,),
        ).fetchall()
        if not vlv_staged:
            raise ValueError(f"VLV_EMPTY_STAGE_BATCH: {vlv_batch_id}")
        with self._vlv_conn:
            vlv_has = self._vlv_conn.execute("SELECT 1 FROM vlv_catalog_snapshots WHERE vlv_generation = ?", (vlv_live,)).fetchone()
            if vlv_has is None:
                self._save_vlv_snapshot(vlv_live, "baseline", vlv_at)
            for (vlv_pstr,) in vlv_staged:
                gasket_item = vlv_deserialize_catalog("[" + vlv_pstr + "]")[0]
                self._upsert_vlv_row(gasket_item)
            self._vlv_conn.execute("DELETE FROM vlv_staged_gaskets WHERE vlv_batch_id = ?", (vlv_batch_id,))
            vlv_next = vlv_live + 1
            self._vlv_conn.execute(
                "UPDATE vlv_edition_ledger SET vlv_generation = ?, vlv_updated_at = ? WHERE vlv_domain_slot = ?",
                (vlv_next, vlv_at, "catalog"),
            )
            return self._save_vlv_snapshot(vlv_next, f"publish:{vlv_batch_id}", vlv_at)

    def restore_vlv_generation(self, vlv_target_gen: int, vlv_exp_gen: int, vlv_at: str) -> GasketEditionRecord:
        vlv_live = self.current_vlv_cat_gen()
        if int(vlv_exp_gen) != vlv_live:
            raise GasketCatalogConflictError(f"VLV_STALE_GENERATION: expected={vlv_exp_gen} live={vlv_live}")
        vlv_snap = self._vlv_conn.execute(
            "SELECT vlv_snapshot_json FROM vlv_catalog_snapshots WHERE vlv_generation = ?",
            (int(vlv_target_gen),),
        ).fetchone()
        if vlv_snap is None:
            raise ValueError(f"VLV_UNKNOWN_SNAPSHOT: {vlv_target_gen}")
        gasket_items = vlv_deserialize_catalog(vlv_snap[0])
        with self._vlv_conn:
            self._vlv_conn.execute("DELETE FROM vlv_active_gaskets")
            for gasket_item in gasket_items:
                self._upsert_vlv_row(gasket_item)
            vlv_next = vlv_live + 1
            self._vlv_conn.execute(
                "UPDATE vlv_edition_ledger SET vlv_generation = ?, vlv_updated_at = ? WHERE vlv_domain_slot = ?",
                (vlv_next, vlv_at, "catalog"),
            )
            return self._save_vlv_snapshot(vlv_next, f"restore:{vlv_target_gen}", vlv_at)
