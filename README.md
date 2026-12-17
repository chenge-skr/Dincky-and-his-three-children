# 学习通道

> **把一份资料，编成一条可验证的学习路径。**  
> AI 学习生产力平台 · Dincky and his three children

学习通道不是让模型“自由生成一门课”，而是把一句话、考纲或课件编译成一条可执行、可追溯、可验收的学习路径：**证据 → 引用 → 规则质检 → 学习 → 评测 → 缺口 → 修复**。

![学习总览](docs/images/overview.png)

## 为什么做这个产品

大多数 AI 学习工具停在“生成一份看起来合理的回答”：

- 内容有没有依据，不知道；
- 答错是因为哪个知识前提，不清楚；
- 能力到底有没有提升，只能凭感觉；
- 没讲到的内容，被模型自信地编过去。

学习通道反过来做：**先找到可核验的证据，再允许内容进入课程；先保留独立作答证据，再谈掌握度；证据不足就拒答，并把缺口留下来。**

## 产品体验

```mermaid
flowchart LR
    A[一句话 / 科目] --> B[需求解析与确认]
    B --> C{课程来源}
    C -->|预置| D[概率论 / 汇编语言]
    C -->|无资料| E[在线 key → 离线语料 → 免 key]
    C -->|上传| F[PDF / Word / PPT / Markdown / Excel / 视频登记]
    D --> G[知识点与先修图]
    E --> G
    F --> G
    G --> H[关卡与卡片]
    H --> I[规则质检 / 引用 / 反事实修复]
    I --> J[学习：短讲 → 例题 → 检查题 → 补救/复测]
    J --> K[独立证据账本]
    K --> L[能力雷达 / Elo 校准 / 复习队列 / 学习报告]
    J --> M[课内问答]
    M -->|证据不足| N[拒答 → 缺口 → 换源]
```

## 核心能力

### 1. 多种来课方式

- 预置课包：概率论、汇编语言；
- 一句话/科目：按“在线 key → 离线语料 → 免 key”搜索并建课；
- 上传资料：PDF、Word（doc/docx）、PPT（ppt/pptx）、Markdown、TXT、HTML、CSV、Excel（xls/xlsx），以及视频文件登记；
- 首页可多选、追加、移除资料；重新上传同一文件时按内容哈希去重/增量更新；
- 文件名含教学大纲/考纲/syllabus 的资料会标记“考纲优先”。

### 2. 持久化多智能体编课

编课由带依赖 DAG 的独立 Agent 协作完成：`RequirementAnalyst → SourceScout → SourceAnalyst Pool（并行）→ KnowledgeArchitect → CurriculumPlanner`。上传资料解析后也会进入 SourceAnalyst 黑板。每个知识点再执行 `EvidenceCurator → LessonComposer / ExampleDesigner / AssessmentDesigner（并行）→ 双 Solver + Citation/Factual/Pedagogy Critics（并行）→ DebateAgent → ReviewPanel → 条件式 RepairAgent → Publisher`。

Agent 拥有独立输入和上下文，通过版本化 `AgentArtifact` 黑板交换结构化产物；`AgentTask` 持久化状态、依赖、优先级、重试次数与耗时。解析、引用命中、拓扑、判分和正式发布仍由确定性工具负责，避免模型直接改正式课程数据。构建过程同时写入 `BuildEvent`，可通过 `/courses/{id}/agents` 查看真实任务图，通过 `/courses/{id}/traces` 查看事件轨迹。

学习运行期由 `TutorAgent` 执行证据约束问答，证据不足时由 `GapScoutAgent` 规划补源；答题后 `CoachAgent` 输出继续、补救复测或前置下探建议。运行期只保存结构化结论和最终回答，不保存隐藏推理过程；判分、账本、Elo 和卡片写入仍由确定性服务控制。

- 首关有卡就发布，其余知识点后台继续；
- 异步建课有进度、失败重试、启动恢复和缺失关卡补建；
- 上传资料增量吸收到已有结构，不重建已有进度；
- 支持来源差异、缺口、构建轨迹和来源核对。

### 3. 证据优先的内容生产

- LLM 可生成知识点、关卡讲义、引导例题、选择题、提示、错因补救和双语术语；
- **没有 API key 时自动降级为离线规则路径**，不伪造模型结果；
- 生成后仍走规则门、引用命中、反事实修复、盲审和规则裁判辩论；
- PPT/PDF 支持页图与 bbox，网页支持 URL + 句子锚点，文档支持章节/段落定位；
- 内容可冻结为版本：冻结后模型新编题先进入草稿队列，人工通过才进入关卡。

### 4. 学习闭环

- 短关卡（按卡片内容估算 6–12 分钟）；
- 三级帮助、错因诊断、针对性补救、换题复测；
- 只有独立作答进入证据账本；同一题只认第一条有效独立证据；
- 能力雷达未测完时显示未测，不把 0 分画成能力；
- 先修、掌握度、Elo 信息量决定下一关，未来关卡可重排，不打断当前关卡；
- 复习队列：错题立即到期，答对后按模式间隔排下一次；
- 每日计划、到期复习提醒、首错短前置建议、提问待检测标记；
- 结课验收与学习报告：维度覆盖、独立证据、综合正确率、未清缺口、错因，支持 Markdown 下载与打印/保存 PDF。

![学习报告](docs/images/report.png)

### 5. 课内问答与缺口闭环

- 学习关卡内置常驻助教，桌面右侧对话区和移动端底部入口，提问自动绑定真实卡片及相关证据；测评中使用助教会记录帮助等级。
- 问答携带最近对话和当前关卡上下文，但回答只能使用当前证据；
- 证据不足时拒答，记录 `GapEvent`，先本地候选池、再检索换源；
- 模型自己说“无法确认”也会标为拒答并进入同一缺口流程；
- 检索使用 BM25，并对当前关卡概念与问题覆盖率做轻量 rerank；
- 不可读文件/失效网页不会进入可用证据。

### 6. 桌面、移动端与可访问性

- 学习总览使用桌面双栏布局；手机端保留单栏阅读；
- 米白底色、奶白卡片、深森林绿主色；标题层级比正文更突出；
- 支持只读分享、接力码、PWA 离线只读；
- 学习页、构建页、质检页、报告页、复习页都有加载/错误/空状态。

## 七大创新点

| 创新点 | 实现 |
|---|---|
| 多智能体编课与轨迹 | 持久化 AgentTask DAG、并行 SourceAnalyst 与内容生产小组、AgentArtifact 黑板、单写入 Publisher |
| 规则裁判辩论 | 冲突触发；双方引用真实原文；引用存在/原文命中/算式/重复率/swap 双向核验；`pass/repair/reject/inconclusive` |
| 反事实修复 | 找缺陷 → 最小补丁 → 重跑全部检查 → 最多两轮；`repair_log` 保留 |
| 区域级引用 | `evidence_id` + 页码/bbox，或 URL + 句子锚点；原句必须命中证据 |
| 拒答优先与缺口闭环 | 拒答 → `GapEvent` → 自动换源 → 覆盖矩阵；模型自拒答同样记录 |
| SymPy + Elo 确定性校准 | 形式化推导批改与反事实换步；Elo 更新能力/难度并选信息量最高的复测题 |
| 证据优先 + 确定性判分 | 按选项 id 判分；`help=0` 才写独立证据账本；错因和补救不依赖模型自信 |

## 评测与可信度

- 答题卡只下发选项 id 与文本；对错、正确选项、错因和补救只在交卷后由服务端返回；
- 题目和关卡引用持久化在 `Question.citations` / `Card.payload.citations` / `Evidence.locator`；
- 事件支持 `event_id` 幂等；重复提交不会重复写 `Attempt`/`Ledger`；
- `Question.repair_log` 保留在题目数据中，不随答题卡下发；
- 同一题只保留第一条独立证据，雷达、正确率、证据数口径一致。

## 技术架构

```text
React 18 + TypeScript + Vite + Tailwind + TanStack Query
                        │
                        ▼
FastAPI + Pydantic v2 + SQLAlchemy 2 + SQLite(WAL)
                        │
      ┌─────────────────┼──────────────────┐
      ▼                 ▼                  ▼
 资料解析器       多智能体编课         学习/复习/报告
 PDF/Word/PPT     BuildJob/Event       Evidence/Attempt/Ledger
 OCR/页图/bbox    LLM + 规则质检       Review/Report/CourseGoal
      │                 │                  │
      └─────────────────┴──────────────────┘
                        │
      DeepSeek（可选） / 在线搜索（可选） / 离线语料 / 免 key 兜底
```

- **后端**：FastAPI、Pydantic v2、SQLAlchemy 2、SQLite WAL；启动时执行幂等迁移；
- **前端**：React 18、TypeScript、Vite、Tailwind CSS、TanStack Query；
- **解析**：python-pptx、python-docx、pypdf/PyMuPDF（可选）、Pillow、可选 OCR、旧版 Office 纯 Python 转换；可选依赖见 `requirements-optional.txt`；
- **模型**：DeepSeek 可选，`data/`、`.env` 不进入仓库；
- **测试**：pytest 95 条（未装可选 PyMuPDF 时 2 条 PDF 用例跳过）；Chrome/CDP E2E 冒烟脚本。

## 快速开始

### 1. 后端

```powershell
cd apps/api
python -m pip install -r requirements.txt
# 可选增强：装 PyMuPDF 后才有 PDF 页内 bbox/页图；不装时退回 pypdf 纯文本
python -m pip install -r requirements-optional.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- 接口文档：http://127.0.0.1:8000/docs
- 配置检查：http://127.0.0.1:8000/health/config（不显示 key 内容）
- 数据库：`data/app.db`；删除后可重建；迁移自动执行。

### 2. 前端

```powershell
cd apps/web
pnpm install
pnpm dev
```

打开 http://127.0.0.1:5173。

### 3. 环境变量

复制 `.env.example` 为 `.env` 后按需填写；`.env` 不提交。

```dotenv
DEEPSEEK_API_KEY=
DEEPSEEK_MODEL=deepseek-chat

SEARCH_PROVIDER=
TAVILY_API_KEY=
BOCHA_API_KEY=
SERPER_API_KEY=

KEYLESS_SEARCH=1
OFFLINE_MODE=0
```

- 不填 `DEEPSEEK_API_KEY`：自动走离线规则/模板能力；
- `SEARCH_PROVIDER` 可为 `tavily`、`bocha`、`serper`；
- 搜索链固定为“在线 key → 离线语料 → 免 key”；`OFFLINE_MODE=1` 强制只使用离线语料；
- `.env` 是本机配置，不进入 Git。

## 测试与验证

```powershell
# 后端（强制离线）
cd apps/api
python -m pytest -q

# 可选：启用 PDF 页内 bbox/页图（不装时 PDF 相关测试会跳过 2 条）
python -m pip install -r requirements-optional.txt

# 前端类型检查和构建
cd ../web
pnpm exec tsc --noEmit -p tsconfig.json
pnpm build

# 浏览器 E2E（需本机 Chrome、前后端已启动；脚本自动选/建概率论课程）
pnpm test:e2e
```

当前验证状态：

- 后端：当前环境 93 passed、2 skipped（缺可选 PyMuPDF）；装 `requirements-optional.txt` 后 PDF 用例会执行
- 前端：TypeScript 通过、Vite 生产构建通过
- 浏览器 E2E：学习总览、覆盖容器可滚动与底边对齐、复习队列页、学习报告页通过；Chrome profile 用系统临时目录

## 目录结构

```text
apps/api/          FastAPI 后端（模型、路由、服务、迁移、测试）
  app/services/    资料解析/编课/质检/问答/复习/报告/结构整理
  app/routers/     课程、事件、上传、问答、分享、视频等 API
apps/web/          React 前端（首页、构建、总览、关卡、质检、复习、报告）
fixtures/          预置课包、离线语料、演示资料
docs/              交接说明书、设计文档、修改说明、截图
scripts/           预检、演示、E2E 冒烟脚本
data/              本地数据库/上传/缓存（不提交）
```

## 文档

- [最终修改说明](docs/最终修改说明.md)：本版改动分类、验证与交接对应
- [开发交接说明书](docs/交接说明书.md)：原始交接背景与不可删除约束
- [后端方案](docs/backend-plan.md)
- [后端运行说明](apps/api/README.md)

## 已知边界

- 视频上传已接入后台自适应抽帧、多模态编码、稀疏知识锚点与证据回查。内嵌字幕直接解析，配置本地 faster-whisper 权重后可自动转写；配置 CLIP / VideoMAE 权重启用真实神经编码。未配置的模型采用明确标记的降级路径。参见 [视频处理方案](docs/video-architecture.md)；
- 结构整理只预览/合并当前关卡之后的近似概念，历史课程不自动重建；
- 新生成链路会过滤课程管理类概念/题目；旧版本已落库的课程管理类讲义/卡片不会自动改写，演示前建议删旧主题重建；
- 逐知识点任务会记录讲解/例题/练习/视频任务；视频走检索候选，例题/练习仍以证据 + 模型生成为主；
- 问答使用 BM25 + 轻量 rerank，尚未接入 FTS5 或外部向量库；
- 当前是本地单用户应用，尚未实现登录、多租户、生产级限流和审计；
- 免 key 搜索依赖外部站点，速度和稳定性不如配置好的搜索 API。

## 团队

**Dincky and his three children**

---

> 产品原则：**证据先于生成，校验先于发布，独立作答先于能力判断，缺口优先于“都能答”。**
