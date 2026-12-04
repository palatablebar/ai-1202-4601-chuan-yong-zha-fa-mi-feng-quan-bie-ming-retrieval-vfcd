# 船用闸阀密封圈别名检索架构与工程深度登记

- **所属领域**：AI/ML — 搜索与推荐（查询改写与词典版本生效）
- **服务角色**：面向船厂轮机备件员，承接船用闸阀维修领料询单并输出按现行词典生效并保留原字符区间的密封圈代用件清单
- **运行依赖**：Python 3.11 纯标准库（零第三方依赖），持久化基于 SQLite WAL 与原子 JSON 导出
- **跨模块版本传播**：词典（lexicon）、目录（catalog）、限制/授权（restriction）、遥测（telemetry）四维世代号经 SQLite 台账单调推进，并在回执核验与反馈提交时严格校对

## 功能模块

| 编号 | 模块名称 | 职责摘要 | 核心文件 | 验证测试 |
| --- | --- | --- | --- | --- |
| M1 | 别名词典与字符偏移 | 解析船厂口语别名并保留原询单字符区间与词典世代。 | `src/valvealias/gasket_lexicon/contracts.py`, `src/valvealias/gasket_lexicon/alias_spans.py`, `src/valvealias/gasket_lexicon/service.py` | `tests/test_gasket_lexicon.py` |
| M2 | 密封件目录暂存与回滚 | 隔离坏行并按乐观锁签发或回滚密封件目录世代。 | `src/valvealias/seal_catalog/contracts.py`, `src/valvealias/seal_catalog/edition_store.py`, `src/valvealias/seal_catalog/service.py` | `tests/test_seal_catalog.py` |
| M3 | 耐压公差与禁装校核 | 按半开窗口与船级社禁装清单筛除超公差备件。 | `src/valvealias/marine_spec_gate/contracts.py`, `src/valvealias/marine_spec_gate/tolerance_guard.py`, `src/valvealias/marine_spec_gate/service.py` | `tests/test_marine_spec_gate.py` |
| M4 | 词条与料号双路召回 | 结合词条倒排与尺寸料号通道执行秩融合召回。 | `src/valvealias/spare_matcher/contracts.py`, `src/valvealias/spare_matcher/dual_recall.py`, `src/valvealias/spare_matcher/service.py` | `tests/test_spare_matcher.py` |
| M5 | 双时点耐压实测兼容 | 按采样与到达双时点过滤试压读数并兼容单位换算。 | `src/valvealias/pressure_telemetry/contracts.py`, `src/valvealias/pressure_telemetry/bar_readings.py`, `src/valvealias/pressure_telemetry/service.py` | `tests/test_pressure_telemetry.py` |
| M6 | 代用件适配排序 | 综合召回秩次、耐压余量与原厂替换优先级产出清单。 | `src/valvealias/fit_ranker/contracts.py`, `src/valvealias/fit_ranker/seal_scoring.py`, `src/valvealias/fit_ranker/service.py` | `tests/test_fit_ranker.py` |
| M7 | 领料回执与版本核验 | 签发绑定四类上游版本的领料回执并拦截陈旧引用。 | `src/valvealias/requisition_audit/contracts.py`, `src/valvealias/requisition_audit/slip_ledger.py`, `src/valvealias/requisition_audit/service.py` | `tests/test_requisition_audit.py` |

## 深度陷阱登记表

| 陷阱编号 | 业务边界与故障场景 | 处理位置 | 验证测试 |
| --- | --- | --- | --- |
| TRAP-19 | 禁售与授权有效窗口严格按左闭右开 [start, end) 判定，起止边界不误放也不误杀 | `src/valvealias/marine_spec_gate/tolerance_guard.py` | `tests/test_marine_spec_gate.py::TestGasketRestriction::test_half_open_window_boundary` |
| TRAP-22 | 词典同义等价组按对称关系归并，并对生效窗口重叠且映射冲突的规则发出告警 | `src/valvealias/gasket_lexicon/alias_spans.py` | `tests/test_gasket_lexicon.py::TestGasketLexicon::test_equivalence_and_overlap_detection` |
| TRAP-23 | 目录发布与回滚校验预期世代号（乐观锁），冲突返回冲突异常，回滚时世代继续单调递增 | `src/valvealias/seal_catalog/service.py` | `tests/test_seal_catalog.py::TestGasketCatalog::test_optimistic_lock_and_monotonic_restore` |
| TRAP-25 | 输入含全角字符或 Unicode 组合音标时先做规范化匹配，并精确回溯原始字符偏移区间 | `src/valvealias/gasket_lexicon/alias_spans.py` | `tests/test_gasket_lexicon.py::TestGasketLexicon::test_unicode_nfkc_preserves_char_spans` |
| TRAP-26 | 回执与审计快照经临时文件刷盘后原子替换写入，服务重启后可完整回读状态 | `src/valvealias/requisition_audit/slip_ledger.py` | `tests/test_requisition_audit.py::TestGasketAudit::test_atomic_receipt_export_and_reload` |
| TRAP-35 | 回执绑定词典/目录/限制/遥测四维世代摘要，任一上游变更后沿用旧回执立即拦截 | `src/valvealias/requisition_audit/service.py` | `tests/test_requisition_audit.py::TestGasketAudit::test_stale_receipt_rejected_after_mutation` |
| TRAP-55 | 回执按**实际绑定备件**做相关性核验：无关备件试压上报、禁装或目录上新均不使原回执失效；仅绑定备件本体、禁装或读数变化才拦截 | `src/valvealias/requisition_audit/slip_ledger.py`, `src/valvealias/requisition_audit/service.py` | `tests/test_requisition_audit.py::TestGasketRelevantReceiptLifespan` |
| TRAP-56 | 回执号含 `hull_system`，同一询单在不同管系同时提交各签独立回执，互不覆盖 | `src/valvealias/requisition_audit/slip_ledger.py` | `tests/test_requisition_audit.py::TestGasketRelevantReceiptLifespan::test_same_query_across_systems_issues_separate_receipts` |
| TRAP-42 | 结合词条倒排与代码编码双路召回并采用倒数秩融合（RRF）生成稳定候选集 | `src/valvealias/spare_matcher/dual_recall.py` | `tests/test_spare_matcher.py::TestGasketRecall::test_dual_channel_rrf_fusion` |
| TRAP-43 | 禁售/停权规则独立于目录快照持久化，目录回滚至旧世代后不会复活已禁售项 | `src/valvealias/marine_spec_gate/service.py` | `tests/test_marine_spec_gate.py::TestGasketRestriction::test_restriction_survives_catalog_restore` |
| TRAP-45 | 严格匹配无命中时按预设层级记录放宽轨迹或返回明确零结果/拒答状态码 | `src/valvealias/spare_matcher/dual_recall.py` | `tests/test_spare_matcher.py::TestGasketRecall::test_zero_result_or_relaxation_trace` |
| TRAP-50 | 监测实验分组流量配比偏斜（SRM）及异常失败率，超阈值立即触发护栏告警与熔断 | `src/valvealias/pressure_telemetry/bar_readings.py` | `tests/test_pressure_telemetry.py::TestGasketTelemetry::test_srm_guardrail_breach_detection` |
| TRAP-53 | 上游词典、目录、禁售或遥测任一变更均推进对应世代位并向回执与审计模块实时传播 | `src/valvealias/requisition_audit/service.py` | `tests/test_requisition_audit.py::TestGasketAudit::test_edition_vector_propagation` |
| TRAP-54 | 脏查询、空白字符或过期凭据进入请求链时优雅退化并返回清晰可观测状态，不崩溃 | `src/valvealias/gasket_lexicon/service.py` | `tests/test_gasket_lexicon.py::TestGasketLexicon::test_dirty_query_graceful_degradation` |
