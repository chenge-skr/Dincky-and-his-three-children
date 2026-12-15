# AI 赋能学习生产力（软件创新大赛项目）

把「用户的一句话 / 一份资料 / 一个科目」编译成一关一关可学、可测、可追溯的短课。核心不是“让模型自由生成课程”，而是**可验证的课程编译**：证据优先、引用可定位、缺陷可修复、冲突可辩论、证据不足就拒答并留下缺口。

## 当前能做什么

- **文字理解**：首页输入一句自然语言 → 后台解析成「学什么 / 目的 / 强度 / 期限 / 每天时长」，预填表单，可修改，支持多轮澄清。规则优先，缺的项才让模型补，最终仍缺的项给默认值并写明。
- **三种来课方式**：预置课包（概率论、汇编语言）；无资料搜索（配置的在线 key → 离线语料 → 免 key 网页搜索）；上传资料（首页支持多选/追加/移除；支持 PDF/Word（doc、docx）/PPT（ppt、pptx）/Markdown/TXT/HTML/CSV/Excel（xls、xlsx）；PPTX 形状级 bbox 解析 + 页图渲染、图片可选 OCR；PDF 有 PyMuPDF 时带页内 bbox 与页图；旧版 doc/ppt/xls 用纯 Python 转换后解析；重传按版本增量更新）。首页选择了资料时优先按资料驱动生成，即使科目名与预置课包同名也不会被预置课包截获。
- **多智能体编课**：Planner / Miner / Scout / Composer / CrossChecker 五段流程，每一步写构建轨迹；DeepSeek 可用时抽概念、编撰关卡目标/讲义/小结（引用必须逐字命中证据）、出选择题、写提示和针对性纠错文案，并走原质检门；检索建课可选后台执行、显示进度并支持失败重试。新上传资料会增量补入知识点和关卡；闯关时按先修图、独立掌握度和 Elo 信息量动态选择下一关，未来关卡可重排但不打断当前关卡。已有离线关卡在填写模型 key 后，进入时也会自动补齐模型内容和题目。
- **质量门**：规则修复 + 引用命中原文 + 盲审 + 冲突辩论；题目带错因/维度/三级提示/原文引用。
- **学习闭环**：短关卡、三级帮助、错误诊断与补救、换题复测、能力雷达、Elo 题库校准、SymPy 推导批改与反事实换步；推导批改只在数学、概率统计、逻辑、离散数学等存在形式化推导的主题中显示。
- **证据定位**：PPT/讲义页图 + bbox 高亮；网页证据 `URL + 句子锚点`；引用持久化在题目与卡片上。
- **拒答与缺口**：证据不足时拒答、记缺口、先本地候选池再检索换源；模型自己拒绝回答时同样标为拒答。
- **其他**：来源差异卡、构建轨迹、只读分享、接力码、双语术语/核心概念介绍（优先用上传资料，没有资料时用预置材料，模型抽取学科重要概念并附中英名称和说明）、PWA 离线只读、预置视频问答；左侧栏每个主题带删除按钮，可连同题目、章节进度、构建任务、上传文件和页图缓存一起删除。

## 目录

```
apps/api/        FastAPI 后端（SQLAlchemy + SQLite）
apps/web/        React 18 + TS + Vite + Tailwind + TanStack Query
fixtures/        预置课包、离线语料、演示资料
scripts/         自检、演示动线、生成素材
docs/            方案、交接与开发文档
data/            运行数据（数据库、上传、页图、报告；不提交）
```

## 快速开始

### 后端

```powershell
cd apps/api
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- 接口文档：http://127.0.0.1:8000/docs
- 配置检查（不会暴露 key）：http://127.0.0.1:8000/health/config
- 数据库：`data/app.db`，可删除后重启自动重建；启动时会跑轻量幂等迁移（`schema_migrations`），**改表结构前仍先和队长确认**。

### 前端

```powershell
cd apps/web
pnpm install
pnpm dev
```

- 打开 http://127.0.0.1:5173
- 生产构建：`pnpm build`

### 环境变量（`.env`）

复制 `.env.example` 为 `.env`，不要提交。关键项：

- `DEEPSEEK_API_KEY`：不填则自动降级（标题/大纲规则出概念，不生成题目）。
- `SEARCH_PROVIDER`（`tavily` / `bocha` / `serper`）+ 对应 key：不填时走离线语料 + 免 key 网页搜索。
- `KEYLESS_SEARCH=0`：关闭免 key 网页搜索。
- `OFFLINE_MODE=1`：强制全离线（不调模型、不联网搜索），汇报/录屏更稳定。

## 验证

```powershell
cd apps/api
python -m pytest -q          # 当前 81 条
python scripts/smoke.py      # 需要后端已启动

cd ../web
pnpm build

cd ../..
python scripts/preflight.py
python scripts/demo_flow.py
```

注意：测试会强制离线（`tests/conftest.py` 设置 `OFFLINE_MODE=1`），不会消耗真实 key。`preflight/demo_flow` 连的是正在运行的后端；想要确定性演示，请用 `OFFLINE_MODE=1` 启动后端后再跑。

## 生成给队友的交接包

```powershell
python scripts/prepare_handoff.py
```

会在 `dist-handoff/` 生成带源码、预置资料和文档的压缩包，自动排除 `.env`、`data/`、`node_modules/`（不会把真实 key 和本机运行数据带出去）。

## 交接入口

- **先读**：[docs/交接说明书.md](docs/交接说明书.md) —— 你的任务、不可改动的核心机制、已知问题、验收标准。
- 目标与创新点：[项目说明书.md](项目说明书.md)
- 后台方案与进展：[docs/backend-plan.md](docs/backend-plan.md)
- 后端说明：[apps/api/README.md](apps/api/README.md)

## 视频归属

视频摄入、转写、抽帧由队长负责；当前仓库只保留预置视频问答和扩展点，接手同学不要自行实现或改动视频链路语义（详见交接说明书第 7 节）。
