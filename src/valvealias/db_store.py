"""船用闸阀密封圈别名检索 SQLite WAL 持久化存储层。"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

DEFAULT_VLV_DB_REL = Path("data/valvealias_ledger.sqlite3")
VLV_EDITION_SLOTS: Tuple[str, ...] = ("lexicon", "catalog", "restriction", "telemetry")


def resolve_vlv_db_path(explicit_path: Optional[str] = None) -> Path:
    """按参数与环境变量 VALVEALIAS_DB_PATH 解析 SQLite 数据库文件路径。"""
    raw_path = explicit_path or os.environ.get("VALVEALIAS_DB_PATH", "").strip()
    if raw_path:
        return Path(raw_path).expanduser()
    return DEFAULT_VLV_DB_REL


def _build_vlv_schema_statements() -> Tuple[str, ...]:
    """构造船用闸阀密封圈别名检索所需的 9 张业务与版本台账表 DDL。"""
    return (
        """
        CREATE TABLE IF NOT EXISTS vlv_edition_ledger (
            vlv_domain_slot TEXT PRIMARY KEY,
            vlv_generation INTEGER NOT NULL,
            vlv_updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS vlv_lexicon_rules (
            vlv_rule_id TEXT PRIMARY KEY,
            vlv_alias_src TEXT NOT NULL,
            vlv_canon_dst TEXT NOT NULL,
            vlv_rule_prio INTEGER NOT NULL,
            vlv_equiv_grp TEXT NOT NULL,
            vlv_eff_start TEXT NOT NULL,
            vlv_eff_end TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS vlv_active_gaskets (
            gasket_id TEXT PRIMARY KEY,
            gasket_title TEXT NOT NULL,
            hull_system TEXT NOT NULL,
            gasket_code TEXT NOT NULL,
            gasket_tags_json TEXT NOT NULL,
            seal_pressure_bar REAL NOT NULL,
            vlv_base_score REAL NOT NULL,
            gasket_exp_pos INTEGER NOT NULL,
            gasket_is_new INTEGER NOT NULL,
            vlv_win_start TEXT NOT NULL,
            vlv_win_end TEXT NOT NULL,
            gasket_meta_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS vlv_staged_gaskets (
            vlv_batch_id TEXT NOT NULL,
            gasket_id TEXT NOT NULL,
            vlv_snapshot_json TEXT NOT NULL,
            vlv_updated_at TEXT NOT NULL,
            PRIMARY KEY (vlv_batch_id, gasket_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS vlv_catalog_snapshots (
            vlv_generation INTEGER PRIMARY KEY,
            vlv_source_action TEXT NOT NULL,
            vlv_updated_at TEXT NOT NULL,
            vlv_snapshot_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS vlv_restriction_rules (
            gasket_id TEXT NOT NULL,
            vlv_block_reason TEXT NOT NULL,
            vlv_win_start TEXT NOT NULL,
            vlv_win_end TEXT NOT NULL,
            vlv_is_blocked INTEGER NOT NULL,
            PRIMARY KEY (gasket_id, vlv_win_start)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS vlv_telemetry_feed (
            gasket_id TEXT NOT NULL,
            vlv_obs_val REAL NOT NULL,
            vlv_obs_unit TEXT NOT NULL,
            vlv_schema_ver TEXT NOT NULL,
            vlv_sampled_at TEXT NOT NULL,
            vlv_arrived_at TEXT NOT NULL,
            vlv_exp_arm TEXT NOT NULL,
            vlv_arm_impr INTEGER NOT NULL,
            vlv_arm_fail INTEGER NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS vlv_issued_receipts (
            vlv_receipt_id TEXT PRIMARY KEY,
            vlv_issued_at TEXT NOT NULL,
            vlv_query_text TEXT NOT NULL,
            vlv_hull_system TEXT NOT NULL DEFAULT '',
            vlv_outcome_code TEXT NOT NULL,
            vlv_editions_json TEXT NOT NULL,
            vlv_edition_digest TEXT NOT NULL,
            vlv_result_ids_json TEXT NOT NULL,
            vlv_item_fps_json TEXT NOT NULL DEFAULT '{}',
            vlv_feedback_cnt INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS vlv_runtime_state (
            vlv_state_key TEXT PRIMARY KEY,
            vlv_state_json TEXT NOT NULL,
            vlv_updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_vlv_tel_item ON vlv_telemetry_feed (gasket_id, vlv_sampled_at)",
        "CREATE INDEX IF NOT EXISTS idx_vlv_rest_item ON vlv_restriction_rules (gasket_id, vlv_is_blocked)",
    )


class MarineWalLedger:
    """管理船用闸阀密封圈别名检索的 SQLite WAL 连接、表结构初始化与状态统计。"""

    def __init__(self, db_path: Path) -> None:
        self.vlv_db_path = Path(db_path)
        self.vlv_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._vlv_conn: sqlite3.Connection = sqlite3.connect(
            str(self.vlv_db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._vlv_conn.execute("PRAGMA journal_mode=WAL")
        self._vlv_conn.execute("PRAGMA synchronous=NORMAL")
        self._vlv_conn.execute("PRAGMA foreign_keys=ON")
        self._vlv_conn.execute("PRAGMA busy_timeout=5000")
        self.initialize_vlv_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._vlv_conn

    def initialize_vlv_schema(self, init_at: str = "2026-12-01T00:00:00Z") -> None:
        with self._vlv_conn:
            for ddl_sql in _build_vlv_schema_statements():
                self._vlv_conn.execute(ddl_sql)
            self._vlv_migrate_receipt_columns()
            for slot_name in VLV_EDITION_SLOTS:
                self._vlv_conn.execute(
                    "INSERT OR IGNORE INTO vlv_edition_ledger (vlv_domain_slot, vlv_generation, vlv_updated_at) VALUES (?, ?, ?)",
                    (slot_name, 1, init_at),
                )

    def _vlv_migrate_receipt_columns(self) -> None:
        """为既有回执表补齐管系与逐件指纹列，保证旧库平滑升级。"""
        vlv_cols = {str(r[1]) for r in self._vlv_conn.execute("PRAGMA table_info(vlv_issued_receipts)").fetchall()}
        if "vlv_hull_system" not in vlv_cols:
            self._vlv_conn.execute("ALTER TABLE vlv_issued_receipts ADD COLUMN vlv_hull_system TEXT NOT NULL DEFAULT ''")
        if "vlv_item_fps_json" not in vlv_cols:
            self._vlv_conn.execute("ALTER TABLE vlv_issued_receipts ADD COLUMN vlv_item_fps_json TEXT NOT NULL DEFAULT '{}'")

    def fetch_vlv_counts(self) -> Dict[str, int]:
        """返回关键表当前记录数，用于健康检查与运维巡检。"""
        table_map = {
            "lexicon_rules": "vlv_lexicon_rules",
            "gaskets": "vlv_active_gaskets",
            "staged_rows": "vlv_staged_gaskets",
            "snapshots": "vlv_catalog_snapshots",
            "restrictions": "vlv_restriction_rules",
            "telemetry_points": "vlv_telemetry_feed",
            "receipts": "vlv_issued_receipts",
        }
        counts: Dict[str, int] = {}
        for label, tbl_name in table_map.items():
            row = self._vlv_conn.execute(f"SELECT COUNT(1) FROM {tbl_name}").fetchone()
            counts[label] = int(row[0]) if row else 0
        return counts

    def read_vlv_journal_mode(self) -> str:
        row = self._vlv_conn.execute("PRAGMA journal_mode").fetchone()
        return str(row[0]).lower() if row else "unknown"

    def close(self) -> None:
        if self._vlv_conn is not None:
            self._vlv_conn.close()
