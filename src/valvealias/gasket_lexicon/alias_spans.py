import re
import unicodedata
from typing import Dict, List, Sequence, Tuple

from valvealias.gasket_lexicon.contracts import (
    GasketOverlapWarning,
    GasketTermRule,
    GasketTokenSpan,
)

_VLV_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff][0-9a-zA-Z\u4e00-\u9fff._/-]*")


def vlv_project_nfkc_offsets(gasket_query: str) -> Tuple[List[Tuple[int, int]], str, List[str]]:
    vlv_spans: List[Tuple[int, int]] = []
    vlv_chars: List[str] = []
    vlv_pos = 0
    vlv_len = len(gasket_query)
    while vlv_pos < vlv_len:
        vlv_end = vlv_pos + 1
        while vlv_end < vlv_len and unicodedata.combining(gasket_query[vlv_end]):
            vlv_end += 1
        vlv_cluster = gasket_query[vlv_pos:vlv_end]
        vlv_nfkc = unicodedata.normalize("NFKC", vlv_cluster)
        vlv_bare = "".join(ch for ch in vlv_nfkc if not unicodedata.combining(ch))
        vlv_low = vlv_bare.lower()
        for vlv_ch in vlv_low:
            vlv_chars.append(vlv_ch)
            vlv_spans.append((vlv_pos, vlv_end))
        vlv_pos = vlv_end
    return vlv_spans, "".join(vlv_chars), vlv_chars


def vlv_detect_rule_overlaps(vlv_rules: Sequence[GasketTermRule]) -> List[GasketOverlapWarning]:
    vlv_grouped: Dict[str, List[GasketTermRule]] = {}
    for vlv_rule in vlv_rules:
        _, vlv_k, _ = vlv_project_nfkc_offsets(vlv_rule.vlv_alias_src)
        vlv_grouped.setdefault(vlv_k.strip(), []).append(vlv_rule)
    vlv_warns: List[GasketOverlapWarning] = []
    for vlv_src in sorted(vlv_grouped):
        vlv_ord = sorted(vlv_grouped[vlv_src], key=lambda r: (r.vlv_eff_start, r.vlv_eff_end, r.vlv_rule_id))
        for vlv_i in range(len(vlv_ord)):
            vlv_l = vlv_ord[vlv_i]
            for vlv_j in range(vlv_i + 1, len(vlv_ord)):
                vlv_r = vlv_ord[vlv_j]
                if vlv_r.vlv_eff_start < vlv_l.vlv_eff_end and vlv_l.vlv_eff_start < vlv_r.vlv_eff_end:
                    if vlv_l.vlv_canon_dst != vlv_r.vlv_canon_dst:
                        vlv_warns.append(
                            GasketOverlapWarning(
                                vlv_alias_src=vlv_src,
                                vlv_first_rule=vlv_l.vlv_rule_id,
                                vlv_second_rule=vlv_r.vlv_rule_id,
                                vlv_ov_start=max(vlv_l.vlv_eff_start, vlv_r.vlv_eff_start),
                                vlv_ov_end=min(vlv_l.vlv_eff_end, vlv_r.vlv_eff_end),
                            )
                        )
    return vlv_warns


def vlv_build_equivalence_classes(vlv_rules: Sequence[GasketTermRule]) -> Dict[str, Tuple[str, ...]]:
    vlv_parent: Dict[str, str] = {}

    def vlv_find(vlv_node: str) -> str:
        while vlv_parent[vlv_node] != vlv_node:
            vlv_parent[vlv_node] = vlv_parent[vlv_parent[vlv_node]]
            vlv_node = vlv_parent[vlv_node]
        return vlv_node

    def vlv_unite(vlv_a: str, vlv_b: str) -> None:
        vlv_parent.setdefault(vlv_a, vlv_a)
        vlv_parent.setdefault(vlv_b, vlv_b)
        vlv_ra, vlv_rb = vlv_find(vlv_a), vlv_find(vlv_b)
        if vlv_ra != vlv_rb:
            if vlv_ra < vlv_rb:
                vlv_parent[vlv_rb] = vlv_ra
            else:
                vlv_parent[vlv_ra] = vlv_rb

    for vlv_rule in sorted(vlv_rules, key=lambda r: r.vlv_rule_id):
        _, vlv_sn, _ = vlv_project_nfkc_offsets(vlv_rule.vlv_alias_src)
        _, vlv_cn, _ = vlv_project_nfkc_offsets(vlv_rule.vlv_canon_dst)
        vlv_sc, vlv_cc = vlv_sn.strip(), vlv_cn.strip()
        if vlv_sc and vlv_cc:
            vlv_unite(vlv_sc, vlv_cc)
            if vlv_rule.vlv_equiv_grp:
                vlv_unite(vlv_rule.vlv_equiv_grp.lower(), vlv_cc)

    vlv_buckets: Dict[str, List[str]] = {}
    for vlv_node in sorted(vlv_parent):
        vlv_buckets.setdefault(vlv_find(vlv_node), []).append(vlv_node)
    vlv_classes: Dict[str, Tuple[str, ...]] = {}
    for vlv_members in vlv_buckets.values():
        vlv_sorted_m = tuple(sorted(set(vlv_members)))
        vlv_classes[vlv_sorted_m[0]] = vlv_sorted_m
    return vlv_classes


def vlv_select_best_rules(vlv_rules: Sequence[GasketTermRule], vlv_at: str) -> Dict[str, GasketTermRule]:
    vlv_active: Dict[str, List[GasketTermRule]] = {}
    for vlv_rule in vlv_rules:
        if vlv_rule.vlv_eff_start <= vlv_at < vlv_rule.vlv_eff_end:
            _, vlv_ns, _ = vlv_project_nfkc_offsets(vlv_rule.vlv_alias_src)
            vlv_key = vlv_ns.strip()
            if vlv_key:
                vlv_active.setdefault(vlv_key, []).append(vlv_rule)
    vlv_chosen: Dict[str, GasketTermRule] = {}
    for vlv_key, vlv_cands in vlv_active.items():
        vlv_ranked = sorted(vlv_cands, key=lambda r: (-r.vlv_rule_prio, r.vlv_rule_id))
        vlv_chosen[vlv_key] = vlv_ranked[0]
    return vlv_chosen


def vlv_rewrite_with_spans(
    gasket_query: str,
    vlv_active_map: Dict[str, GasketTermRule],
) -> Tuple[str, str, List[GasketTokenSpan], List[str]]:
    vlv_cspans, vlv_norm_txt, _ = vlv_project_nfkc_offsets(gasket_query)
    vlv_tok_spans: List[GasketTokenSpan] = []
    vlv_parts: List[str] = []
    vlv_exp: List[str] = []
    vlv_seen = set()

    for vlv_m in _VLV_TOKEN_RE.finditer(vlv_norm_txt):
        vlv_ns, vlv_ne = vlv_m.start(), vlv_m.end()
        if vlv_ns >= len(vlv_cspans) or vlv_ne - 1 >= len(vlv_cspans):
            continue
        vlv_os = vlv_cspans[vlv_ns][0]
        vlv_oe = vlv_cspans[vlv_ne - 1][1]
        vlv_surf = gasket_query[vlv_os:vlv_oe]
        vlv_tn = vlv_m.group(0)
        vlv_hit_rule = vlv_active_map.get(vlv_tn)
        if vlv_hit_rule is None:
            for vlv_sk in sorted(vlv_active_map, key=lambda k: (-len(k), k)):
                if vlv_sk in vlv_tn:
                    vlv_hit_rule = vlv_active_map[vlv_sk]
                    break
        if vlv_hit_rule is not None:
            _, vlv_cn, _ = vlv_project_nfkc_offsets(vlv_hit_rule.vlv_canon_dst)
            vlv_rw = vlv_cn.strip()
            vlv_rid = vlv_hit_rule.vlv_rule_id
        else:
            vlv_rw = vlv_tn
            vlv_rid = ""
        vlv_tok_spans.append(
            GasketTokenSpan(
                vlv_surface=vlv_surf,
                vlv_normalized=vlv_tn,
                vlv_orig_start=vlv_os,
                vlv_orig_end=vlv_oe,
                vlv_rewritten=vlv_rw,
                vlv_rule_id=vlv_rid,
            )
        )
        vlv_parts.append(vlv_rw)
        for vlv_w in vlv_rw.split():
            if vlv_w and vlv_w not in vlv_seen:
                vlv_seen.add(vlv_w)
                vlv_exp.append(vlv_w)
        if vlv_tn and vlv_tn not in vlv_seen:
            vlv_seen.add(vlv_tn)
            vlv_exp.append(vlv_tn)

    return vlv_norm_txt, " ".join(vlv_parts), vlv_tok_spans, vlv_exp


def vlv_merge_dialog_context(vlv_cur_terms: List[str], vlv_history: List[str]) -> Tuple[str, ...]:
    vlv_extra: List[str] = []
    for vlv_hint in vlv_history[:2]:
        vlv_clean = vlv_hint.strip()
        if vlv_clean and vlv_clean not in vlv_cur_terms:
            vlv_extra.append(vlv_clean)
    return tuple(vlv_extra)

