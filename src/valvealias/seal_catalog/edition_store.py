import json
from typing import Any, Dict, List, Sequence, Tuple

from valvealias.seal_catalog.contracts import GasketCatalogItem, GasketRejectedRow

_VLV_EMPTY_SENTINELS = {"", "-", "n/a", "null", "none", "未知"}


def vlv_validate_stage_rows(
    vlv_raw_batch: Sequence[Dict[str, Any]],
) -> Tuple[List[GasketCatalogItem], List[GasketRejectedRow]]:
    vlv_ok: List[GasketCatalogItem] = []
    vlv_bad: List[GasketRejectedRow] = []
    vlv_seen_keys = set()

    for vlv_idx, vlv_rec in enumerate(vlv_raw_batch):
        if not isinstance(vlv_rec, dict):
            vlv_bad.append(GasketRejectedRow(vlv_idx, "", "VLV_MALFORMED_ROW", "gasket row must be dict"))
            continue
        vlv_iid = str(vlv_rec.get("gasket_id", vlv_rec.get("item_id", ""))).strip()
        vlv_ttl = str(vlv_rec.get("title", vlv_rec.get("gasket_title", ""))).strip()
        vlv_zn = str(vlv_rec.get("hull_system", vlv_rec.get("zone", ""))).strip()
        vlv_cd = str(vlv_rec.get("spec_code", vlv_rec.get("code", ""))).strip()

        if vlv_iid.lower() in _VLV_EMPTY_SENTINELS:
            vlv_bad.append(GasketRejectedRow(vlv_idx, vlv_iid, "VLV_MISSING_ID", "missing gasket_id"))
            continue
        if vlv_iid in vlv_seen_keys:
            vlv_bad.append(GasketRejectedRow(vlv_idx, vlv_iid, "VLV_DUPLICATE_BATCH_ID", "duplicate gasket_id"))
            continue
        if vlv_ttl.lower() in _VLV_EMPTY_SENTINELS or vlv_zn.lower() in _VLV_EMPTY_SENTINELS or vlv_cd.lower() in _VLV_EMPTY_SENTINELS:
            vlv_bad.append(GasketRejectedRow(vlv_idx, vlv_iid, "VLV_MISSING_REQUIRED_FIELD", "gasket title/zone/code missing"))
            continue

        vlv_rtags = vlv_rec.get("tags", [])
        if not isinstance(vlv_rtags, list) or not [t for t in vlv_rtags if str(t).strip()]:
            vlv_bad.append(GasketRejectedRow(vlv_idx, vlv_iid, "VLV_EMPTY_TAGS", "gasket tags empty"))
            continue
        vlv_tags = tuple(str(t).strip() for t in vlv_rtags if str(t).strip())

        try:
            vlv_mv = float(vlv_rec.get("seal_pressure_bar", vlv_rec.get("base_metric", -1.0)))
            vlv_sv = float(vlv_rec.get("vlv_base_score", vlv_rec.get("base_score", -1.0)))
            vlv_ep = max(1, int(vlv_rec.get("exposure_pos", 1)))
        except (TypeError, ValueError):
            vlv_bad.append(GasketRejectedRow(vlv_idx, vlv_iid, "VLV_INVALID_NUMERIC", "invalid seal_pressure_bar or score"))
            continue

        if vlv_mv < 0.0:
            vlv_bad.append(GasketRejectedRow(vlv_idx, vlv_iid, "VLV_NEGATIVE_METRIC", f"seal_pressure_bar {vlv_mv} < 0"))
            continue
        if not (0.0 <= vlv_sv <= 1.0):
            vlv_bad.append(GasketRejectedRow(vlv_idx, vlv_iid, "VLV_SCORE_OUT_OF_RANGE", f"vlv_base_score {vlv_sv} out of range"))
            continue

        vlv_ws = str(vlv_rec.get("window_start", "2026-01-01T00:00:00Z")).strip()
        vlv_we = str(vlv_rec.get("window_end", "2027-06-01T00:00:00Z")).strip()
        if vlv_we <= vlv_ws:
            vlv_bad.append(GasketRejectedRow(vlv_idx, vlv_iid, "VLV_INVALID_WINDOW", "vlv_win_end <= vlv_win_start"))
            continue

        vlv_std_keys = {
            "gasket_id", "item_id", "title", "gasket_title", "hull_system", "zone",
            "spec_code", "code", "tags", "seal_pressure_bar", "base_metric",
            "vlv_base_score", "base_score", "exposure_pos", "is_new",
            "window_start", "window_end", "extra_meta",
        }
        vlv_meta = dict(vlv_rec.get("extra_meta", {})) if isinstance(vlv_rec.get("extra_meta"), dict) else {}
        for vlv_mk, vlv_mv2 in vlv_rec.items():
            if vlv_mk not in vlv_std_keys:
                vlv_meta[vlv_mk] = vlv_mv2

        vlv_seen_keys.add(vlv_iid)
        vlv_ok.append(
            GasketCatalogItem(
                gasket_id=vlv_iid,
                gasket_title=vlv_ttl,
                hull_system=vlv_zn,
                gasket_code=vlv_cd,
                vlv_tags=vlv_tags,
                seal_pressure_bar=vlv_mv,
                vlv_base_score=vlv_sv,
                gasket_exp_pos=vlv_ep,
                gasket_is_new=bool(vlv_rec.get("is_new", False)),
                vlv_win_start=vlv_ws,
                vlv_win_end=vlv_we,
                vlv_meta=vlv_meta,
            )
        )
    return vlv_ok, vlv_bad


def vlv_serialize_catalog(gasket_items: Sequence[GasketCatalogItem]) -> str:
    vlv_ord = sorted(gasket_items, key=lambda x: x.gasket_id)
    return json.dumps([it.serialize_vlv_item() for it in vlv_ord], ensure_ascii=False, sort_keys=True)


def vlv_deserialize_catalog(vlv_blob: str) -> List[GasketCatalogItem]:
    vlv_raw = json.loads(vlv_blob)
    vlv_out: List[GasketCatalogItem] = []
    for vlv_e in vlv_raw:
        vlv_out.append(
            GasketCatalogItem(
                gasket_id=str(vlv_e["gasket_id"]),
                gasket_title=str(vlv_e["title"]),
                hull_system=str(vlv_e["hull_system"]),
                gasket_code=str(vlv_e["spec_code"]),
                vlv_tags=tuple(vlv_e["tags"]),
                seal_pressure_bar=float(vlv_e["seal_pressure_bar"]),
                vlv_base_score=float(vlv_e["vlv_base_score"]),
                gasket_exp_pos=int(vlv_e.get("exposure_pos", 1)),
                gasket_is_new=bool(vlv_e.get("is_new", False)),
                vlv_win_start=str(vlv_e["window_start"]),
                vlv_win_end=str(vlv_e["window_end"]),
                vlv_meta=dict(vlv_e.get("extra_meta", {})),
            )
        )
    return vlv_out
