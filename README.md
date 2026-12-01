# 蒲环纺机·环形绕线架落纱相位复验

将台架编码器角度拟合为完整的周期密度，生成旋转一圈内的复验相位窗。

蒲环纺机售后试验室 · 7 人，负责检修后的环形绕线架空载复验。检修员在围护内完成空载测试，用编码器记录落纱触发相位。复验班按照参考组的典型触发角度复测和查找偏移批。

- 接近 359° 和 1° 的同一位置容易被表格分成两段。
- 只有圆均值时会掩盖同架的第二个常见触发位置。
- 一批偏离可能被另一批正常测次抵消，需要按复验批逐批检查。

**上游** 读取按绕线架与参考或复验批标识的编码器角度 CSV。

**下游** 将已签发的复验窗口和值班员要复测的异常批号交给台架班。

## 业务接口

| 模块 | 接口 |
|---|---|
| 落纱相位记录 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV（含可选 `encoder_generation` 代次列） |
| 编码器双机对照记录 | `GET /api/comparisons` 查询，`POST /api/comparisons` 登记同一测次双机读数 CSV，`GET /api/comparisons/{id}` 与 `/csv` 读取 |
| 相位窗验算 | `POST /api/runs` 提交异步计算（可带 `comparison_id`），`GET /api/runs/{id}` 读取状态、结果和指标 |
| 计算单重试/重算 | `POST /api/runs/{id}/retry` 用提交时锁定的对照快照重跑原单；`POST /api/runs/{id}/recompute` 用最新/指定对照另开新单重算待判批 |
| 绕线架复验检查 | `GET /api/domain/spool-recheck/{run_id}` 提供下游结构化数据（含换算结论与暂停清单），`GET /api/runs/{id}/csv` 导出明细 |
| 相位复验单 | `POST /api/runs/{id}/review` 复核签发（暂停判定架不可签发），`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 审计 | `GET /api/audit` 读取导入、计算、签发、退回、对照导入、重试、重算记录 |

## 模型与输入

**环形 von Mises 核密度与弧段概率质量**

每个参考相位贡献等权 von Mises 核，密度与 exp(64·cos(θ−θᵢ)) 成正比，使用 2πI₀(64) 归一化。以 1° 为间距枚举与输入宽度相同的弧段，借助周期 CDF 差计算概率质量。按局部极大的概率质量选至多 3 段，单段至少 12%，各段互不重叠，起止可跨 0°。用独立复验批的实际弧段命中率评估，总体至少 65%、每批至少 50%，与模型概率之差不超过 25 个百分点。窗口是台架复测位置建议。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 测次编号 | text |
| `frame` | 绕线架编号 | text |
| `batch` | 台架试验批号 | text |
| `split` | 样本用途 | 参考 / 复验 |
| `phase_deg` | 落纱编码器相位（°） | 0–360 |

运行参数 `window_width` 默认 42，范围 18–90。每个复验窗按固定弧长搜索，360° 与零位连续。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 跨代编码器零位换算

绕线架换过几代编码器，旧代批次的相位必须换算到**现用零位**后再拟合窗口与判定。换算口径固化在 `src/business/encoder.py`：

1. **同一测次双机读数拟合圆周偏移**：对照记录每行是同一测次上旧代编码器与现用编码器的一对读数 `(old_phase_deg, current_phase_deg)`，换算方向为 `现用 ≡ 旧 + δ (mod 360)`；路径一取配对圆周差的圆均值作为 δ。
2. **另留整批校验（路径二）**：对照按批号留出整批（行内 `role=校验`，或批号含 `校验/check/ck` 标记；多批未标记时确定性地留出排序最后的一批），用该批两机角度圆均值之差得到第二条偏移，并逐测次核对换算误差。
3. **一度门槛**：拟合残差、校验批每个测次的换算误差都 `≤ 1°`，且两条路径偏移的最短圆周差 `≤ 1°` 时，换算判定为可用，可跨代接用（支持 `E1→E2→E3` 多代链偏移合成，每段都须可用）。
4. **只暂停受影响批次**：没有可用换算（缺对照、读数不足）或任一误差/路径差超过 1° 时，对应 `(绕线架, 旧代)` 的参考/复验批不参与拟合与命中统计，逐批列入 `paused_batches` 与卡片 `by_batch`（`status=paused`），架结果 `decision=暂停判定` 并写明原因；同架其他代次批次与其他绕线架照常计算，整单仍为 `succeeded`。
5. **晚到对照与重试锁定**：对照记录按内容哈希登记为不可变版本（`comparisons` 表）。`POST /api/runs` 带 `comparison_id` 时，提交即把对照行快照写入 `runs.comparison_snapshot`；`POST /api/runs/{id}/retry` 重跑原计算单只使用该快照，**不换用当时之后到达的对照记录**。补齐后的对照以新版本导入，再用 `POST /api/runs/{id}/recompute`（可带 `comparison_id`，缺省取最新版本）开一张 `source_run_id` 指回原单的新计算单重算待判批。
6. **结果留痕**：结果行新增导出列 `conversion_used`（实际采用的换算：偏移、两路径值、路径差、最大误差、对照批号）与 `pause_reason`（暂停原因）；`result.conversions` 给出全部换算裁定，`/api/domain/spool-recheck/{run_id}` 同步返回 `conversions` 与 `paused_batches`。复核员不能签发 `暂停判定` 的绕线架（接口返回 422）。

相位 CSV 在原 5 列后新增可选列 `encoder_generation`（编码器代次，如 `E1`；留空或 `现用/current` 视为现用零位），旧的 5 列表头与既有种子数据完全兼容。对照 CSV 表头为：

| 字段 | 含义 | 格式 |
|---|---|---|
| `measure_id` | 同一测次编号（唯一） | text |
| `frame` | 绕线架编号 | text |
| `from_generation` | 旧编码器代次 | text |
| `to_generation` | 现用编码器代次 | text（可空，按对照链终点推断） |
| `batch` | 对照批号（整批校验按批预留） | text |
| `role` | 记录用途 | `拟合` / `校验`（可空，按批号约定划分） |
| `old_phase_deg` | 旧编码器读数（°） | 0–360 |
| `current_phase_deg` | 现用编码器读数（°） | 0–360 |
| `note` | 备注 | text（可空） |

种子数据额外登记 `蒲环_编码器跨代双机对照_2026-12-01.csv`（PH-R12 换算可用、PH-R13 两路径分歧超限、PH-R14 缺对照）与 `蒲环_旧代编码器复验批_2026-12-01.csv`（PH-R12/PH-R13/PH-R14 的 E1 批次），可直接按下面的演示班次走查。核心规则与 API 工作流由 `backend/tests/` 下的 pytest 覆盖（本地可用 SQLite 运行 `python -m pytest`）。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19531/healthz
```

API `http://127.0.0.1:19531`，OpenAPI 入口 `/docs`，数据库端口 `18031`（loopback）。
网关、FastAPI、计算 worker、MySQL 8、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计 |

```bash
curl -fsS http://127.0.0.1:19531/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `蒲环_落纱触发相位复验_2026-11-29.csv` 的文件可从数据版本接口导出。

1. 08:15 检修员导出蒲环_落纱触发相位复验_2026-11-29.csv。
2. 08:30 核查 3 台绕线架，每台两参考批 80 次和两复验批 50 次。
3. 08:45 输入 42° 的固定复验窗宽。
4. 08:50 核对 PH-R03 首选窗从 336° 至 18°，同时覆盖零位两侧。
5. 09:05 将 PH-R07-V1 零命中偏移批交故障组复验。
6. 09:20 复核员签发 PH-R03 和 PH-R11 复验窗。
7. 10:10 导入 `蒲环_编码器跨代双机对照_2026-12-01.csv` 与 `蒲环_旧代编码器复验批_2026-12-01.csv`（`GET /api/comparisons`、`POST /api/datasets`）。
8. 10:20 提交带 `comparison_id` 的 42° 计算单：PH-R12 的 E1→E2 偏移约 12.46°、两路径差 0.01°、校验最大误差 0.46°，换算跨代接用，首选窗 357° 跨零并进入签发；PH-R13 两路径差 3.03°、校验误差 3.31°，PH-R14 无对照，两架共 8 个批次暂停判定。
9. 10:40 导入补齐 PH-R14 的新版对照，`POST /api/runs/{id}/recompute` 另开新单重算，PH-R14 恢复为待签；对原单调用 `/retry` 仍复现 PH-R14 暂停（快照锁定首版对照）。

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- 规则与接口测试位于 `backend/tests/`（纯业务规则、`analyze` 编排、FastAPI + SQLite 端到端含重试快照），在 `backend/` 下执行 `python -m pytest` 即可，无需 Docker、MySQL 或 Redis。
- `backend/src/business` 存放数据生成、核心算法和业务交接，`models/routes/services` 管理存储、认证、任务和复核，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。
