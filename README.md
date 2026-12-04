> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 船用闸阀密封圈别名检索（`valvealias`）

面向**船厂轮机备件员**的纯 Python 3.11 标准库后端服务，围绕**船用闸阀维修领料询单**提供在线检索、目录暂存发布与回滚、禁售与窗口校验、双时点遥测兼容及回执审计能力，最终输出**按现行词典生效并保留原字符区间的密封圈代用件清单**。

## 核心特性

- **零第三方依赖**：全程仅使用 Python 3.11 标准库（`sqlite3`、`http.server.ThreadingHTTPServer`、`dataclasses`、`argparse`、`unittest`），无需联网装包。
- **持久化状态与版本传播**：内置 SQLite WAL 账本与原子 JSON 回执导出，维护 `lexicon`、`catalog`、`restriction`、`telemetry` 四维世代号。
- **双形态交互**：提供结构化 CLI 子命令与 JSON HTTP API，内置 `sample_data/baseline_seed.json` 与 `sample_data/dirty_scenario.json`。

## 模块结构

- **M1 `gasket_lexicon`（别名词典与字符偏移）**：解析船厂口语别名并保留原询单字符区间与词典世代。
- **M2 `seal_catalog`（密封件目录暂存与回滚）**：隔离坏行并按乐观锁签发或回滚密封件目录世代。
- **M3 `marine_spec_gate`（耐压公差与禁装校核）**：按半开窗口与船级社禁装清单筛除超公差备件。
- **M4 `spare_matcher`（词条与料号双路召回）**：结合词条倒排与尺寸料号通道执行秩融合召回。
- **M5 `pressure_telemetry`（双时点耐压实测兼容）**：按采样与到达双时点过滤试压读数并兼容单位换算。
- **M6 `fit_ranker`（代用件适配排序）**：综合召回秩次、耐压余量与原厂替换优先级产出清单。
- **M7 `requisition_audit`（领料回执与版本核验）**：签发绑定四类上游版本的领料回执并拦截陈旧引用。

## 快速开始

```bash
# 1. 初始化数据并检查状态
PYTHONPATH=src python3 -m valvealias init-db
PYTHONPATH=src python3 -m valvealias status

# 2. 执行常规查询与脏数据退化演示
PYTHONPATH=src python3 -m valvealias lookup-gasket --query "DN80 大闸皮圈 耐油" --at "2026-12-02T10:00:00Z"
PYTHONPATH=src python3 -m valvealias demo-dirty

# 3. 启动 HTTP 服务（默认端口 18240）
PYTHONPATH=src python3 -m valvealias serve --host 0.0.0.0 --port 18240
```

## 运行测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## Docker Compose 部署

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18240/healthz
```

更多契约与运维细节请参阅 `docs/SPEC.md`、`docs/DEPTH.md` 与 `docs/RUNBOOK.md`。
