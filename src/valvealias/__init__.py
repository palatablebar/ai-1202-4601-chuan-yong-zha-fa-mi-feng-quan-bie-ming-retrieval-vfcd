"""船用闸阀密封圈别名检索后端服务包。"""

from valvealias.db_store import MarineWalLedger, resolve_vlv_db_path
from valvealias.pipeline import GasketLookupPipeline
from valvealias.seed_loader import load_vlv_baseline_seed, load_vlv_dirty_bundle

PACKAGE_NAME = "valvealias"
SERVICE_TITLE = "船用闸阀密封圈别名检索"
DEFAULT_PORT = 18240
DEFAULT_ENDPOINT = "/api/v1/gaskets"
METRIC_FIELD = "seal_pressure_bar"
METRIC_UNIT = "bar"
ALT_METRIC_UNIT = "kPa"
ZONE_FIELD = "hull_system"
ARCHETYPE_MODE = "lexicon"
RESULT_COLLECTION_KEY = "gasket_matches"


def describe_vlv_package() -> dict[str, object]:
    """返回服务包元信息，便于自检与路由清单核对。"""
    return {
        "package": PACKAGE_NAME,
        "title": SERVICE_TITLE,
        "port": DEFAULT_PORT,
        "endpoint": DEFAULT_ENDPOINT,
        "metric": METRIC_FIELD,
        "unit": METRIC_UNIT,
        "zone_field": ZONE_FIELD,
        "mode": ARCHETYPE_MODE,
    }


__all__ = [
    "ARCHETYPE_MODE",
    "DEFAULT_ENDPOINT",
    "DEFAULT_PORT",
    "METRIC_FIELD",
    "METRIC_UNIT",
    "PACKAGE_NAME",
    "RESULT_COLLECTION_KEY",
    "SERVICE_TITLE",
    "ZONE_FIELD",
    "MarineWalLedger",
    "GasketLookupPipeline",
    "describe_vlv_package",
    "load_vlv_baseline_seed",
    "load_vlv_dirty_bundle",
    "resolve_vlv_db_path",
]
