# 后台处理方案：任意科目、任意资料 → 可学、可测、可追溯的课

> 2026-12-14 · 对应「任何科目、任何资料都要能跑」这一目标。
> 视频解析（A9）按约定本版不做，单独设计。本方案不是推翻现有代码，而是在现有数据模型与五条已落地的检查/运行能力上，补上「从资料到知识」的编译链路。
> 2026-12-15 注：交接任务、红线机制与现状以 `docs/交接说明书.md` 为准；本文件保留设计思路与逐轮进展记录。

---

## 0. 一句话目标与四条底线

用户只给「学什么 + 学到什么程度 + 强度 + 期限 + 每天多少分钟」，可选传 PPT/PPTX/PDF。
后台要交出的不是一份计划，而是：**一张带来源的知识点图、一库带定位的证据、一关一关可学可测的卡片、一份说清楚缺什么的覆盖矩阵**。

底线：

1. **无证据不发布**：任何卡片、题目、回答必须能指向一条可核对的证据，否则只能是缺口或明确标注的「模型补充」。
2. **模型只提议，规则做裁判**：对错、引用是否命中、数值是否可复算、结论是否稳定，全部由确定性规则判定。
3. **可追溯**：每张卡、每道题都带 `evidence_id`，讲义是页码+bbox，PPT 是幻灯片号+形状 bbox，网页是 URL+段落/原句。
4. **诚实降级**：没搜到、没 key、没版面信息，都明确显示状态，不假装成功。

> 四条创新主线（反事实修复、规则裁判辩论、区域级引用、拒答-缺口闭环）已经从“质检条款”改成主链路上的必经机制，落位与现状见第 13 节。

---

## 1. 现状对照（代码里已经有的东西）

| 已有 | 位置 | 本方案里怎么用 |
|---|---|---|
| 预置课包（概率论/汇编） | `fixtures/preset-packs/*` | 冷启动兜底；也是现成的「已验证知识图」样例 |
| 建课 + 编课三步 | `services/catalog.py` | 之后被 `BuildJob` 替换；步骤结构保留 |
| 预算/先修/缺口 | `services/planner.py` | Planner 的范围约束求解器 |
| PDF/PPTX/视频上传、解析 | `services/uploads.py` | 资料分支的入口；本方案补 PPT 的 bbox 与结构抽取 |
| 证据 + 覆盖矩阵 + 换源 | `evidence` 表、`coverage/swap` | 编译产物与缺口的落点 |
| 区域级引用（讲义页图 + bbox） | `Evidence.tsx` | 证据定位器在 PPT 上复用同一套渲染 |
| 课内问答（检索 + 拒答 + 缺口信号） | `services/qa.py` | 运行时 Tutor 的现有实现 |
| 规则裁判辩论 | `services/debate.py` | 编译期冲突裁决用同一套规则 |
| 推导批改 + 反事实修复 | `services/derivation.py` | 其判定思想推广成编译期的「反事实修复门」 |
| 自校准题库（Elo/信息量） | `services/calibration.py` | 运行时选关、回炉，仍保留 |

**缺口**：在线检索适配器、从任意资料/任意科目生成概念与关卡、构建任务与多智能体轨迹、PPT 版式信息（bbox + 页图）。

---

## 2. 总体架构：三层 + 九智能体

```
用户输入（科目/目标/强度/期限/每天时长，可选 PPT/PDF）
        │
        ▼
┌───────────────────────────── 构建层（后台异步任务）─────────────────────────────┐
│  BuildJob 状态机：scope → structure → evidence → compile → verify → publish     │
│   Planner 规划 → Miner 知识结构 → Scout 找证据 → Composer 编关 → Solver 盲审      │
│   → CrossChecker 交叉验证（规则 / 盲审 / 一致性 / 扰动 / 反事实修复 / 辩论）        │
└──────────────────────────────────────────────────────────────────────────────┘
        │ 只发布通过验证的关卡
        ▼
┌───────────────────────────── 知识层（SQLite）────────────────────────────────┐
│  Concept/Edge · Resource · Evidence(带定位器) · Stage/Card/Question          │
│  BuildJob/BuildEvent(trace) · SearchJob · SourceDiff · GapEvent · Debate    │
└──────────────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌───────────────────────────── 运行层（现有）──────────────────────────────────┐
│  闯关 · 判分 · Coach 补救/复测 · Elo 标定 · Tutor 问答（拒答优先）· 雷达          │
└──────────────────────────────────────────────────────────────────────────────┘
```

九智能体沿用之前定的编制，改变的是**它们在新链路上承担的任务**：

| 编号 | 智能体 | 编译期职责 | 串/并 |
|---|---|---|---|
| A1 | Planner | 把用户输入拆成任务图：先做资料/搜索，再做概念、证据、关卡；给配额与验收标准 | 串 |
| A2 | Miner | 把大纲/PPT 标题/网页目录变成带来源的概念图（去重、同义词、先修、权重） | 串（全局） |
| A3 | Scout | 按概念检索、抓取、验可载入、切证据块；无资料时负责「找大纲、找讲解、找例题」 | 并（按概念） |
| A4 | Composer | 用已验证证据编关卡卡片与检查题（含选项、错因、提示、维度） | 并（按概念） |
| A5 | Solver | 盲审：只看题面 + 证据，独立解题（看不到 Composer 的理由） | 并 |
| A6 | CrossChecker | 质检与裁决：引用/原句/数值/选项/先修/一致性 + debate + 反事实修复 | 串 |
| A7 | Coach | 运行期：错因、补救、复测、步骤级批改（推导） | 运行期 |
| A8 | Tutor | 运行期：课内问答，证据不足就拒答 | 运行期 |
| A9 | Video | 视频理解（转写/抽帧/锚点/暂停提问） | **本版不做** |

编排规则沿用已定的：先修图闭合在编关前、证据定版在出题前、全局去重/难度在发布前；概念之间并行（并发 4）；Solver 与规则检查并行；只在结论冲突时启动辩论。

新增两张日志表支撑「可观测的多智能体」：

- `BuildJob`：状态、当前阶段、开始/结束时间。
- `BuildEvent`：每个阶段/智能体一行（agent、phase、level、message、payload、ms），前端建课进度直接读它，同时是答辩的 trace。

---

## 3. 分支 A：没有资料 —— 搜索怎么做

### A1 范围契约（Planner）
用户输入「线性代数 / 期末备考 / 稳扎稳打 / 7 天 / 30 分钟」时，先产出一份**检索画像**：

- 科目别名：中英文名、简称、常见英文缩写；
- 级别与目标：大学期末 / 考研 / 入门；
- 检索域：本中文名 + 常见英文名；可带 `site:` 限定；
- 来源偏好：官方考纲/教学大纲 > 公开教材目录 > MOOC 课程页 > 一般博客。

### A2 大纲发现（Scout 负责找，Miner 负责对账）

**查询族**（每族独立 `SearchJob`，记录真实查询词与结果数）：

| 族 | 示例查询 | 目的 |
|---|---|---|
| 考纲 | `线性代数 教学大纲 site:edu.cn`、`线性代数 考试大纲` | 拿到官方/高校范围 |
| 目录 | `线性代数 教材 目录`、`syllabus filetype:pdf` | 拿到章节层级 |
| 课程页 | `线性代数 中国大学MOOC`、`Linear Algebra MIT OCW` | 拿到授课章节顺序 |
| 例题 | `线性代数 典型例题 解析` | 找到可切证据的例题与讲解 |
| 术语 | `线性代数 syllabus`、英文对照 | 双语术语本 |

**检索适配器**（`SearchProvider` 接口，配置化切换）：

- 在线：Tavily / 博查 / Serper（任一填 key 即可；国内演示优先博查，英文内容用 Tavily）；
- 离线：`OfflineCorpus`（预置的公开大纲/教材目录片段，用于断网演示与兜底）；
- 免 key：`KeylessProvider`（免 key 网页搜索：Bing，失败退 360；抓不到再由离线语料兜底），可用 `KEYLESS_SEARCH=0` 关闭；
- 课包：命中预置科目直接走预置知识图（概率论/汇编当前就是这条路）。

> 现在的行为：预置课包优先；自定义科目按「配置的在线 key → 离线语料 → 免 key 网页搜索」依次尝试，`get_provider()` 返回 `ChainProvider`。没有搜索 key 也能用免 key 兜底，但速度和结果稳定性不如正规搜索 API，界面上用 `/health/config` 显示当前提供方链。

### A3 抓取与解析
- `httpx` 抓取（超时、UA、大小限制、域名白名单、私网地址拦截、重定向校验）；
- 正文用 `trafilatura`，PDF 用 pypdf（有 PyMuPDF 则用它的页面/文本块/bbox）；
- 从 HTML 标题层级或 PDF 编号列表抽「大纲节点」，保留 URL + 小节锚点。

### A4 大纲对账（这一步是创新点）
把多份大纲合成一张图，而不是信第一份：
- 节点归一（同义词/英文对应/去重）；
- 每个概念的 `sources` 记录它出现在哪几份材料；
- 同一概念在不同来源的深度、范围、叫法不一致 → 写 `SourceDiff`，界面上出**来源差异卡**；
- 权重 = 来源数 × 考纲中位置（一级/二级）；
- 先修关系优先来自来源的章节顺序，模型仅做候选补全；最终用 `graphlib` 查环。

如果**一份大纲都找不到**：
1. 用 LLM 先验生成候选大纲（`origin=llm_prior`，强制打「无来源」标签）；
2. 不允许这些概念进入「已备好」状态；
3. 运行期问答对这类内容只能拒答或明示「模型补充」；缺口信号进覆盖矩阵。

### A5 证据检索（Scout，按概念并行）
每个概念拆成任务：概念讲解 / 例题 / 练习 / （视频待接入）。
- 查询 = 概念名 × 任务类型 × 同义词轮换，**最多两轮换词换源**；
- 结果去重（URL/内容 hash）、可载入性验证（网页有正文、PDF 能解析）；
- 切证据块，带定位器：网页用 `{url, section, quote}`，PDF 用 `{page, bbox?}`；
- 打分 = 来源权威 × 考点匹配 × 可读性；每张卡最多取 1–3 条；
- 查不到 → 记 `GapEvent`，概念状态 `gap`，界面可「换源」。

### A6 编译、质检、发布
见第 5 节；发布按先修顺序，**第一关就绪即可开始学**，其余后台继续。

### A7 全离线兜底
| 情况 | 行为 |
|---|---|
| 有课包 | 直接用课包（现在的两条学科） |
| 无课包、无网络、有资料 | 资料分支（第 4 节） |
| 无课包、无网络、无资料 | 显示「需要资料或联网」；不编造；仍可先建空课程 |
| 无课包、无网络、有资料但只有图片 | 抽不出文本 → 标缺口，提示需要可复制文本的 PPT |

---

## 4. 分支 B：有资料 —— PPT 怎么处理

### B1 上传与存储
- 支持 PDF / PPTX / PPT（旧版只存不解析，提示另存）；
- 校验扩展名、大小（PPT/PDF 20MB、视频 200MB）；按 sha256 去重；
- 存 `data/uploads/{course_id}/{sha}.{ext}`，记录来源与日期；无用户权限体系，课程即工作区。

### B2 PPTX 解析（核心：不要 OCR，用 PPT 自带的几何）
用 `python-pptx`：
1. 读幻灯片尺寸（EMU → 点，1 点 = 12700 EMU）；
2. 逐 slide 遍历形状：文本框、标题占位符、表格、备注；
3. 每个形状抽成块：`{slide, shape_id, role(title/body/note/table), text, bbox:[x0,y0,x1,y1]}`；
4. 图片形状记录图片 blob 与位置（供页图）；
5. **页图生成**：用 Pillow 在幻灯片尺寸的空白图上按形状 bbox 画文字、贴图片 → 与证据 bbox 完全对齐；复杂图表/异形排版再走 LibreOffice 转 PDF 渲染（可选）。

> 这一步的价值：**用户自己传的 PPT 也能点引用高亮到幻灯片内的那一块**，而且不依赖 OCR、不依赖外部模型，离线可用。这是「区域级引用」这第四个创新点从“预置讲义”扩展到“用户自己的资料”的关键。

### B3 结构抽取
- 标题识别：标题占位符优先，其次字号最大/首个文本框；
- 目录页检测（含“目录/Contents/大纲/Outline”且条目 ≥3）；
- 顺序即章节；跨页重复出现的词作为候选概念；
- 表格：表头 + 行 → 定义/分类证据块；
- 备注：作为补充讲解证据（角色=note，权重低于正文）。

### B4 概念图（Miner）
- 有 LLM key：结构化输出 `concepts[]（name, aliases, prereqs, canvas 来源片段）`，Pydantic 校验 + `graphlib` 查环；
- 无 key：**标题即概念**的降级版：抽取标题/目录项，按顺序连接先修，自动打 `origin=ppt_outline` 标签；不冒充语义理解；
- 与课包合并：同名/同义词合并；用户资料优先提供证据，课包提供结构与权重；冲突写 `SourceDiff`；
- 每个概念必须带至少一条证据，否则标 `gap`。

### B5 证据块与引用
- 每个形状/段落 = 一个证据块，带 `slide + bbox`；
- 归一化文本（去标点、大小写）后用**子串命中**判定引用是否属实；
- 版本号 = 文件 hash；新上传/重传 → 增量重建受影响的概念（保留已学证据与进度）。

### B6 编译与质检
与分支 A 同一套 Composer/Solver/CrossChecker，不另写一套；证据不足的概念走缺口流程。

### B7 PDF 与「纯图片」资料
- PDF：有 PyMuPDF 用逐词 bbox，否则 pypdf 只到页码级（当前就是这状态）；
- 纯图片/扫描件：暂不做 OCR（需要 [tesseract] 或视觉模型，作为后续）；标缺口并提示换可复制文本的格式。

---

## 5. 质检与四个创新点的落位

### 5.1 质量门（按顺序，前门不过不进后门）

| 门 | 规则 | 失败处理 |
|---|---|---|
| G1 知识图 | 无环、先修闭合、每个概念有来源或有「无来源」标签 | 打回 Miner 重跑（≤2 次） |
| G2 证据 | 每个卡片 ≥1 条可定位证据；引用原句经归一化后必须是证据原文子串 | 缺则 `gap`，不发布 |
| G3 题目 | 恰好一个正确项、选项不重复、每个干扰项有错因、数值题可复算、难度先验存在 | 打回 Composer |
| G4 一致性 | 同概念多来源数值/口径冲突 → `SourceDiff`，出差异卡 | 不静默选一个 |
| G5 盲审 | Solver 独立求出的答案必须与题目标答一致 | 不一致 → 走 5.2 |
| G6 辩论 | 规则四条 + swap 双向，结论翻转则 `reject` | 打回或缺口 |
| G7 反事实修复 | 缺陷定位后，Composer 给最小修改；**修改后重跑 G2–G6 全部通过**才接受 | 两轮仍不过 → `reject`/缺口 |
| G8 发布 | 先修已发布的关卡才放行；全局去重、难度梯度检查 | 延后或标缺口 |

### 5.2 规则裁判辩论（用于 G5 冲突）
- 主张方（Composer）：答案与理由，带引用；
- 质疑方（Solver/Critic）：只看题面与证据，指出不支持处；
- 规则裁判（确定性）：引用存在、原句命中、数值复算、重复率；
- **swap**：把两方位置互换再判一次，结论不稳定直接降级；
- 全链路写 `DebateSession`，前端「课程质检」可回放（已实现）。

### 5.3 反事实修复（编译期的推广）
现有推导批改已证明「把错的一步换成对的，后续就通」。编译期把它推广为：

> 缺陷 = 断言 D；修复 = 最小改动 P；接受条件 = 在 P 下重跑所有质量门，D 消失且不出现新缺陷。

例如题目答案与盲审不符 → 改题干限定/改答案/改选项三种最小补丁，逐一重跑 G2、G3、G5、G6；哪个能过且改动最小就用哪个；都不行就拒绝发布并标缺口。每次补丁与验证结果写进 `BuildEvent`，可回放。

### 5.4 区域级引用（编译期强制）
- 证据定位器分三种：`page+bbox`（PDF/预置讲义）、`slide+bbox`（PPTX）、`url+section+quote`（网页）；
- 发卷前校验：每个引用的定位器必须能解析到资源、且引用原句命中原文；
- 前端点击引用 → 打开对应页图/幻灯片页图 → 高亮 bbox；网页跳原文段落。

### 5.5 拒答优先（编译期 + 运行期）
- 编译期：没证据不发关；有证据但观点冲突，标差异卡；
- 运行期（已实现）：问答先检索证据，证据门不过就拒答，并写 `GapEvent`，覆盖矩阵显示“被问到但答不上 N 次”。
- 这两个方向共用同一张 `gap_events` 表，所以**搜索缺口、换源、问答拒答、覆盖矩阵是同一个闭环**。

### 5.6 另外两条已落地的链路（保持）
- **可验证推导**：SymPy 按已知量表逐步求值 + 反事实修复（Stage C）。
- **自校准题库**：Elo 更新 θ/b、信息量选题、偏离先验标待回炉（Stage D）。

---

## 6. 数据模型补充

现有 `Course / Concept / ConceptEdge / Resource / Evidence / Stage / Card / Question / Attempt / LedgerEntry / MasterySnapshot / GapEvent / Message / DebateSession / ItemParam / Ability / ShareLink / HandoffLink` 保留，新增：

| 表 | 关键字段 |
|---|---|
| `BuildJob` | id, course_id, status, phase, started_at, finished_at, error |
| `BuildEvent` | id, job_id, agent, phase, level, message, payload, ms, created_at |
| `SearchJob` | id, course_id, concept_code, round, query, provider, status, results_count, created_at |
| `SourceDoc`（并入 Resource 亦可） | source_type(pack/upload/web/llm), checksum, license, parse_status, page_count, meta |
| `SourceDiff` | id, course_id, concept_code, field, values, sources |

扩展字段：
- `Evidence`：增加 `locator JSON`（page/bbox | slide/bbox | url/section/quote）、`quote_hash`、`verified`；旧列 `page/bbox/t_start/t_end` 保留兼容；
- `Concept`：增加 `origin`（pack/ppt_outline/llm/material）、`confidence`、`source_ids JSON`；
- `Course`：增加 `build_status`、`material_mode`（none / upload / search）。

---

## 7. 接口（构建链路新增/改造）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/courses` | 建课 + 创建 BuildJob；返回 `course_id/job_id` |
| GET | `/courses/{id}/build` | 步骤与状态（现有，扩展为读 BuildJob/BuildEvent） |
| GET | `/courses/{id}/build/stream` | SSE 推送每个 BuildEvent（可选，之后接） |
| POST | `/courses/{id}/resources/upload` | 上传资料；解析后创建增量 BuildJob |
| GET | `/courses/{id}/concepts` | 概念图与来源 |
| GET | `/courses/{id}/sources` | 来源列表（含类型、许可、解析状态） |
| GET | `/courses/{id}/coverage/{code}/swap` 附近已有换源 POST | 补证据/换来源 |
| GET | `/courses/{id}/traces` | 多智能体轨迹（演示用） |

现有运行期接口（`/current`、`/events`、`/messages`、`/videos/ask`、`/shares`…）不动。

---

## 8. 性能与成本底线

- 首关 ≤ 30 秒可点（预置路径已达标；在线路径用已缓存大纲 + 第一概念的证据先出关）；
- 整门课（8 概念）后台 ≤ 3 分钟；并发 4；
- 每个模型调用：结构化输出 + 1500 token 以内；缓存键 = 概念 + 证据哈希 + 模板版本；
- 单个概念两轮换源仍无证据 → 停止并标缺口；
- 任何智能体失败只影响对应概念，不影响已就绪关卡；
- 断网/无 key 时自动切离线语料 + 课包；界面明确显示当前模式。

---

## 9. 验收用例（实现后逐条自动检查）

1. **无资料+在线**（配 key）：输入任意科目（如线性代数），两轮内产出一份来自 ≥2 个来源的大纲，概念图无环，首关可学，每个卡片可回指来源。
2. **无资料+无 key**：明确提示需要资料或联网，不生成假引用；可先建空课程。
3. **有 PPT**：传一份 20 页 PPTX，标题成为概念、每张卡引用指向 `slide+bbox`，点引用能高亮到那一块；页图为真实渲染。
4. **有 PDF**：现有路径继续可用（页码级定位；装上 PyMuPDF 后自动升级为 bbox）。
5. **质检**：故意写入一道错误答案的题 → Solver/CrossChecker 发现 → 辩论/反事实修复要么改对，要么拒绝发布，事件可回放。
6. **缺口**：某概念无证据 → 覆盖矩阵显示缺口；点换源后补上；问答问该概念先拒答并记 gap_signals。
7. **任意科目**：不以“概率论/汇编”写死任何分支——课包只是「已验证材料」的一种来源。

---

## 10. 实施顺序（每一步都能单独演示）

| 阶段 | 做什么 | 产出 |
|---|---|---|
| P1 | PPTX → 证据块（bbox）、页图、标题/目录结构、无 LLM 的概念降级抽取 | 自定义主题能出现「来自你的 PPT」的知识点与证据 |
| P2 | DeepSeek 结构化抽取：概念/先修/关卡/题目；G1–G4 质量门 | 有 key 时自定义主题自动出关 |
| P3 | 搜索适配器 + 大纲发现 + 证据检索（Tavily/博查任一）+ 离线语料 | 无资料可建课 |
| P4 | BuildJob/BuildEvent 编排与轨迹、G5–G7（辩论、反事实修复）、发布策略 | 多智能体后台可视化 |
| P5 | 前端展示：来源差异卡、证据定位（PPT 页图高亮）、缺口/换源闭环 | 比赛演示件 |

> 视频 A9 按约定单独立项：转写（faster-whisper）、关键帧 OCR、字幕时间轴、暂停提问；本方案只保留 `Evidence` 的 `t_start/t_end` 作为未来接入点。

---

## 11. 边界与风险

- 没有搜索 key / LLM key 时，搜索与 LLM 概念抽取只是「设计好了、代码待接」，演示必须提前配好 key或在配置里声明离线模式；
- 网页抓取要遵守 robots、版权与许可，证据只保留短引用与链接；课件/教材默认只做用户自己的资料；
- 跨语言（英文大纲 → 中文概念）依赖同义词与模型，需人工抽检；
- PPT 的 SmartArt/图表/公式如果是图片，文本抽不到 → 标缺口或后续 OCR；
- 旧版 `.ppt`、扫描 PDF、纯图片资料都属「暂不能解析」的明确状态，不猜。

---

## 13. 创新主线：从质检条款到主链路机制（2026-12-14 落地）

叙事：**不做“自动出课的 RAG”，做“可验证的课程编译器”** —— 每条 AI 产出必须带证据、能被证伪、能被修复，才进入学生视图。

| 机制 | 在后台的位置 | 现状 |
|---|---|---|
| **A 反事实修复门** | 新增 `services/verify.py`：一次产出 → 规则列出全部缺陷（结构/引用/数值/盲审/辩论）→ 最小补丁（重复正确项降级、补错因、维度兜底、重复选项去重）→ 重跑全部检查，最多两轮；无新缺陷才接受，每次补丁与重跑写 `repair_log` | 已接入出题编译链路（`generate_questions` 走 `counterfactual_repair`）；推导批改的“换步重跑”仍是独立的 Step C |
| **B 规则裁判辩论** | 主张方引用与答案/题干最相关的**真实原文句式**，质疑方优先用盲审另一选项去找**真实反证句**；规则裁判逐条核验引用存在、原文命中、算式、重复，并 swap 双向；裁决给出 `decision + reason + pro_verified/con_verified` | 已接入编译链路（盲审冲突触发辩论，只有 pass 发布）；规则判不了时明确输出 `inconclusive` |
| **C 区域级引用** | `Question.citations` / `Card.payload.citations` 持久化 `{evidence_id, page, bbox, locator, quote}`；网页证据 `locator={kind:web,url,title,quote}` 做**句子锚点**，证据页显示来源链接并高亮锚点句；问卷引用同样带 locator | 已接入；PDF 有 PyMuPDF 时拿 bbox 并渲染页图，没有则退回 pypdf 纯文本（本机安装 PyMuPDF 超时，代码路径已就绪但未实测） |
| **D 拒答优先闭环** | 课内问答无证据 → 写 `GapEvent` → 换源：先本地候选池，再走检索（配置 key 用在线提供方，否则离线语料）→ 抓正文、挑与问题重叠的段落、写证据和网页 locator → 提示再问；第二次提问即可引用新证据回答 | 已接入；测试已验证「拒答 → 自动换源 → 再问可答」，其中提供方检索换源用模拟 SearchProvider 验证，在线真实 key 待联调 |

验证记录：

- `pytest` 35 条通过：新增反事实最小补丁+重跑、不可修补拒绝、双方真实证据辩论（inconclusive）、盲审冲突触发辩论、拒答→检索换源→二次提问可答、网页证据句子锚点。
- 现场：概率论课问“独立性怎么判断？”→ 第一次 declined、gap_signals=1；第二次 declined=false、带引用；independence 覆盖状态变 ready。
- 现场：线性代数传 `sample-lecture.pptx` → 3 个知识点；讲义卡的 citations 带 `evidence_id/page/bbox/quote`。
- 现场：规则辩论输出「质疑方未能出证，主张成立」，主张方引用真实原文句「条件概率定义为 P(B|A)=P(A∩B)/P(A)，要求 P(A)>0。」；数据结构大纲证据带 `locator={kind:web,url,title,quote}`。

---

## 12. 进展记录

| 日期 | 完成 | 验证 |
|---|---|---|
| 2026-12-14 | P1：PPTX 形状级 bbox 解析、按 bbox 渲染幻灯片页图、标题即概念、自动生成关卡卡片、证据页内高亮、`BuildJob/BuildEvent` 轨迹、`GET /concepts` `/traces`、上传接口返回 `concepts_created` | pytest 24 通过、前端 build 通过；现场用 `fixtures/uploads/sample-lecture.pptx` 建自定义「线性代数」课：6 条证据、3 个知识点、3 个关卡、页图 200、轨迹 5 条 |
| 2026-12-14 | P2：DeepSeek 结构化出题（题面/选项/错因/维度/提示/原文引用）、规则校验与修复（多正确项降级）、引用命中原文门、盲审比对；无 key 自动降级（保留标题即概念、无题） | pytest 26 通过（含 monkeypatch 模拟模型返回与题目解析修复）；无 key 路径回归通过 |
| 2026-12-14 | P3：搜索适配器（Tavily/博查/Serper + 离线语料）、三组查询的大纲发现、多源对账与 `SourceDiff`、无资料自动建课、`POST /search-build`、`GET /diffs`；静态证据纳入列表 | pytest 27 通过、build 通过；现场「数据结构」：7 个知识点、2 份大纲、1 条差异（算法复杂度分析）、13 条证据、离线提供方 offline |
| 2026-12-14 | P4/P5：课包与搜索建课的 `BuildEvent` 轨迹、搜索建课真实步骤写回、构建失败隔离（mark_failed 事件）、前端新增「来源差异」「构建轨迹」区块、建课页显示编排轨迹 | pytest 28 通过、build 通过；现场：课包轨迹 5 个 agent、搜索建课步骤「检索到 2 份大纲，7 个知识点」「13 条证据，1 条来源差异」「7 关就绪」 |
| 2026-12-14 | P2 收尾：Miner 接入 DeepSeek 概念生成（名称/别名/先修/来源章节），仅采用引用原始章节的合法概念；材料与搜索两条链路都支持；无 key 保持标题/大纲规则版 | pytest 30 通过（含 PPTX 与离线大纲两条模拟模型测试）、build 通过、preflight/demo/smoke 全过 |
| 2026-12-15 | 免 key 备用搜索：新增 `KeylessProvider`（Bing → 360，中文查询收敛到科目词，过滤验证码/无关页），`get_provider()` 改为 `ChainProvider`（在线 key → 离线语料 → 免 key），`/health/config` 返回 `search_chain`；搜索建课候选限制为 12 个 | pytest 41 通过；真实 DeepSeek + 免 key 搜「操作系统」实测：3 份大纲、9 个知识点、18 道题（题库）、网页证据带 `locator`；创建约 71 秒 |

---

## 14. 接手深化（2026-12-15）

约束：七大创新点、搜索链顺序、既有接口字段与视频边界保持不变；仅做兼容扩展。本次不改表结构，新增轻量迁移工具仅记录基线。

| 方向 | 落地 |
|---|---|
| 文字解析 | `POST /intake/parse` 新增可选 `history`（最多 20 轮）与 `clarify`；返回 `missing_fields`、`clarifying_questions`、`needs_clarification`。规则扩展同义词、中英混合时间/强度/目的与科目别名；逐轮合并时后说的明确字段覆盖前面，模型仍只补缺失字段，默认值与截断写入 `notes`；前端 Home 支持多轮补充。 |
| PPT/PDF/文档 | 上传改用 SHA-256；PPTX 增加图片形状 OCR（真实形状 bbox）与图片页图贴回，表格/备注保持；PDF 在 PyMuPDF 下保留页内 bbox，低文本页渲染后 OCR 并按比例映射回页坐标；标题规范化后跨页合并（章节编号/续页后缀）。新增 DOCX（python-docx）、Markdown、TXT、HTML、CSV、XLSX 直接解析；旧版 DOC/PPT/XLS 用纯 Python 依赖 msdoc2docx/ppt2pptx/msxls2xlsx 转换后解析，不依赖本机 Office/LibreOffice。无真实页码的文档存 page=None + locator（章节/段落/表格/工作表），不伪造坐标。 |
| 增量重传 | 同内容重传按 hash 去重；同文件名新内容原资源原地更新，按证据匹配复用/替换并保留游标、Attempt/Ledger 与关卡；引用引用的资源证据会刷新定位，失效原句引用移除并写 `repair_log`，不静默放行；PPTX 同数量概念同步更新名称/关键词与目标/小结卡。新文件无文本证据时保留旧版本。 |
| 后台 | 新增显式 `async_build` / `search-build?background=true`：复用 `BuildJob/BuildEvent`，线程池执行检索建课；`GET /build` 返回 `job_status/job_phase/job_error/retryable`，新增 `POST /courses/{id}/build/retry`；服务启动把遗留 `building` 标为中断失败（可重试）。默认同步路径与 43 条既有测试语义不变。 |
| 搜索/安全 | `ChainProvider` 加 TTL 缓存与最小间隔限流（`SEARCH_CACHE_TTL_SECONDS` / `SEARCH_MIN_INTERVAL_MS`），保持 在线 key → 离线语料 → 免 key 顺序；网页抓取拒绝本机/内网 URL（SSRF 基础防护）；上传改为分块读取并在超限时立即拒绝。 |
| 指标/迁移 | 新增 `GET /metrics` 与 `GET /health/metrics`（构建成功率/耗时、资源解析器/OCR、引用/修复题、拒答/缺口、搜索缓存命中等）；新增 `app/core/migrations.py` + `schema_migrations`（`0001_baseline`，无破坏性语句，启动幂等运行）。 |
| 增量结构/动态选关 | 自定义课已有知识点时，新上传资料会按标题/模型抽取候选概念，增量新增知识点、关卡、卡片和先修边；关卡按先修图拓扑排序，不按上传顺序；运行期 `next-stage/select` 按先修是否满足、独立掌握度和 Elo 信息量选择下一关，只在未来关卡内重排，当前关卡进行中优先继续。 |
| 前端 | Build 页轮询进度、失败显示原因与重试；Home 输入澄清且资料支持多选/追加/移除并逐个上传；Course 上传支持多文件选择、PDF/PPT/PPTX/视频登记并显示重传/去重状态；Course“继续学习”调用动态选关；Chat 展示引用入口；质检 `inconclusive` 文案明确为“需人工复核”。 |
| 测试 | 新增 intake/uploads/jobs_metrics/document_formats 测试文件，后端 70 条通过；前端 `tsc --noEmit` 通过。 |

本机未安装 OCR 引擎，图片/扫描件 OCR 路径通过注入假 OCR 的测试验证；真实 DeepSeek/搜索 key 未在此轮使用（避免消耗与泄露）。后端 70 条测试、前端 `pnpm build`、离线 `scripts/smoke.py` 与 `scripts/demo_flow.py` 均已通过；Vite 完整 build 需在允许 esbuild 子进程的终端运行。
