import hashlib
import math
from typing import Dict, List, Sequence, Tuple

from valvealias.seal_catalog.contracts import GasketCatalogItem
from valvealias.spare_matcher.contracts import GasketRecallHit
from valvealias.pressure_telemetry.contracts import GasketResolvedSignal
from valvealias.fit_ranker.contracts import GasketRankedEntry


def vlv_stable_softmax(vlv_logits: Sequence[float], vlv_temp: float = 1.0) -> List[float]:
    if not vlv_logits:
        return []
    vlv_t = max(1e-6, float(vlv_temp))
    vlv_sc = [float(x) / vlv_t for x in vlv_logits]
    vlv_pk = max(vlv_sc)
    vlv_ex = [math.exp(x - vlv_pk) for x in vlv_sc]
    vlv_dn = sum(vlv_ex)
    if vlv_dn <= 0.0:
        return [1.0 / len(vlv_logits) for _ in vlv_logits]
    return [v / vlv_dn for v in vlv_ex]


def vlv_select_entries(
    vlv_hits: Sequence[GasketRecallHit],
    vlv_imap: Dict[str, GasketCatalogItem],
    vlv_smap: Dict[str, GasketResolvedSignal],
    vlv_limit: int,
) -> List[GasketRankedEntry]:
    vlv_sc: List[Tuple[float, GasketCatalogItem, GasketRecallHit, GasketResolvedSignal]] = []
    for vlv_hit in vlv_hits:
        gasket_item = vlv_imap[vlv_hit.gasket_id]
        vlv_sig = vlv_smap[vlv_hit.gasket_id]
        vlv_tp = vlv_hit.vlv_tier * 0.25
        vlv_val = (vlv_hit.vlv_rrf * 32.0) + (gasket_item.vlv_base_score * 1.2) + max(-0.4, min(0.4, vlv_sig.vlv_zscore * 0.15)) - vlv_tp
        vlv_sc.append((vlv_val, gasket_item, vlv_hit, vlv_sig))
    vlv_sc.sort(key=lambda r: (-r[0], r[1].gasket_id))
    vlv_prs = vlv_stable_softmax([r[0] for r in vlv_sc], vlv_temp=1.0)
    vlv_res: List[GasketRankedEntry] = []
    for vlv_idx, (vlv_val, gasket_item, vlv_hit, vlv_sig) in enumerate(vlv_sc[:vlv_limit]):
        vlv_rsn = "VLV_RELAXED_RANKED" if vlv_hit.vlv_tier > 0 else "VLV_DIRECT_RANKED"
        vlv_res.append(
            GasketRankedEntry(
                gasket_id=gasket_item.gasket_id,
                gasket_title=gasket_item.gasket_title,
                hull_system=gasket_item.hull_system,
                vlv_score=vlv_val,
                vlv_prob=vlv_prs[vlv_idx],
                vlv_sig_val=vlv_sig.vlv_canon_val,
                vlv_sig_src=vlv_sig.vlv_src_kind,
                vlv_fb_reason=vlv_sig.vlv_fb_reason,
                vlv_dec_reason=vlv_rsn,
            )
        )
    return vlv_res

