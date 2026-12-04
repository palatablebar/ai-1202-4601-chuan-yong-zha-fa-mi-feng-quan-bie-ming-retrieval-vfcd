import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from valvealias.gasket_lexicon.contracts import GasketParsedQuery, GasketTermRule
from valvealias.gasket_lexicon.alias_spans import (
    vlv_build_equivalence_classes,
    vlv_detect_rule_overlaps,
    vlv_merge_dialog_context,
    vlv_rewrite_with_spans,
    vlv_select_best_rules,
)


class GasketLexiconService:
    def __init__(self, vlv_conn: sqlite3.Connection) -> None:
        self._vlv_conn = vlv_conn

    def current_vlv_lex_gen(self) -> int:
        vlv_row = self._vlv_conn.execute(
            "SELECT vlv_generation FROM vlv_edition_ledger WHERE vlv_domain_slot = ?",
            ("lexicon",),
        ).fetchone()
        return int(vlv_row[0]) if vlv_row else 1

    def list_vlv_rules(self) -> List[GasketTermRule]:
        vlv_rows = self._vlv_conn.execute(
            "SELECT vlv_rule_id, vlv_alias_src, vlv_canon_dst, vlv_rule_prio, vlv_equiv_grp, vlv_eff_start, vlv_eff_end "
            "FROM vlv_lexicon_rules ORDER BY vlv_rule_prio DESC, vlv_rule_id ASC"
        ).fetchall()
        return [
            GasketTermRule(
                vlv_rule_id=r[0],
                vlv_alias_src=r[1],
                vlv_canon_dst=r[2],
                vlv_rule_prio=int(r[3]),
                vlv_equiv_grp=r[4],
                vlv_eff_start=r[5],
                vlv_eff_end=r[6],
            )
            for r in vlv_rows
        ]

    def upsert_vlv_rule(self, vlv_payload: Dict[str, Any], vlv_at: str) -> Dict[str, Any]:
        vlv_rid = str(vlv_payload.get("rule_id", "")).strip()
        vlv_src = str(vlv_payload.get("source", vlv_payload.get("source_phrase", ""))).strip()
        vlv_dst = str(vlv_payload.get("canonical", vlv_payload.get("canonical_phrase", ""))).strip()
        if not vlv_rid or not vlv_src or not vlv_dst:
            raise ValueError("VLV_INVALID_LEXICON_RULE")
        vlv_prio = int(vlv_payload.get("priority", 10))
        vlv_grp = str(vlv_payload.get("equiv_group", "")).strip()
        vlv_es = str(vlv_payload.get("eff_start", "2026-01-01T00:00:00Z")).strip()
        vlv_ee = str(vlv_payload.get("eff_end", "2027-01-01T00:00:00Z")).strip()
        if vlv_ee <= vlv_es:
            raise ValueError("VLV_INVALID_EFFECTIVE_WINDOW")
        with self._vlv_conn:
            self._vlv_conn.execute(
                "INSERT INTO vlv_lexicon_rules "
                "(vlv_rule_id, vlv_alias_src, vlv_canon_dst, vlv_rule_prio, vlv_equiv_grp, vlv_eff_start, vlv_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(vlv_rule_id) DO UPDATE SET "
                "vlv_alias_src=excluded.vlv_alias_src, vlv_canon_dst=excluded.vlv_canon_dst, "
                "vlv_rule_prio=excluded.vlv_rule_prio, vlv_equiv_grp=excluded.vlv_equiv_grp, "
                "vlv_eff_start=excluded.vlv_eff_start, vlv_eff_end=excluded.vlv_eff_end",
                (vlv_rid, vlv_src, vlv_dst, vlv_prio, vlv_grp, vlv_es, vlv_ee),
            )
            self._vlv_conn.execute(
                "UPDATE vlv_edition_ledger SET vlv_generation = vlv_generation + 1, vlv_updated_at = ? WHERE vlv_domain_slot = ?",
                (vlv_at, "lexicon"),
            )
        vlv_gen = self.current_vlv_lex_gen()
        vlv_ovs = vlv_detect_rule_overlaps(self.list_vlv_rules())
        return {
            "rule_id": vlv_rid,
            "lexicon_generation": vlv_gen,
            "overlap_count": len(vlv_ovs),
            "overlaps": [o.serialize_vlv_overlap() for o in vlv_ovs],
        }

    def parse_vlv_request(
        self,
        gasket_query: str,
        vlv_at: str,
        vlv_history: Optional[Sequence[str]] = None,
    ) -> GasketParsedQuery:
        vlv_rules = self.list_vlv_rules()
        vlv_amap = vlv_select_best_rules(vlv_rules, vlv_at)
        vlv_ntxt, vlv_rtxt, vlv_sp, vlv_exp = vlv_rewrite_with_spans(gasket_query, vlv_amap)
        vlv_carry = vlv_merge_dialog_context(vlv_exp, list(vlv_history or ()))
        for vlv_ct in vlv_carry:
            if vlv_ct not in vlv_exp:
                vlv_exp.append(vlv_ct)
        vlv_eq = vlv_build_equivalence_classes(vlv_rules)
        vlv_ovs = vlv_detect_rule_overlaps(vlv_rules)
        return GasketParsedQuery(
            gasket_query=gasket_query,
            vlv_norm_query=vlv_ntxt,
            vlv_rewritten_query=vlv_rtxt,
            vlv_lex_gen=self.current_vlv_lex_gen(),
            vlv_spans=tuple(vlv_sp),
            vlv_terms=tuple(vlv_exp),
            vlv_equiv_map=vlv_eq,
            vlv_overlaps=tuple(vlv_ovs),
            vlv_carryover=vlv_carry,
        )
