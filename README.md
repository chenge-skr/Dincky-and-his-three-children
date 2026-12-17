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

> 离线/连接 LLM 的能力边界与答辩话术见 [答辩与离线能力](docs/答辩与离线能力.md)；证据检索的向量与 rerank 方案见 [检索算法](docs/检索算法.md)；掌握度、路径与反馈方法见 [学习建模与反馈](docs/学习建模与反馈.md)。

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
    K --> L[能力雷达 / Elo + BKT 掌握度 / 复习队列 / 学习报告]
    J --> M[课内问答]
    M -->|证据不足| N[拒答 → 缺口 → 换源]
```

## 核心能力

### 1. 多种来课方式

- 预置课包：概率论、汇编语言；
- 一句话/科目：按“在线 key → 离线语料 → 免 key”搜索并建课；
- 上传资料：PDF、Word（doc/docx）、PPT（ppt/pptx）、Markdown、TXT、HTML、CSV、Excel（xls/xlsx），以及视频文件登记；
- 直接输入文字资料：在首页或课程页粘贴文字，支持 Markdown 标题、`第1章`、`1.1`、中文序号等自动分节，并生成可引用证据与知识点；
- 首页可多选、追加、移除资料；重新上传同一文件时按内容哈希去重/增量更新；
- 文件名含教学大纲/考纲/syllabus 的资料会标记“考纲优先”。

### 2. 持久化多智能体编课

编课由带依赖 DAG 的独立 Agent 协作完成：`RequirementAnalyst → SourceScout → SourceAnalyst Pool（并行）→ KnowledgeArchitect → CurriculumPlanner`。上传资料解析后也会进入 SourceAnalyst 黑板。每个知识点再执行 `EvidenceCurator → LessonComposer / ExampleDesigner / AssessmentDesigner（并行）→ 双 Solver + Citation/Factual/Pedagogy Critics（并行）→ DebateAgent → ReviewPanel → 条件式 RepairAgent → Publisher`。

Agent 拥有独立输入和上下文，通过版本化 `AgentArtifact` 黑板交换结构化产物；`AgentTask` 持久化状态、依赖、优先级、重试次数与耗时。解析、引用命中、拓扑、判分和正式发布仍由确定性工具负责，避免模型直接改正式课程数据。构建过程同时写入 `BuildEvent`，可通过 `/courses/{id}/agents` 查看真实任务图，通过 `/courses/{id}/traces` 查看事件轨迹。

学习运行期由 `TutorAgent` 执行证据约束问答，证据不足时由 `GapScoutAgent` 规划补源；答题后 `CoachAgent` 输出继续、补救复测或前置下探建议。运行期只保存结构化结论和最终回答，不保存隐藏推理过程；判分、账本、Elo、BKT 掌握度、复习间隔和卡片写入仍由确定性服务控制。

- 首关有卡就发布，其余知识点后台继续；
- 异步建课有进度、失败重试、启动恢复和缺失关卡补建；
- 上传资料增量吸收到已有结构，不重建已有进度；
- 支持来源差异、缺口、构建轨迹和来源核对。

### 3. 证据优先的内容生产

- **默认资料优先**：无模型时也能从上传资料生成讲解、原文完形题并走完学习/判分/复习/报告；
- 每门课可在「资料优先 / AI 增强」间切换：资料模式只用原文摘录和规则题，增强模式再启用模型讲义、例题和变体题；
- 模型可用时，知识点命名/合并、讲义、例题、选择题、提示和错因补救可由 LLM 生成，生成后仍走规则门、引用命中、反事实修复、盲审和规则裁判辩论；
- 问答默认先识别“定义 / 知识点 / 例子 / 原因”等意图，从证据中抽取直接回答句并标注引用，不再只列出出处；只有用户切到「AI 解读」才调用模型，且引用编号必须命中证据；
- 没有 API key 时自动降级为离线规则路径，不伪造模型结果；
- 出题与关卡内容会审查并剔除课程管理/要求类信息（主讲人、联系方式、课程主题、考核要求、评分标准等），不进入学习流；
- 课程页显示可见卡片的来源统计：原文/规则、AI 生成分别多少；卡片本身也标明来源；
- PPT/PDF 支持页图与 bbox，网页支持 URL + 句子锚点，文档支持章节/段落定位；
- PPTX 解析读取文本、表格、图表分类/系列、演讲者备注和图片 OCR，并按页面位置排序；缺少标题占位符时保守识别文本框标题；
- 纯文本解析识别 Markdown、中文章节、数字小节标题，按标题切分知识点并保留章节/行号定位。

### 4. 学习闭环

- 短关卡（按卡片内容估算 6–12 分钟）；
- 三级帮助、错因诊断、针对性补救、换题复测；
- 知识点级 BKT 知识追踪：只使用独立作答、按题目难度调整猜测/失误概率、按时间遗忘衰减，展示掌握概率与置信度；
- 错因标签、补救动作、证据引用和复测通过/未通过反馈；
- 只有独立作答进入证据账本；同一题只认第一条有效独立证据；
- 能力雷达与维度证据放在学习报告页；未测完时显示未测，不把 0 分画成能力；
- 关卡不逐关锁定，可随时点击进入任意关卡；动态调度综合 BKT 掌握度、近期错题、先修条件和 Elo 信息量；
- 学习/答题界面支持回到上一张可见卡片，回退不修改已产生的答题记录和证据账本；
- 复习队列：错题立即到期，答对后按模式 + BKT 掌握概率自适应间隔；
- 每日计划、到期复习提醒、首错短前置建议、提问待检测标记；
- 结课验收与学习报告：能力雷达、首答/作答/独立正确率、题目覆盖、错题与学习节奏等真实做题指标，以及维度证据、未清缺口、错因，支持 Markdown 下载与打印/保存 PDF。

![学习报告](docs/images/report.png)

### 5. 课内问答与缺口闭环

- 学习关卡内置常驻助教，桌面右侧对话区和移动端底部入口，提问自动绑定真实卡片及相关证据；测评中使用助教会记录帮助等级。
- 问答携带最近对话和当前关卡上下文，但回答只能使用当前证据；
- 证据不足时拒答，记录 `GapEvent`，先本地候选池、再检索换源；
- 模型自己说“无法确认”也会标为拒答并进入同一缺口流程；
- 检索使用 BM25 + 离线字符向量双路召回，再按 BM25、向量相似度、焦点/定义、当前概念与覆盖率做加权 rerank；向量实现只依赖 numpy，可跨终端复现；
- 不可读文件/失效网页不会进入可用证据。

### 6. 资料优先的离线边界

| 能力 | 无模型/离线 | 连 LLM |
|---|---|---|
| 资料解析、页码/bbox/章节/时间戳证据 | 完整 | 完整 |
| 知识点与关卡结构 | 标题、页序、章节规则抽取 | 可再由模型规范命名/合并（仍需校验） |
| 讲义 | 原文摘录 | 可选 AI 精讲、例题，引用可回查 |
| 题目 | 原文完形题、规则答案与干扰项 | 可选模型题、自然化题干与干扰项，规则门复核 |
| 课内问答 | BM25 + 本地向量检索 + 加权 rerank + 原文摘录 + 拒答/缺口 | 用户切到 AI 解读后，模型基于证据回答并核验引用 |
| 视频问答 | 本地检索 + 原帧/字幕 | 可选 AI 解读，仍须通过引用核验 |
| 判分、Elo、BKT、复习、计划、报告 | 完整 | 完整，不依赖模型 |
| 已知边界 | 无模型时不生成 AI 例题/自由讲解；命名按原文标题 | 依赖外部 API，模型失败自动回退到离线路径 |

### 7. 桌面、移动端与可访问性

- 学习总览使用桌面双栏布局；手机端保留单栏阅读；
- 米白底色、奶白卡片、深森林绿主色；标题层级比正文更突出；
- 支持只读分享、接力码、PWA 离线只读；
- 学习页、构建页、报告页、复习页都有加载/错误/空状态。

## 七大创新点

| 创新点 | 实现 |
|---|---|
| 多智能体编课与轨迹 | 持久化 AgentTask DAG、并行 SourceAnalyst 与内容生产小组、AgentArtifact 黑板、单写入 Publisher |
| 规则裁判辩论 | 冲突触发；双方引用真实原文；引用存在/原文命中/算式/重复率/swap 双向核验；`pass/repair/reject/inconclusive` |
| 反事实修复 | 找缺陷 → 最小补丁 → 重跑全部检查 → 最多两轮；`repair_log` 保留 |
| 区域级引用 | `evidence_id` + 页码/bbox，或 URL + 句子锚点；原句必须命中证据 |
| 拒答优先与缺口闭环 | 拒答 → `GapEvent` → 自动换源；模型自拒答同样记录 |
| Elo 能力校准 | 答题后更新能力 θ 与题目难度 b；复测优先选信息量最高的替补题 |
| BKT 知识追踪 | 每个知识点独立追踪掌握概率；时间遗忘、置信度和独立证据口径；与 Elo 分工：Elo 管题目/整体能力，BKT 管知识点掌握 |
| 动态学习路径 | 先修 BKT 未达标则不下探；已掌握跳过；待复测/近期错题优先；再按 Elo 信息量与缺口排序 |
| 学习反馈 | 错因标签、可回查证据的针对性补救、复测同错因优先选题；AI 解读可携带 BKT/最近错因诊断，但仍需引用核验 |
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
- **测试**：pytest 113 条（未装可选 PyMuPDF 时 2 条 PDF 用例跳过）；Chrome/CDP E2E 冒烟脚本。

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
- 浏览器 E2E：学习总览、复习队列页、学习报告页通过；Chrome profile 用系统临时目录

## 目录结构

```text
apps/api/          FastAPI 后端（模型、路由、服务、迁移、测试）
  app/services/    资料解析/编课/审校/问答/复习/报告
  app/routers/     课程、事件、上传、问答、分享、视频等 API
apps/web/          React 前端（首页、构建、总览、关卡、复习、报告）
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
- 问答使用 BM25 + 离线字符 n-gram 向量双路召回 + 加权 rerank，不依赖外部向量库或本地模型；向量表示可在 `embeddings.py` 接口处替换为语义模型；
- 当前是本地单用户应用，尚未实现登录、多租户、生产级限流和审计；
- 免 key 搜索依赖外部站点，速度和稳定性不如配置好的搜索 API。

## 团队

**Dincky and his three children**

---

> 产品原则：**证据先于生成，校验先于发布，独立作答先于能力判断，缺口优先于“都能答”。**
