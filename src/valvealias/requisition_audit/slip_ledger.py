import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Sequence

from valvealias.requisition_audit.contracts import GasketEditionVector, GasketReceiptCheck


def vlv_compute_edition_digest(vlv_editions: GasketEditionVector, vlv_iids: Sequence[str], vlv_outc: str) -> str:
    vlv_body = json.dumps(
        {"editions": vlv_editions.serialize_vlv_editions(), "items": list(vlv_iids), "outcome": vlv_outc, "pkg": "valvealias"},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(vlv_body.encode("utf-8")).hexdigest()[:24]


def vlv_build_receipt_id(vlv_at: str, gasket_query: str, vlv_dig: str) -> str:
    vlv_seed = f"{vlv_at}|{gasket_query}|{vlv_dig}|REQ"
    return "REQ-" + hashlib.sha256(vlv_seed.encode("utf-8")).hexdigest()[:12].upper()


def vlv_compare_editions(
    vlv_receipt_id: str,
    vlv_bound: GasketEditionVector,
    vlv_live: GasketEditionVector,
) -> GasketReceiptCheck:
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
