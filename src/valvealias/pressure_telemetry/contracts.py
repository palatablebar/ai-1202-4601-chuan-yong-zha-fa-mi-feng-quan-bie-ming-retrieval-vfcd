from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass(frozen=True)
class GasketTelemetryPoint:
    gasket_id: str
    vlv_obs_val: float
    vlv_obs_unit: str
    vlv_schema_ver: str
    vlv_sampled_at: str
    vlv_arrived_at: str
    vlv_exp_arm: str = ""
    vlv_arm_impr: int = 0
    vlv_arm_fail: int = 0

    def serialize_vlv_point(self) -> Dict[str, Any]:
        return {
            "gasket_id": self.gasket_id,
            "raw_value": self.vlv_obs_val,
            "unit": self.vlv_obs_unit,
            "schema_ver": self.vlv_schema_ver,
            "sampled_at": self.vlv_sampled_at,
            "ingested_at": self.vlv_arrived_at,
            "arm": self.vlv_exp_arm,
            "exposures": self.vlv_arm_impr,
            "failures": self.vlv_arm_fail,
        }


@dataclass(frozen=True)
class GasketResolvedSignal:
    gasket_id: str
    vlv_canon_val: float
    vlv_obs_unit: str
    vlv_zscore: float
    vlv_src_kind: str
    vlv_schema_ver: str
    vlv_fb_reason: str = ""
    vlv_decay: float = 1.0

    def serialize_vlv_signal(self) -> Dict[str, Any]:
        return {
            "gasket_id": self.gasket_id,
            "canonical_value": round(self.vlv_canon_val, 6),
            "unit": self.vlv_obs_unit,
            "z_score": round(self.vlv_zscore, 6),
            "source_kind": self.vlv_src_kind,
            "schema_ver": self.vlv_schema_ver,
            "fallback_reason": self.vlv_fb_reason,
            "decay_factor": round(self.vlv_decay, 6),
        }


@dataclass(frozen=True)
class GasketGuardrailSummary:
    vlv_ctrl_n: int = 0
    vlv_trt_n: int = 0
    vlv_trt_fail: int = 0
    vlv_chi2: float = 0.0
    vlv_fail_rate: float = 0.0
    vlv_breached: bool = False
    vlv_breach_msg: str = ""

    def serialize_vlv_guardrail(self) -> Dict[str, Any]:
        return {
            "control_exposures": self.vlv_ctrl_n,
            "treatment_exposures": self.vlv_trt_n,
            "treatment_failures": self.vlv_trt_fail,
            "srm_chi2": round(self.vlv_chi2, 6),
            "failure_rate": round(self.vlv_fail_rate, 6),
            "breached": self.vlv_breached,
            "breach_reason": self.vlv_breach_msg,
        }


@dataclass(frozen=True)
class GasketSignalBundle:
    vlv_tel_gen: int
    vlv_active_schema: str
    vlv_signals: Dict[str, GasketResolvedSignal] = field(default_factory=dict)
    vlv_guardrail: GasketGuardrailSummary = field(default_factory=GasketGuardrailSummary)

    def serialize_vlv_bundle(self) -> Dict[str, Any]:
        return {
            "telemetry_generation": self.vlv_tel_gen,
            "active_schema": self.vlv_active_schema,
            "signals": {k: v.serialize_vlv_signal() for k, v in sorted(self.vlv_signals.items())},
            "guardrail": self.vlv_guardrail.serialize_vlv_guardrail(),
        }
