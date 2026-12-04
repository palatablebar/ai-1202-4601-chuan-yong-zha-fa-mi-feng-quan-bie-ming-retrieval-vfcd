from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class GasketRankedEntry:
    gasket_id: str
    gasket_title: str
    hull_system: str
    vlv_score: float
    vlv_prob: float
    vlv_sig_val: float
    vlv_sig_src: str
    vlv_fb_reason: str
    vlv_dec_reason: str
    vlv_ood: bool = False
    vlv_exp_arm: str = ""
    vlv_quote: str = ""
    vlv_qstart: int = -1
    vlv_qend: int = -1
    vlv_members: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_vlv_entry(self) -> Dict[str, Any]:
        vlv_out: Dict[str, Any] = {
            "gasket_id": self.gasket_id,
            "title": self.gasket_title,
            "hull_system": self.hull_system,
            "final_score": round(self.vlv_score, 6),
            "calibrated_prob": round(self.vlv_prob, 6),
            "signal": {
                "value": round(self.vlv_sig_val, 6),
                "unit": "bar",
                "source": self.vlv_sig_src,
                "fallback_reason": self.vlv_fb_reason,
            },
            "decision_reason": self.vlv_dec_reason,
            "ood_rejected": self.vlv_ood,
        }
        if self.vlv_exp_arm:
            vlv_out["assigned_arm"] = self.vlv_exp_arm
        if self.vlv_quote:
            vlv_out["citation"] = {
                "quote": self.vlv_quote,
                "start": self.vlv_qstart,
                "end": self.vlv_qend,
            }
        if self.vlv_members:
            vlv_out["cluster_members"] = list(self.vlv_members)
        return vlv_out


@dataclass(frozen=True)
class GasketRankingPlan:
    vlv_outcome_code: str
    vlv_entries: Tuple[GasketRankedEntry, ...] = field(default_factory=tuple)
    vlv_quotas: Dict[str, int] = field(default_factory=dict)
    vlv_exp_arm: str = ""
    vlv_tripped: bool = False
    vlv_trip_msg: str = ""
    vlv_answer: str = ""

    def serialize_vlv_plan(self) -> Dict[str, Any]:
        return {
            "outcome_code": self.vlv_outcome_code,
            "gasket_matches": [e.serialize_vlv_entry() for e in self.vlv_entries],
            "quota_allocation": dict(self.vlv_quotas),
            "experiment_arm": self.vlv_exp_arm,
            "breaker_tripped": self.vlv_tripped,
            "breaker_reason": self.vlv_trip_msg,
            "grounded_answer": self.vlv_answer,
        }
