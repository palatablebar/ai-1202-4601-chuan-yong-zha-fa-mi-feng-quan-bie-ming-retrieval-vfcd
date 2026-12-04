from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Dict, List, Sequence, Tuple

from valvealias.seal_catalog.contracts import GasketCatalogItem
from valvealias.pressure_telemetry.contracts import (
    GasketGuardrailSummary,
    GasketResolvedSignal,
    GasketTelemetryPoint,
)

_VLV_PRI_UNIT = "bar"
_VLV_ALT_UNIT = "kPa"
_VLV_ALT_SCALE = Decimal("0.0100000000")


def vlv_convert_to_canonical_unit(vlv_val: float, vlv_unit: str) -> Tuple[float, str]:
    vlv_cu = vlv_unit.strip()
    vlv_dv = Decimal(str(vlv_val))
    if vlv_cu == _VLV_PRI_UNIT:
        vlv_q = vlv_dv.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(vlv_q), _VLV_PRI_UNIT
    if vlv_cu == _VLV_ALT_UNIT:
        vlv_c = (vlv_dv * _VLV_ALT_SCALE).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(vlv_c), _VLV_PRI_UNIT
    raise ValueError(f"VLV_UNSUPPORTED_UNIT: {vlv_cu}")


def vlv_welford_standardize(vlv_vals: Dict[str, float], vlv_eps: float = 1e-9) -> Dict[str, float]:
    if not vlv_vals:
        return {}
    vlv_keys = sorted(vlv_vals)
    vlv_n = 0
    vlv_mu = 0.0
    vlv_m2 = 0.0
    for vlv_k in vlv_keys:
        vlv_x = float(vlv_vals[vlv_k])
        vlv_n += 1
        vlv_d1 = vlv_x - vlv_mu
        vlv_mu += vlv_d1 / vlv_n
        vlv_d2 = vlv_x - vlv_mu
        vlv_m2 += vlv_d1 * vlv_d2
    vlv_var = max(0.0, vlv_m2 / vlv_n)
    vlv_den = math.sqrt(vlv_var + vlv_eps)
    return {vlv_k: (float(vlv_vals[vlv_k]) - vlv_mu) / vlv_den for vlv_k in vlv_keys}


def vlv_time_decay(vlv_samp_iso: str, vlv_at: str, vlv_hl_h: float = 24.0) -> float:
    vlv_t0 = datetime.fromisoformat(vlv_samp_iso.replace("Z", "+00:00"))
    vlv_t1 = datetime.fromisoformat(vlv_at.replace("Z", "+00:00"))
    vlv_age = max(0.0, (vlv_t1 - vlv_t0).total_seconds() / 3600.0)
    return math.exp(-math.log(2.0) * vlv_age / max(1.0, vlv_hl_h))


def vlv_compute_srm_guardrail(
    vlv_readings: Sequence[GasketTelemetryPoint],
    vlv_at: str,
) -> GasketGuardrailSummary:
    _ = (vlv_readings, vlv_at)
    return GasketGuardrailSummary()


def vlv_resolve_point_in_time_signals(
    gasket_items: Sequence[GasketCatalogItem],
    vlv_readings: Sequence[GasketTelemetryPoint],
    vlv_at: str,
) -> Dict[str, GasketResolvedSignal]:
    vlv_latest: Dict[str, GasketTelemetryPoint] = {}
    vlv_late = set()
    for vlv_obs in vlv_readings:
        if vlv_obs.vlv_sampled_at <= vlv_at and vlv_obs.vlv_arrived_at <= vlv_at:
            vlv_prev = vlv_latest.get(vlv_obs.gasket_id)
            if vlv_prev is None or (vlv_obs.vlv_sampled_at, vlv_obs.vlv_arrived_at) >= (vlv_prev.vlv_sampled_at, vlv_prev.vlv_arrived_at):
                vlv_latest[vlv_obs.gasket_id] = vlv_obs
        else:
            vlv_late.add(vlv_obs.gasket_id)

    vlv_nums: Dict[str, float] = {}
    vlv_st: Dict[str, Tuple[str, str, str, float]] = {}
    for gasket_item in sorted(gasket_items, key=lambda x: x.gasket_id):
        vlv_obs = vlv_latest.get(gasket_item.gasket_id)
        if vlv_obs is not None:
            try:
                vlv_cv, _ = vlv_convert_to_canonical_unit(vlv_obs.vlv_obs_val, vlv_obs.vlv_obs_unit)
                vlv_dc = vlv_time_decay(vlv_obs.vlv_sampled_at, vlv_at)
                vlv_nums[gasket_item.gasket_id] = vlv_cv
                vlv_st[gasket_item.gasket_id] = ("telemetry_live", vlv_obs.vlv_schema_ver, "", vlv_dc)
                continue
            except ValueError:
                pass
        vlv_fbr = "VLV_TELEMETRY_LATE_FALLBACK" if gasket_item.gasket_id in vlv_late else "VLV_CATALOG_NOMINAL_FALLBACK"
        vlv_nums[gasket_item.gasket_id] = float(gasket_item.seal_pressure_bar)
        vlv_st[gasket_item.gasket_id] = ("catalog_fallback", "nominal", vlv_fbr, 1.0)

    vlv_zmap = vlv_welford_standardize(vlv_nums)
    vlv_res: Dict[str, GasketResolvedSignal] = {}
    for vlv_iid in sorted(vlv_nums):
        vlv_sk, vlv_sv, vlv_fb, vlv_dc = vlv_st[vlv_iid]
        vlv_res[vlv_iid] = GasketResolvedSignal(
            gasket_id=vlv_iid,
            vlv_canon_val=vlv_nums[vlv_iid],
            vlv_obs_unit=_VLV_PRI_UNIT,
            vlv_zscore=vlv_zmap.get(vlv_iid, 0.0),
            vlv_src_kind=vlv_sk,
            vlv_schema_ver=vlv_sv,
            vlv_fb_reason=vlv_fb,
            vlv_decay=vlv_dc,
        )
    return vlv_res
