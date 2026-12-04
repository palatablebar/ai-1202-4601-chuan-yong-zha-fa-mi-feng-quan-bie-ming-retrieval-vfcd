"""船用闸阀密封圈别名检索主业务编排管道：串联 7 个独立子包并维护四维版本同步。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from valvealias.db_store import MarineWalLedger
from valvealias.gasket_lexicon.service import GasketLexiconService
from valvealias.seal_catalog.service import GasketCatalogConflictError, GasketCatalogService
from valvealias.marine_spec_gate.service import GasketRestrictionService
from valvealias.spare_matcher.service import GasketRecallService
from valvealias.pressure_telemetry.service import GasketTelemetryService
from valvealias.fit_ranker.service import GasketRankerService
from valvealias.requisition_audit.service import GasketAuditService, GasketStaleReceiptError


class GasketLookupPipeline:
    """负责船用闸阀密封圈别名检索的在线检索、暂存发布、回滚、禁售更新与回执核验。"""

    def __init__(self, store: MarineWalLedger) -> None:
        self.vlv_store = store
        self.vlv_lock = threading.RLock()
        conn = store.connection
        self.vlv_lexicon = GasketLexiconService(conn)
        self.vlv_catalog = GasketCatalogService(conn)
        self.vlv_restriction = GasketRestrictionService(conn)
        self.vlv_recall = GasketRecallService()
        self.vlv_telemetry = GasketTelemetryService(conn)
        self.vlv_ranker = GasketRankerService(conn)
        self.vlv_audit = GasketAuditService(conn)

    def read_vlv_status(self) -> Dict[str, Any]:
        """汇总数据库模式、表记录数、四维世代与熔断状态。"""
        with self.vlv_lock:
            editions = self.vlv_audit.read_vlv_editions()
            return {
                "service": "valvealias",
                "title": "船用闸阀密封圈别名检索",
                "mode": "lexicon",
                "db_path": str(self.vlv_store.vlv_db_path),
                "journal_mode": self.vlv_store.read_vlv_journal_mode(),
                "editions": editions.serialize_vlv_editions(),
                "active_schema": self.vlv_telemetry.active_vlv_schema(),
                "breaker_tripped": self.vlv_ranker.is_vlv_breaker_tripped(),
                "counts": self.vlv_store.fetch_vlv_counts(),
            }

    def execute_vlv_query(
        self,
        query_text: str,
        at: str = "2026-12-02T10:00:00Z",
        zone: str = "",
        limit: int = 5,
        user_id: Optional[str] = None,
        subject_id: str = "",
        layer: str = "",
        history: Optional[Sequence[str]] = None,
        export_receipt_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """执行从词典解析、禁售过滤、双路召回、双时点遥测到重排与回执签发的完整链路。"""
        with self.vlv_lock:
            parsed = self.vlv_lexicon.parse_vlv_request(
                query_text,
                at,
                history,
            )
            items = self.vlv_catalog.list_vlv_items()
            cat_gen = self.vlv_catalog.current_vlv_cat_gen()
            visibility = self.vlv_restriction.evaluate_vlv_items(
                items,
                at,
                user_id,
            )
            recall_res = self.vlv_recall.retrieve_vlv_candidates(
                parsed,
                items,
                visibility,
                zone,
            )
            bundle = self.vlv_telemetry.resolve_vlv_bundle(items, at)
            plan = self.vlv_ranker.rank_vlv_candidates(
                recall_res,
                items,
                bundle,
                limit,
                subject_id,
                layer,
                at,
            )
            slip = self.vlv_audit.issue_vlv_receipt(
                parsed,
                visibility,
                plan,
                cat_gen,
                bundle.vlv_tel_gen,
                at,
                export_receipt_path,
                vlv_zone=zone,
                vlv_bundle=bundle,
            )
            plan_data = plan.serialize_vlv_plan()
            return {
                "service": "valvealias",
                "evaluated_at": at,
                "outcome_code": plan_data["outcome_code"],
                "gasket_matches": plan_data["gasket_matches"],
                "quota_allocation": plan_data["quota_allocation"],
                "experiment_arm": plan_data["experiment_arm"],
                "breaker_tripped": plan_data["breaker_tripped"],
                "breaker_reason": plan_data["breaker_reason"],
                "grounded_answer": plan_data["grounded_answer"],
                "query_analysis": parsed.serialize_vlv_query(),
                "visibility": visibility.serialize_vlv_visibility(),
                "recall": recall_res.serialize_vlv_recall(),
                "telemetry": bundle.serialize_vlv_bundle(),
                "receipt": slip.serialize_vlv_receipt(),
            }

    def upsert_vlv_lexicon_rule(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.vlv_lock:
            return self.vlv_lexicon.upsert_vlv_rule(payload, at)

    def list_vlv_lexicon_rules(self) -> List[Dict[str, Any]]:
        with self.vlv_lock:
            return [r.serialize_vlv_rule() for r in self.vlv_lexicon.list_vlv_rules()]

    def stage_vlv_catalog_batch(
        self,
        batch_id: str,
        rows: Sequence[Dict[str, Any]],
        at: str,
    ) -> Dict[str, Any]:
        with self.vlv_lock:
            summary = self.vlv_catalog.stage_vlv_batch(batch_id, rows, at)
            return summary.serialize_vlv_stage()

    def publish_vlv_catalog_batch(
        self,
        batch_id: str,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.vlv_lock:
            edition = self.vlv_catalog.publish_vlv_batch(batch_id, expected_generation, at)
            return edition.serialize_vlv_edition()

    def restore_vlv_catalog_generation(
        self,
        target_generation: int,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.vlv_lock:
            edition = self.vlv_catalog.restore_vlv_generation(target_generation, expected_generation, at)
            return edition.serialize_vlv_edition()

    def list_vlv_catalog_items(self) -> List[Dict[str, Any]]:
        with self.vlv_lock:
            return [it.serialize_vlv_item() for it in self.vlv_catalog.list_vlv_items()]

    def set_vlv_restriction(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.vlv_lock:
            return self.vlv_restriction.set_vlv_restriction(payload, at)

    def upsert_vlv_grant(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.vlv_lock:
            return self.vlv_restriction.upsert_vlv_grant(payload, at)

    def ingest_vlv_telemetry(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.vlv_lock:
            return self.vlv_telemetry.ingest_vlv_point(payload, at)

    def trip_vlv_breaker(self, reason: str, at: str) -> Dict[str, Any]:
        with self.vlv_lock:
            return self.vlv_ranker.trip_vlv_breaker(reason, at)

    def reset_vlv_breaker(self, at: str) -> Dict[str, Any]:
        with self.vlv_lock:
            return self.vlv_ranker.reset_vlv_breaker(at)

    def verify_vlv_receipt(self, receipt_id: str) -> Dict[str, Any]:
        with self.vlv_lock:
            chk = self.vlv_audit.verify_vlv_receipt(receipt_id)
            return chk.serialize_vlv_check()

    def submit_vlv_feedback(self, receipt_id: str, note: str, at: str) -> Dict[str, Any]:
        with self.vlv_lock:
            return self.vlv_audit.submit_vlv_feedback(receipt_id, note, at)


GasketPipelineConflictError = GasketCatalogConflictError
GasketPipelineStaleReceiptError = GasketStaleReceiptError
