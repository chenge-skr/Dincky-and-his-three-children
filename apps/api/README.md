# 后端（apps/api）

> 接手开发请先读 [docs/交接说明书.md](../../docs/交接说明书.md) 与根目录 [README.md](../../README.md)。

```bash
python -m pip install -r requirements.txt
python -m pip install -r requirements-optional.txt   # 可选：PyMuPDF（PDF 页内 bbox/页图）、OCR 等
python -m uvicorn app.main:app --reload --port 8000
python -m app.seed --mode steady
python -m pytest
```

- 接口文档：http://127.0.0.1:8000/docs
- 数据库：`data/app.db`（SQLite，WAL）。可随时删除，重新 seed 即可。
- 预置课包：`fixtures/preset-packs/probability-v1/pack.json`。
- 示例考纲：`fixtures/uploads/sample-syllabus.pdf`（上传接口的测试素材）。

## 可选：接 DeepSeek

复制根目录 `.env.example` 为 `.env`（或 `apps/api/.env`）后填 key；`.env` 不要提交：

```dotenv
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_MODEL=deepseek-chat

# 搜索可选：填任意一个即可；SEARCH_PROVIDER 可写 tavily/bocha/serper
SEARCH_PROVIDER=
TAVILY_API_KEY=
BOCHA_API_KEY=
SERPER_API_KEY=
```

模型/搜索 key 支持热读取（`.env` 保存后通常无需重启）；`OFFLINE_MODE` 等启动配置修改后需要重启后端。没填 key 时自动降级为离线演示，不报错。

也可以临时用 PowerShell 环境变量（只对当前终端生效，优先级高于 .env）：

```powershell
$env:DEEPSEEK_API_KEY = "sk-..."
$env:DEEPSEEK_MODEL   = "deepseek-chat"   # 可省略
```

确认是否读到了 key（不会显示 key 本身）：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health/config
```

返回里 `deepseek_enabled=true` 表示 DeepSeek 已生效；`search_chain` 是当前提供方链（例如 `["offline","keyless"]`、`["bocha","offline","keyless"]`）；`offline_mode=true` 表示强制离线。

## 搜索提供方与免 key 兜底

`/health/config` 里的 `search_chain` 是实际尝试顺序，默认：

1. 你配置的在线搜索（`SEARCH_PROVIDER` + 对应 key，若有效）；
2. 离线语料 `fixtures/offline-corpus`（目前有「数据结构」）；
3. **免 key 网页搜索**（Bing，失败退 360），抓不到再由前两级兜底。

不想用免 key 抓取时，在 `.env` 里加：

```dotenv
KEYLESS_SEARCH=0
```

免 key 方案不需要任何搜索 key，但受网络与搜索引擎限流影响，速度和稳定性不如正规 API；比赛演示建议以预置课包/离线语料和真实搜索 key 为主，免 key 方案作为备用。

强制离线（汇报 / 录屏 / 测试稳定）：

```dotenv
OFFLINE_MODE=1
```

## 主要接口

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/courses` | 建课（带 mode） |
| POST | `/intake/parse` | 一句话/多轮澄清解析成课程配置（预填表单，`history` 可选） |
| GET | `/health/config` | 当前模型/搜索配置（不显示 key） |
| GET | `/metrics`（别名 `/health/metrics`） | 构建成功率、解析器/OCR、引用/拒答、搜索缓存等运行指标 |
| GET | `/courses/{id}/plan` | 范围、预算、缺口 |
| GET | `/courses/{id}/build` | 建课步骤、首关与后台任务状态 |
| POST | `/courses/{id}/build/retry` | 重试失败的检索建课任务 |
| GET | `/courses/{id}/stages` | 关卡状态与进度 |
| GET | `/courses/{id}/current` | 下一张卡（题目会带题干与选项） |
| POST | `/courses/{id}/events` | `answer` / `help` / `skip` |
| GET | `/courses/{id}/coverage` | 覆盖矩阵 |
| POST | `/courses/{id}/coverage/{code}/swap` | 本地换源补缺口 |
| GET | `/courses/{id}/mastery` | 能力雷达 |
| GET | `/courses/{id}/concepts` | 知识点列表 |
| GET | `/courses/{id}/evidences` | 证据列表（带 page/bbox/locator） |
| GET | `/courses/{id}/traces` | 多智能体构建轨迹 |
| GET | `/courses/{id}/agents` | Agent DAG、依赖、状态、置信度、耗时与产物类型 |
| GET | `/courses/{id}/diffs` | 多来源差异 |
| POST | `/courses/{id}/search-build` | 手动触发无资料搜索建课（`?background=true` 走后台） |
| GET | `/courses/{id}/videos` | 课内视频列表 |
| GET | `/videos/{rid}/cues` | 字幕（句级时间戳） |
| POST | `/courses/{id}/videos/ask` | 暂停提问，返回带引用的回答 |
| POST | `/courses/{id}/videos/{rid}/index` | 为本地上传视频重新分析 |
| GET | `/courses/{id}/videos/{rid}/timeline` | 真实抽帧时间、语义片段、稀疏关联与知识锚点 |
| GET | `/courses/{id}/videos/{rid}/media` | 本地视频播放（支持 HTTP Range） |
| GET | `/courses/{id}/videos/{rid}/frames/{generation}/{filename}` | 可核对的真实帧图 |
| POST | `/courses/{id}/resources/upload` | 上传 PDF，解析并匹配知识点 |
| GET | `/courses/{id}/resources` | 已上传资料列表 |
| GET | `/courses/{id}/questions` | 题目列表 |
| POST | `/courses/{id}/debates` | 规则裁判辩论 |
| POST | `/courses/{id}/derivations` | SymPy 推导批改 |
| GET | `/courses/{id}/calibration` | Elo 校准与选题建议 |
| GET/POST | `/courses/{id}/messages` | 课内问答（拒答/缺口） |
| POST | `/courses/{id}/shares` | 只读分享 |

## 上传解析说明

- PPTX：python-pptx 解析标题/正文/表格/备注，python-pptx + Pillow 按形状 bbox 渲染页图；图片形状在安装可选 OCR 引擎时可识别，并把 OCR 框映射回形状 bbox（无 bbox 时保持 `None`，不补造）；证据带 bbox，页图可高亮。
- PDF：装了 PyMuPDF 就用它，能拿到每个文本块的 bbox 并渲染页图；扫描页/纯图片页在安装 OCR 引擎时渲染后识别并映射回页内坐标；没装 PyMuPDF 自动退回 pypdf（只用页码，没有 bbox）。
- Word / Markdown / TXT / HTML / CSV / Excel：DOCX 用 python-docx 解析标题、段落、表格；Markdown/TXT/HTML/CSV/XLSX 用标准库解析。没有真实页码的格式保存 `page=None`，用 `locator` 记录章节/段落/表格/工作表，不伪造页码或 bbox。
- 旧版 DOC / PPT / XLS：用 requirements 中的纯 Python 包 `msdoc2docx` / `ppt2pptx` / `msxls2xlsx` 转换后解析，不依赖本机 Office、COM 或 LibreOffice；转换失败会保留资源并给出说明。
- 重传：同内容按 SHA-256 去重（0 证据的旧资源允许重解析）；同文件名新内容在原资源上增量更新证据并保留学习游标/关卡，引用会随版本刷新；新文件没解析出文本时保留旧版本。
- 视频：上传只登记并记录时长，不做转写/抽帧（由队长负责）。

## 后台建课与运行参数

- `POST /courses` 传 `async_build: true`，或 `POST /courses/{id}/search-build?background=true`，会创建持久化 `AgentTask/AgentArtifact` DAG 并复用 `BuildJob/BuildEvent` 在后台执行；`GET /courses/{id}/build` 轮询任务状态，`GET /courses/{id}/agents` 查看独立 Agent 及依赖，失败可 `POST /courses/{id}/build/retry`。
- 上传资料同样进入 SourceAnalyst → EvidenceCurator → 内容 Agent 小组；课内问答和答题反馈分别记录 Tutor/GapScout 与 Coach 结构化 Agent 产物，不保存隐藏推理过程。
- 搜索链保持“在线 key → 离线语料 → 免 key”，新增 TTL 缓存与最小请求间隔：`SEARCH_CACHE_TTL_SECONDS`、`SEARCH_MIN_INTERVAL_MS`。
- 可选 OCR：安装 `rapidocr-onnxruntime` 或 `pytesseract` 后启用；`OCR_ENGINE=none` 可关闭。未安装时保持降级，不伪造文本/坐标。
- 指标：`GET /metrics`（或 `/health/metrics`）。
- 迁移：`python -m app.core.migrations`（启动时幂等执行；当前只有 `0001_baseline`，改表前仍需先沟通）。
