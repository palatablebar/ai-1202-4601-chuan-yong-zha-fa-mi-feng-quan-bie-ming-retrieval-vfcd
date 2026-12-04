import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

from valvealias.requisition_audit.contracts import GasketEditionVector, GasketReceiptCheck


def vlv_compute_edition_digest(
    vlv_editions: GasketEditionVector,
    vlv_iids: Sequence[str],
    vlv_outc: str,
    vlv_zone: str = "",
) -> str:
    vlv_body = json.dumps(
        {
            "editions": vlv_editions.serialize_vlv_editions(),
            "items": list(vlv_iids),
            "outcome": vlv_outc,
            "hull_system": vlv_zone,
            "pkg": "valvealias",
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(vlv_body.encode("utf-8")).hexdigest()[:24]


def vlv_build_receipt_id(vlv_at: str, gasket_query: str, vlv_dig: str, vlv_zone: str = "") -> str:
    # 同一询单在同一时点于不同管系（hull_system）分别签发独立回执，互不覆盖。
    vlv_seed = f"{vlv_at}|{vlv_zone}|{gasket_query}|{vlv_dig}|REQ"
    return "REQ-" + hashlib.sha256(vlv_seed.encode("utf-8")).hexdigest()[:12].upper()


def vlv_compare_bound_fingerprints(
    vlv_receipt_id: str,
    vlv_bound: Mapping[str, Any],
    vlv_live: Mapping[str, Any],
    vlv_bound_ed: Mapping[str, int],
    vlv_live_ed: Mapping[str, int],
) -> GasketReceiptCheck:
    """按回执实际绑定的备件做相关性核验，而非四位世代逐位相等。

    - lexicon：仍严格校验，词典改写变化会改变整张询单的解析口径。
    - catalog：仅在绑定备件本体（存在性/标题/料号/耐压/生效窗）发生变化时失效；
      目录新增与回执无关的备件不失效。
    - restriction：仅在绑定备件按左闭右开窗口被新禁装时失效；无关备件禁装不影响本回执。
    - telemetry：仅在绑定备件的最新试压读数变化时失效；无关备件上报试压不影响本回执。
    """
    vlv_diffs: List[str] = []
    vlv_invalid: List[str] = []

    if vlv_bound_ed.get("lexicon") != vlv_live_ed.get("lexicon"):
        vlv_diffs.append("lexicon")

    for vlv_iid in sorted(vlv_bound):
        vlv_want = vlv_bound[vlv_iid]
        vlv_got = vlv_live.get(vlv_iid)
        if vlv_got is None or not vlv_got.get("present"):
            if "catalog" not in vlv_diffs:
                vlv_diffs.append("catalog")
            vlv_invalid.append(vlv_iid)
            continue

        if vlv_got.get("blocked_reason", "") != vlv_want.get("blocked_reason", ""):
            if "restriction" not in vlv_diffs:
                vlv_diffs.append("restriction")
            vlv_invalid.append(vlv_iid)
            continue

        vlv_cat_keys = ("present", "title", "spec_code", "seal_pressure_bar", "win_start", "win_end")
        if any(vlv_got.get(k) != vlv_want.get(k) for k in vlv_cat_keys):
            if "catalog" not in vlv_diffs:
                vlv_diffs.append("catalog")
            vlv_invalid.append(vlv_iid)
            continue

        if vlv_got.get("telemetry") != vlv_want.get("telemetry"):
            if "telemetry" not in vlv_diffs:
                vlv_diffs.append("telemetry")
            vlv_invalid.append(vlv_iid)

    if vlv_diffs:
        return GasketReceiptCheck(
            vlv_receipt_id=vlv_receipt_id,
            vlv_valid=False,
            vlv_block_reason="VLV_STALE_EDITION_MISMATCH",
            vlv_mismatched=tuple(vlv_diffs),
            vlv_bound_ed=dict(vlv_bound_ed),
            vlv_live_ed=dict(vlv_live_ed),
            vlv_invalid_item_ids=tuple(vlv_invalid),
        )
    return GasketReceiptCheck(
        vlv_receipt_id=vlv_receipt_id,
        vlv_valid=True,
        vlv_block_reason="VLV_RECEIPT_VALID",
        vlv_mismatched=(),
        vlv_bound_ed=dict(vlv_bound_ed),
        vlv_live_ed=dict(vlv_live_ed),
        vlv_invalid_item_ids=(),
    )


def vlv_compare_editions(
    vlv_receipt_id: str,
    vlv_bound: GasketEditionVector,
    vlv_live: GasketEditionVector,
) -> GasketReceiptCheck:
    """旧版回执的严格四维世代比对（无逐件指纹时的安全退化路径）。"""
    vlv_bm = vlv_bound.serialize_vlv_editions()
    vlv_lm = vlv_live.serialize_vlv_editions()
    vlv_diffs: List[str] = [sl for sl in ("lexicon", "catalog", "restriction", "telemetry") if vlv_bm[sl] != vlv_lm[sl]]
    if vlv_diffs:
        return GasketReceiptCheck(
            vlv_receipt_id=vlv_receipt_id,
            vlv_valid=False,
            vlv_block_reason="VLV_STALE_EDITION_MISMATCH",
            vlv_mismatched=tuple(vlv_diffs),
            vlv_bound_ed=vlv_bm,
            vlv_live_ed=vlv_lm,
        )
    return GasketReceiptCheck(
        vlv_receipt_id=vlv_receipt_id,
        vlv_valid=True,
        vlv_block_reason="VLV_RECEIPT_VALID",
        vlv_mismatched=(),
        vlv_bound_ed=vlv_bm,
        vlv_live_ed=vlv_lm,
    )


def vlv_atomic_write_json(vlv_dst: Path, vlv_payload: Dict[str, object]) -> Path:
    vlv_dst.parent.mkdir(parents=True, exist_ok=True)
    vlv_tmp = vlv_dst.with_suffix(vlv_dst.suffix + ".tmp")
    vlv_tmp.write_text(json.dumps(vlv_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(vlv_tmp, vlv_dst)
    return vlv_dst
