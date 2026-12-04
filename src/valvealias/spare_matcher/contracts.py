from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class GasketRecallHit:
    gasket_id: str
    vlv_bm25: float
    vlv_sec_raw: float
    vlv_rrf: float
    vlv_ips: float
    vlv_matched: Tuple[str, ...]
    vlv_ch_note: str
    vlv_tier: int = 0

    def serialize_vlv_hit(self) -> Dict[str, Any]:
        return {
            "gasket_id": self.gasket_id,
            "bm25_raw": round(self.vlv_bm25, 6),
            "secondary_raw": round(self.vlv_sec_raw, 6),
            "rrf_score": round(self.vlv_rrf, 6),
            "ips_weight": round(self.vlv_ips, 6),
            "matched_terms": list(self.vlv_matched),
            "channel_note": self.vlv_ch_note,
            "relaxation_tier": self.vlv_tier,
        }


@dataclass(frozen=True)
class GasketRecallResult:
    vlv_status: str
    vlv_tier_used: int
    vlv_trace: Tuple[str, ...] = field(default_factory=tuple)
    vlv_hits: Tuple[GasketRecallHit, ...] = field(default_factory=tuple)

    def serialize_vlv_recall(self) -> Dict[str, Any]:
        return {
            "status_code": self.vlv_status,
            "relaxation_tier": self.vlv_tier_used,
            "relaxation_trace": list(self.vlv_trace),
            "hits": [h.serialize_vlv_hit() for h in self.vlv_hits],
        }
