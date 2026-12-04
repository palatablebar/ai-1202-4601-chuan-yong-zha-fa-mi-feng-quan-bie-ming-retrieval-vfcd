import math
import re
from typing import Dict, List, Sequence, Tuple

from valvealias.seal_catalog.contracts import GasketCatalogItem
from valvealias.spare_matcher.contracts import GasketRecallHit, GasketRecallResult

_VLV_DOC_TOK_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff]+")


def vlv_doc_tokens(gasket_item: GasketCatalogItem) -> List[str]:
    vlv_pass = str(gasket_item.vlv_meta.get("passage", ""))
    vlv_comb = f"{gasket_item.gasket_title} {gasket_item.gasket_code} {' '.join(gasket_item.vlv_tags)} {vlv_pass}".lower()
    vlv_base = _VLV_DOC_TOK_RE.findall(vlv_comb)
    vlv_pcs = list(vlv_base)
    for vlv_tk in vlv_base:
        if any("\u4e00" <= ch <= "\u9fff" for ch in vlv_tk) and len(vlv_tk) >= 2:
            for vlv_bi in range(len(vlv_tk) - 1):
                vlv_pcs.append(vlv_tk[vlv_bi:vlv_bi + 2])
    return vlv_pcs


def vlv_query_subterms(vlv_terms: Sequence[str]) -> List[str]:
    vlv_out: List[str] = []
    vlv_seen = set()
    for vlv_tm in vlv_terms:
        vlv_cl = vlv_tm.lower().strip()
        if vlv_cl and vlv_cl not in vlv_seen:
            vlv_seen.add(vlv_cl)
            vlv_out.append(vlv_cl)
        if any("\u4e00" <= ch <= "\u9fff" for ch in vlv_cl) and len(vlv_cl) >= 2:
            for vlv_bi in range(len(vlv_cl) - 1):
                vlv_bg = vlv_cl[vlv_bi:vlv_bi + 2]
                if vlv_bg not in vlv_seen:
                    vlv_seen.add(vlv_bg)
                    vlv_out.append(vlv_bg)
    return vlv_out


def vlv_bm25_scores(
    gasket_items: Sequence[GasketCatalogItem],
    vlv_qterms: Sequence[str],
    vlv_bscale: float = 1.0,
) -> Tuple[Dict[str, float], Dict[str, Tuple[str, ...]]]:
    vlv_ndocs = len(gasket_items)
    if vlv_ndocs == 0:
        return {}, {}
    vlv_exp_q = vlv_query_subterms(vlv_qterms)
    vlv_tok_map = {it.gasket_id: vlv_doc_tokens(it) for it in gasket_items}
    vlv_avg = sum(len(t) for t in vlv_tok_map.values()) / float(vlv_ndocs)
    if vlv_avg <= 0.0:
        return {}, {}
    vlv_df: Dict[str, int] = {}
    for vlv_tlist in vlv_tok_map.values():
        for vlv_ut in set(vlv_tlist):
            vlv_df[vlv_ut] = vlv_df.get(vlv_ut, 0) + 1

    vlv_scores: Dict[str, float] = {}
    vlv_m_map: Dict[str, Tuple[str, ...]] = {}
    for gasket_item in gasket_items:
        vlv_dtoks = vlv_tok_map[gasket_item.gasket_id]
        vlv_dlen = len(vlv_dtoks)
        vlv_tf: Dict[str, int] = {}
        for vlv_t in vlv_dtoks:
            vlv_tf[vlv_t] = vlv_tf.get(vlv_t, 0) + 1
        vlv_tot = 0.0
        vlv_matched: List[str] = []
        vlv_blob = f"{gasket_item.gasket_title} {gasket_item.gasket_code} {' '.join(gasket_item.vlv_tags)} {gasket_item.vlv_meta.get('passage', '')}".lower()
        for vlv_qt in vlv_exp_q:
            vlv_fr = vlv_tf.get(vlv_qt, 0)
            if vlv_fr == 0 and vlv_qt in vlv_blob:
                vlv_fr = 1
            if vlv_fr > 0:
                vlv_matched.append(vlv_qt)
                vlv_dfv = vlv_df.get(vlv_qt, 1)
                vlv_idf = math.log(1.0 + (vlv_ndocs - vlv_dfv + 0.5) / (vlv_dfv + 0.5))
                vlv_den = vlv_fr + 1.5 * (0.25 + 0.75 * (vlv_dlen / vlv_avg))
                vlv_tot += vlv_idf * (vlv_fr * 2.5) / vlv_den
        if vlv_tot > 0.0:
            vlv_scores[gasket_item.gasket_id] = vlv_tot * vlv_bscale
            vlv_m_map[gasket_item.gasket_id] = tuple(sorted(set(vlv_matched)))
    return vlv_scores, vlv_m_map


def vlv_secondary_channel_score(
    gasket_item: GasketCatalogItem,
    vlv_qterms: Sequence[str],
    vlv_tzone: str,
    vlv_sscale: float = 1.0,
) -> Tuple[float, str]:
    vlv_cl = gasket_item.gasket_code.lower()
    vlv_tt = " ".join(gasket_item.vlv_tags).lower()
    vlv_ph = 0.50 if any(t and (t in vlv_cl or vlv_cl.startswith(t)) for t in vlv_qterms) else 0.0
    vlv_th = sum(1 for t in vlv_qterms if t and t in vlv_tt)
    vlv_co = vlv_th / float(max(1, len(vlv_qterms)))
    vlv_zb = 0.35 if (vlv_tzone and gasket_item.hull_system == vlv_tzone) else 0.0
    return (vlv_ph + 0.5 * vlv_co + vlv_zb) * vlv_sscale, "vlv_lexicon_channel"


def vlv_ips_weight(vlv_exp_pos: int) -> float:
    vlv_p = max(1, int(vlv_exp_pos))
    vlv_prop = 1.0 / math.log2(vlv_p + 1.0)
    return min(2.0, 1.0 / vlv_prop)


def _vlv_dual_pass(
    vlv_vis_items: Sequence[GasketCatalogItem],
    vlv_qterms: Sequence[str],
    vlv_tzone: str,
    vlv_bscale: float,
    vlv_sscale: float,
    vlv_tier: int,
) -> List[GasketRecallHit]:
    vlv_pool = [it for it in vlv_vis_items if not vlv_tzone or it.hull_system == vlv_tzone]
    if not vlv_pool:
        return []
    vlv_bmap, vlv_mmap = vlv_bm25_scores(vlv_pool, vlv_qterms, vlv_bscale=vlv_bscale)
    if not vlv_bmap:
        return []
    vlv_smap: Dict[str, float] = {}
    vlv_nmap: Dict[str, str] = {}
    for gasket_item in vlv_pool:
        if gasket_item.gasket_id in vlv_bmap:
            vlv_sv, vlv_nt = vlv_secondary_channel_score(gasket_item, vlv_qterms, vlv_tzone, vlv_sscale=vlv_sscale)
            vlv_smap[gasket_item.gasket_id] = vlv_sv
            vlv_nmap[gasket_item.gasket_id] = vlv_nt

    vlv_bord = sorted(vlv_bmap, key=lambda iid: (-vlv_bmap[iid], iid))
    vlv_sord = sorted(vlv_smap, key=lambda iid: (-vlv_smap[iid], iid))
    vlv_brk = {iid: idx + 1 for idx, iid in enumerate(vlv_bord)}
    vlv_srk = {iid: idx + 1 for idx, iid in enumerate(vlv_sord)}
    vlv_imap = {it.gasket_id: it for it in vlv_pool}

    vlv_out: List[GasketRecallHit] = []
    for vlv_iid in vlv_bord:
        vlv_ra = vlv_brk[vlv_iid]
        vlv_rb = vlv_srk.get(vlv_iid, len(vlv_sord) + 1)
        vlv_rrf = (1.0 / (60.0 + vlv_ra)) + (1.0 / (60.0 + vlv_rb))
        vlv_iw = vlv_ips_weight(vlv_imap[vlv_iid].gasket_exp_pos)
        vlv_out.append(
            GasketRecallHit(
                gasket_id=vlv_iid,
                vlv_bm25=vlv_bmap[vlv_iid],
                vlv_sec_raw=vlv_smap.get(vlv_iid, 0.0),
                vlv_rrf=vlv_rrf * (0.85 + 0.15 * vlv_iw),
                vlv_ips=vlv_iw,
                vlv_matched=vlv_mmap.get(vlv_iid, ()),
                vlv_ch_note=vlv_nmap.get(vlv_iid, "vlv_rrf"),
                vlv_tier=vlv_tier,
            )
        )
    vlv_out.sort(key=lambda h: (-h.vlv_rrf, h.gasket_id))
    return vlv_out


def vlv_execute_recall(
    vlv_vis_items: Sequence[GasketCatalogItem],
    vlv_qterms: Sequence[str],
    vlv_tzone: str = "",
    vlv_all_masked: bool = False,
    vlv_mreason: str = "",
    vlv_bscale: float = 1.0,
    vlv_sscale: float = 1.0,
) -> GasketRecallResult:
    if vlv_all_masked:
        return GasketRecallResult(
            vlv_status=vlv_mreason or "VLV_ALL_MASKED",
            vlv_tier_used=0,
            vlv_trace=("vlv:all_candidates_masked",),
            vlv_hits=(),
        )
    if not vlv_vis_items:
        return GasketRecallResult(
            vlv_status="VLV_CORPUS_EMPTY",
            vlv_tier_used=0,
            vlv_trace=("vlv:visible_corpus_empty",),
            vlv_hits=(),
        )
    vlv_trc: List[str] = ["vlv:tier0_strict_visible_recall"]
    vlv_rhits = _vlv_dual_pass(vlv_vis_items, vlv_qterms, vlv_tzone, vlv_bscale, vlv_sscale, vlv_tier=0)

    if not vlv_rhits and vlv_tzone:
        vlv_rhits = _vlv_dual_pass(vlv_vis_items, vlv_qterms, "", vlv_bscale, vlv_sscale, vlv_tier=0)

    if not vlv_rhits:
        vlv_trc.append("vlv:zero_relevant_hits")
        return GasketRecallResult(
            vlv_status="VLV_ZERO_RELEVANT_HITS",
            vlv_tier_used=0,
            vlv_trace=tuple(vlv_trc),
            vlv_hits=(),
        )
    vlv_tu = vlv_rhits[0].vlv_tier
    vlv_code = "VLV_RELAXED_OK" if vlv_tu > 0 else "VLV_OK"
    return GasketRecallResult(
        vlv_status=vlv_code,
        vlv_tier_used=vlv_tu,
        vlv_trace=tuple(vlv_trc),
        vlv_hits=tuple(vlv_rhits),
    )
