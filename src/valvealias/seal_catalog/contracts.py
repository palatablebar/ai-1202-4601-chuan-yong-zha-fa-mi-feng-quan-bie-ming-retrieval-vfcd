from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class GasketCatalogItem:
    gasket_id: str
    gasket_title: str
    hull_system: str
    gasket_code: str
    vlv_tags: Tuple[str, ...]
    seal_pressure_bar: float
    vlv_base_score: float
    gasket_exp_pos: int
    gasket_is_new: bool
    vlv_win_start: str
    vlv_win_end: str
    vlv_meta: Dict[str, Any] = field(default_factory=dict)

    def serialize_vlv_item(self) -> Dict[str, Any]:
        return {
            "gasket_id": self.gasket_id,
            "title": self.gasket_title,
            "hull_system": self.hull_system,
            "spec_code": self.gasket_code,
            "tags": list(self.vlv_tags),
            "seal_pressure_bar": self.seal_pressure_bar,
            "vlv_base_score": self.vlv_base_score,
            "exposure_pos": self.gasket_exp_pos,
            "is_new": self.gasket_is_new,
            "window_start": self.vlv_win_start,
            "window_end": self.vlv_win_end,
            "extra_meta": dict(self.vlv_meta),
        }


@dataclass(frozen=True)
class GasketRejectedRow:
    vlv_row_idx: int
    vlv_cand_id: str
    vlv_block_reason: str
    vlv_detail: str

    def serialize_vlv_rejected(self) -> Dict[str, Any]:
        return {
            "row_index": self.vlv_row_idx,
            "candidate_id": self.vlv_cand_id,
            "reason_code": self.vlv_block_reason,
            "detail": self.vlv_detail,
        }


@dataclass(frozen=True)
class GasketStageSummary:
    vlv_batch_id: str
    vlv_accepted_n: int
    vlv_rejected_rows: Tuple[GasketRejectedRow, ...]

    def serialize_vlv_stage(self) -> Dict[str, Any]:
        return {
            "batch_id": self.vlv_batch_id,
            "accepted_count": self.vlv_accepted_n,
            "rejected": [r.serialize_vlv_rejected() for r in self.vlv_rejected_rows],
        }


@dataclass(frozen=True)
class GasketEditionRecord:
    vlv_generation: int
    vlv_item_n: int
    vlv_source_action: str
    vlv_pub_at: str

    def serialize_vlv_edition(self) -> Dict[str, Any]:
        return {
            "generation": self.vlv_generation,
            "item_count": self.vlv_item_n,
            "source_action": self.vlv_source_action,
            "published_at": self.vlv_pub_at,
        }
