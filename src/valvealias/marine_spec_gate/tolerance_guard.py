from typing import Dict, List, Optional, Sequence, Tuple

from valvealias.seal_catalog.contracts import GasketCatalogItem
from valvealias.marine_spec_gate.contracts import (
    GasketAccessGrant,
    GasketGateDecision,
    GasketRestrictionRule,
)


def vlv_in_half_open(vlv_at: str, vlv_start: str, vlv_end: str) -> bool:
    return vlv_start <= vlv_at < vlv_end


def vlv_verify_user_acl(
    gasket_item: GasketCatalogItem,
    vlv_grant: Optional[GasketAccessGrant],
    vlv_at: str,
) -> Optional[str]:
    if vlv_grant is not None and vlv_grant.vlv_revoked:
        return "VLV_OPERATOR_SUSPENDED"
    return None


def vlv_evaluate_visibility(
    gasket_items: Sequence[GasketCatalogItem],
    vlv_rules: Sequence[GasketRestrictionRule],
    vlv_at: str,
    vlv_grant: Optional[GasketAccessGrant] = None,
) -> Tuple[List[str], List[GasketGateDecision], bool, str]:
    vlv_by_id: Dict[str, List[GasketRestrictionRule]] = {}
    for vlv_rule in vlv_rules:
        vlv_by_id.setdefault(vlv_rule.gasket_id, []).append(vlv_rule)

    vlv_vis: List[str] = []
    vlv_blk: List[GasketGateDecision] = []

    for gasket_item in sorted(gasket_items, key=lambda x: x.gasket_id):
        vlv_irules = sorted(vlv_by_id.get(gasket_item.gasket_id, []), key=lambda r: (r.vlv_win_start, r.vlv_block_reason))
        vlv_hit_reason: Optional[str] = None
        for vlv_rule in vlv_irules:
            if vlv_rule.vlv_is_blocked and vlv_in_half_open(vlv_at, vlv_rule.vlv_win_start, vlv_rule.vlv_win_end):
                vlv_hit_reason = vlv_rule.vlv_block_reason
                break
        if vlv_hit_reason is not None:
            vlv_blk.append(GasketGateDecision(gasket_item.gasket_id, False, vlv_hit_reason))
            continue

        if not vlv_in_half_open(vlv_at, gasket_item.vlv_win_start, gasket_item.vlv_win_end):
            vlv_blk.append(GasketGateDecision(gasket_item.gasket_id, False, "VLV_OUTSIDE_EFFECTIVE_WINDOW"))
            continue

        vlv_acl_err = vlv_verify_user_acl(gasket_item, vlv_grant, vlv_at)
        if vlv_acl_err is not None:
            vlv_blk.append(GasketGateDecision(gasket_item.gasket_id, False, vlv_acl_err))
            continue

        vlv_vis.append(gasket_item.gasket_id)

    if not gasket_items:
        return [], vlv_blk, False, "VLV_CORPUS_EMPTY"
    if not vlv_vis:
        vlv_top = vlv_blk[0].vlv_block_reason if vlv_blk else "VLV_ALL_MASKED"
        return [], vlv_blk, True, vlv_top
    return vlv_vis, vlv_blk, False, ""
