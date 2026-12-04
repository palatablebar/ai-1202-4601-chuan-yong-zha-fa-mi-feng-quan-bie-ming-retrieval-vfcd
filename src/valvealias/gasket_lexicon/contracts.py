from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class GasketTermRule:
    vlv_rule_id: str
    vlv_alias_src: str
    vlv_canon_dst: str
    vlv_rule_prio: int
    vlv_equiv_grp: str
    vlv_eff_start: str
    vlv_eff_end: str

    def serialize_vlv_rule(self) -> Dict[str, Any]:
        return {
            "rule_id": self.vlv_rule_id,
            "source_phrase": self.vlv_alias_src,
            "canonical_phrase": self.vlv_canon_dst,
            "priority": self.vlv_rule_prio,
            "equiv_group": self.vlv_equiv_grp,
            "eff_start": self.vlv_eff_start,
            "eff_end": self.vlv_eff_end,
        }


@dataclass(frozen=True)
class GasketTokenSpan:
    vlv_surface: str
    vlv_normalized: str
    vlv_orig_start: int
    vlv_orig_end: int
    vlv_rewritten: str
    vlv_rule_id: str = ""

    def serialize_vlv_span(self) -> Dict[str, Any]:
        return {
            "surface": self.vlv_surface,
            "normalized": self.vlv_normalized,
            "orig_start": self.vlv_orig_start,
            "orig_end": self.vlv_orig_end,
            "rewritten": self.vlv_rewritten,
            "rule_id": self.vlv_rule_id,
        }


@dataclass(frozen=True)
class GasketOverlapWarning:
    vlv_alias_src: str
    vlv_first_rule: str
    vlv_second_rule: str
    vlv_ov_start: str
    vlv_ov_end: str

    def serialize_vlv_overlap(self) -> Dict[str, Any]:
        return {
            "source_phrase": self.vlv_alias_src,
            "first_rule_id": self.vlv_first_rule,
            "second_rule_id": self.vlv_second_rule,
            "overlap_start": self.vlv_ov_start,
            "overlap_end": self.vlv_ov_end,
        }


@dataclass(frozen=True)
class GasketParsedQuery:
    gasket_query: str
    vlv_norm_query: str
    vlv_rewritten_query: str
    vlv_lex_gen: int
    vlv_spans: Tuple[GasketTokenSpan, ...] = field(default_factory=tuple)
    vlv_terms: Tuple[str, ...] = field(default_factory=tuple)
    vlv_equiv_map: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    vlv_overlaps: Tuple[GasketOverlapWarning, ...] = field(default_factory=tuple)
    vlv_carryover: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_vlv_query(self) -> Dict[str, Any]:
        return {
            "raw_text": self.gasket_query,
            "normalized_text": self.vlv_norm_query,
            "rewritten_text": self.vlv_rewritten_query,
            "lexicon_generation": self.vlv_lex_gen,
            "spans": [sp.serialize_vlv_span() for sp in self.vlv_spans],
            "expanded_terms": list(self.vlv_terms),
            "equivalence_classes": {k: list(v) for k, v in self.vlv_equiv_map.items()},
            "overlaps": [ow.serialize_vlv_overlap() for ow in self.vlv_overlaps],
            "context_carryover": list(self.vlv_carryover),
        }
