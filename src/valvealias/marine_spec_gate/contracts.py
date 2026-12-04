from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class GasketRestrictionRule:
    gasket_id: str
    vlv_block_reason: str
    vlv_win_start: str
    vlv_win_end: str
    vlv_is_blocked: bool

    def serialize_vlv_restriction(self) -> Dict[str, Any]:
        return {
            "gasket_id": self.gasket_id,
            "reason_code": self.vlv_block_reason,
            "win_start": self.vlv_win_start,
            "win_end": self.vlv_win_end,
            "suspended": self.vlv_is_blocked,
        }


@dataclass(frozen=True)
class GasketAccessGrant:
    vlv_user_id: str
    vlv_tenant: str
    vlv_role: str
    vlv_win_start: str
    vlv_win_end: str
    vlv_revoked: bool

    def serialize_vlv_grant(self) -> Dict[str, Any]:
        return {
            "user_id": self.vlv_user_id,
            "tenant": self.vlv_tenant,
            "role": self.vlv_role,
            "win_start": self.vlv_win_start,
            "win_end": self.vlv_win_end,
            "revoked": self.vlv_revoked,
        }


@dataclass(frozen=True)
class GasketGateDecision:
    gasket_id: str
    vlv_allowed: bool
    vlv_block_reason: str

    def serialize_vlv_decision(self) -> Dict[str, Any]:
        return {
            "gasket_id": self.gasket_id,
            "allowed": self.vlv_allowed,
            "reason_code": self.vlv_block_reason,
        }


@dataclass(frozen=True)
class GasketVisibilitySnapshot:
    vlv_rest_gen: int
    vlv_visible_ids: Tuple[str, ...] = field(default_factory=tuple)
    vlv_blocked: Tuple[GasketGateDecision, ...] = field(default_factory=tuple)
    vlv_all_masked: bool = False
    vlv_mask_reason: str = ""

    def serialize_vlv_visibility(self) -> Dict[str, Any]:
        return {
            "restriction_generation": self.vlv_rest_gen,
            "visible_ids": list(self.vlv_visible_ids),
            "blocked": [b.serialize_vlv_decision() for b in self.vlv_blocked],
            "all_masked": self.vlv_all_masked,
            "mask_reason": self.vlv_mask_reason,
        }
