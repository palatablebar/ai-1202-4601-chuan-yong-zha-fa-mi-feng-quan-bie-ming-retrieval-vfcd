import sqlite3
from typing import Any, Dict, List, Sequence

from valvealias.seal_catalog.contracts import GasketCatalogItem
from valvealias.pressure_telemetry.contracts import GasketSignalBundle, GasketTelemetryPoint
from valvealias.pressure_telemetry.bar_readings import (
    vlv_compute_srm_guardrail,
    vlv_convert_to_canonical_unit,
    vlv_resolve_point_in_time_signals,
)


class GasketTelemetryService:
    def __init__(self, vlv_conn: sqlite3.Connection) -> None:
        self._vlv_conn = vlv_conn

    def current_vlv_tel_gen(self) -> int:
        vlv_row = self._vlv_conn.execute(
            "SELECT vlv_generation FROM vlv_edition_ledger WHERE vlv_domain_slot = ?",
            ("telemetry",),
        ).fetchone()
        return int(vlv_row[0]) if vlv_row else 1

    def active_vlv_schema(self) -> str:
        vlv_row = self._vlv_conn.execute(
            "SELECT vlv_state_json FROM vlv_runtime_state WHERE vlv_state_key = ?",
            ("vlv_telemetry_schema",),
        ).fetchone()
        return str(vlv_row[0]) if vlv_row else "v2"

    def list_vlv_points(self) -> List[GasketTelemetryPoint]:
        vlv_rows = self._vlv_conn.execute(
            "SELECT gasket_id, vlv_obs_val, vlv_obs_unit, vlv_schema_ver, vlv_sampled_at, vlv_arrived_at, vlv_exp_arm, vlv_arm_impr, vlv_arm_fail "
            "FROM vlv_telemetry_feed ORDER BY vlv_sampled_at ASC, vlv_arrived_at ASC"
        ).fetchall()
        return [
            GasketTelemetryPoint(
                gasket_id=r[0],
                vlv_obs_val=float(r[1]),
                vlv_obs_unit=r[2],
                vlv_schema_ver=r[3],
                vlv_sampled_at=r[4],
                vlv_arrived_at=r[5],
                vlv_exp_arm=r[6],
                vlv_arm_impr=int(r[7]),
                vlv_arm_fail=int(r[8]),
            )
            for r in vlv_rows
        ]

    def ingest_vlv_point(self, vlv_payload: Dict[str, Any], vlv_at: str) -> Dict[str, Any]:
        vlv_tid = str(vlv_payload.get("gasket_id", vlv_payload.get("item_id", ""))).strip()
        vlv_u = str(vlv_payload.get("unit", "bar")).strip()
        vlv_sv = str(vlv_payload.get("schema_ver", "v2")).strip()
        vlv_sa = str(vlv_payload.get("sampled_at", vlv_at)).strip()
        vlv_ia = str(vlv_payload.get("ingested_at", vlv_at)).strip()
        vlv_rv = float(vlv_payload.get("value", vlv_payload.get("raw_value", 0.0)))
        vlv_cv, vlv_cu = vlv_convert_to_canonical_unit(vlv_rv, vlv_u)
        vlv_arm = str(vlv_payload.get("arm", "")).strip()
        vlv_exp = int(vlv_payload.get("exposures", 0))
        vlv_fl = int(vlv_payload.get("failures", 0))
        if not vlv_tid:
            raise ValueError("VLV_MISSING_TELEMETRY_ID")
        with self._vlv_conn:
            self._vlv_conn.execute(
                "INSERT INTO vlv_telemetry_feed "
                "(gasket_id, vlv_obs_val, vlv_obs_unit, vlv_schema_ver, vlv_sampled_at, vlv_arrived_at, vlv_exp_arm, vlv_arm_impr, vlv_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (vlv_tid, vlv_rv, vlv_u, vlv_sv, vlv_sa, vlv_ia, vlv_arm, vlv_exp, vlv_fl),
            )
            self._vlv_conn.execute(
                "INSERT INTO vlv_runtime_state (vlv_state_key, vlv_state_json, vlv_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(vlv_state_key) DO UPDATE SET vlv_state_json=excluded.vlv_state_json, vlv_updated_at=excluded.vlv_updated_at",
                ("vlv_telemetry_schema", vlv_sv, vlv_at),
            )
            self._vlv_conn.execute(
                "UPDATE vlv_edition_ledger SET vlv_generation = vlv_generation + 1, vlv_updated_at = ? WHERE vlv_domain_slot = ?",
                (vlv_at, "telemetry"),
            )
        return {
            "gasket_id": vlv_tid,
            "canonical_value": vlv_cv,
            "canonical_unit": vlv_cu,
            "schema_ver": vlv_sv,
            "telemetry_generation": self.current_vlv_tel_gen(),
        }

    def resolve_vlv_bundle(self, gasket_items: Sequence[GasketCatalogItem], vlv_at: str) -> GasketSignalBundle:
        vlv_readings = self.list_vlv_points()
        vlv_res = vlv_resolve_point_in_time_signals(gasket_items, vlv_readings, vlv_at)
        vlv_grd = vlv_compute_srm_guardrail(vlv_readings, vlv_at)
        return GasketSignalBundle(
            vlv_tel_gen=self.current_vlv_tel_gen(),
            vlv_active_schema=self.active_vlv_schema(),
            vlv_signals=vlv_res,
            vlv_guardrail=vlv_grd,
        )
