# 船用闸阀密封圈别名检索接口与数据契约规范

## 1. 服务定位

- **包名**：`valvealias`
- **使用角色**：船厂轮机备件员
- **主业务对象**：船用闸阀维修领料询单
- **主业务结果**：按现行词典生效并保留原字符区间的密封圈代用件清单
- **核心指标字段**：`seal_pressure_bar`（标准单位 `bar`，兼容辅助单位 `kPa`，换算倍率 `0.01`）
- **业务分区字段**：`hull_system`

## 2. SQLite WAL 数据表清单

| 表名 | 角色 | 主键 / 唯一约束 |
| --- | --- | --- |
| `vlv_edition_ledger` | 四维世代台账（lexicon/catalog/restriction/telemetry） | `PRIMARY KEY (vlv_domain_slot)` |
| `vlv_lexicon_rules` | 词典映射与生效时间窗规则 | `PRIMARY KEY (vlv_rule_id)` |
| `vlv_active_gaskets` | 在线主目录记录 | `PRIMARY KEY (gasket_id)` |
| `vlv_staged_gaskets` | 暂存待发布批次（坏行已隔离） | `PRIMARY KEY (vlv_batch_id, gasket_id)` |
| `vlv_catalog_snapshots` | 历史目录世代全量快照 | `PRIMARY KEY (vlv_generation)` |
| `vlv_restriction_rules` | 禁售/停权独立约束表（不随目录回滚覆盖） | `PRIMARY KEY (gasket_id, vlv_win_start)` |
| `vlv_telemetry_feed` | 双时点（采样/到达）遥测与实验观测流水 | 索引 `(gasket_id, vlv_sampled_at)` |
| `vlv_issued_receipts` | 已签发回执与四维世代摘要台账 | `PRIMARY KEY (vlv_receipt_id)` |
| `vlv_runtime_state` | 授权凭据、Schema 版本与熔断开关状态 | `PRIMARY KEY (vlv_state_key)` |

## 3. HTTP API 端点与状态码

- `GET /healthz` → `200 OK`：返回 WAL 模式、各表计数、四维世代与熔断状态。
- `GET /routes` → `200 OK`：返回全部已注册路由清单。
- `GET /api/v1/editions` → `200 OK`：返回当前四维世代号与有效 Schema。
- `GET|POST /api/v1/gaskets` → `200 OK`：执行主查询，返回 `gasket_matches`、词典解析、可见性决策、召回轨迹、遥测摘要及绑定世代的 `receipt`。
- `POST /api/v1/lexicon` → `200 OK` / `400 Bad Request`：写入或更新词典规则并递增 `lexicon` 世代。
- `POST /api/v1/catalog/stage` → `200 OK`：校验待发布批次，合法行写入暂存表，非法行原样返回至 `rejected`。
- `POST /api/v1/catalog/publish` → `200 OK` / `409 Conflict`：校验 `expected_generation` 乐观锁后签发新世代。
- `POST /api/v1/catalog/restore` → `200 OK` / `409 Conflict`：按历史快照恢复主目录并继续递增目录世代号，保留独立禁售约束。
- `POST /api/v1/restrictions` / `POST /api/v1/grants` / `POST /api/v1/telemetry` → `200 OK`：分别推进 `restriction` / `telemetry` 世代。
- `GET /api/v1/receipts/<receipt_id>` → `200 OK`（有效） / `409 Conflict`（世代已漂移） / `404 Not Found`。
- `POST /api/v1/receipts/<receipt_id>/feedback` → `200 OK` / `409 Conflict`（陈旧回执拦截）。

### 回执相关性核验

回执除固化四维世代号外，还按**实际绑定备件**记录逐件指纹（目录本体、禁装原因、试压读数）。核验不再机械比对四维世代逐位相等，而是：

- **lexicon**：仍严格校核，词典改写变化使整张回执失效。
- **catalog**：仅绑定备件本体（存在性/标题/料号/耐压/生效窗）变化才失效；目录上新与回执无关的代用件不失效。
- **restriction**：仅绑定备件按左闭右开窗口新被禁装才失效；无关备件禁装不影响本回执。
- **telemetry**：仅绑定备件自身试压读数变化才失效；无关备件上报试压不使原回执失效。
- **管系隔离**：回执号与逐件指纹均包含 `hull_system`；同一句询单在不同管系分别签发独立回执，互不覆盖。

## 4. CLI 子命令约定

- `python3 -m valvealias init-db [--force]`：建表并幂等装载 `sample_data/baseline_seed.json`。
- `python3 -m valvealias status`：打印当前数据库状态与四维世代。
- `python3 -m valvealias lookup-gasket --query "..." [--at ...] [--zone ...]`：执行单次查询并输出结构化 JSON。
- `python3 -m valvealias demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m valvealias stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。
