/**
 * 中英界面文案字典。
 * 只收录界面文案（导航、标题、按钮、提示），不收录课程内容与数据。
 * key 为中文原文，value 为英文；未在字典中的文案保持中文原样。
 */
export const DICT: Record<string, string> = {
  // ---- 全局导航 / Shell ----
  学习通道: "Learning Channel",
  新主题: "New Topic",
  主题: "Topics",
  学习总览: "Overview",
  错题重练: "Practice Mistakes",
  学习报告: "Study Report",
  设置: "Settings",
  功能: "Sections",
  还没有主题: "No topics yet",
  删除主题及其后台缓存: "Delete topic and its cached files",

  // ---- 首页 / 建课 ----
  "今天想学点什么？": "What do you want to learn today?",
  "给我目标和时间，我把资料编成一关一关的短课。":
    "Give me a goal and a timeline; I'll turn your materials into bite-sized levels.",
  取消: "Cancel",
  发送: "Send",
  开始: "Start",
  "描述你想学什么，例如：概率论期末冲刺，7 天":
    "Describe what you want to learn, e.g. Probability final review in 7 days",
  "已识别你的要求，下面可以修改": "We parsed your request; feel free to adjust below",
  待填写: "To be filled",
  "已选择资料：按你的资料生成，不加载预置课包。":
    "Materials selected: generating from your files, no preset pack.",
  "还需要你补充一点": "One more thing we need",
  "例如：线性代数": "e.g. Linear Algebra",
  补充: "Add",
  "学什么": "What to learn",
  "例如：线性代数、概率论、Python 入门": "e.g. Linear Algebra, Probability, Python basics",
  "学到什么程度": "Your goal",
  期末备考: "Final exam prep",
  考研: "Grad school entrance",
  补基础: "Build fundamentals",
  就业: "Career prep",
  "用哪种强度": "Study intensity",
  速成: "Crash course",
  "只学高频考点与必要先修": "Only high-frequency topics and key prerequisites",
  稳扎稳打: "Steady",
  "覆盖全部必学点，两道题过关": "Cover all essentials; pass with two correct answers",
  厚积薄发: "In depth",
  "全部知识点 + 1.2 倍练习与更多复习": "All topics plus extra practice and reviews",
  已选: "Selected",
  "内容方式": "Content mode",
  资料优先: "Material first",
  "AI 增强": "AI enhanced",
  "原文摘录 + 规则题，无 Key 也能完整学习":
    "Text excerpts + rule-based questions; works fully without an API key",
  "AI 精讲与变体题，引用仍须核验": "AI explanations and variants; citations still verified",
  "多久学完（天）": "Finish in (days)",
  "每天（分钟）": "Minutes per day",
  "资料可以先不传；也可以上传文件或直接粘贴文字资料。系统会用预置课包与公开大纲匹配，自动整理知识点与关卡。":
    "Materials are optional. Upload files or paste text; the system matches preset packs and outlines to organize topics and levels.",
  "上传你的资料（可选，可多选；支持常见学习资料格式和视频）":
    "Upload your materials (optional, multiple; common formats and video supported)",
  清空: "Clear",
  移除: "Remove",
  "或者直接输入文字资料": "Or paste text materials directly",
  "添加为文字资料": "Add as text material",
  正在编课: "Building course",
  "正在创建课程…": "Creating course…",
  "智能识别失败，已按原文填入“学什么”，请手动调整。":
    "Auto-parse failed; filled the topic from your text. Please adjust manually.",

  // ---- 错题重练 / Reviews ----
  "错题立即到期，答对后按课程模式的间隔进入下一次复习。只做独立作答。":
    "Mistakes come due immediately; correct answers return on a spaced schedule. Independent answers only.",
  "正在读取错题重练…": "Loading practice mistakes…",
  "错题重练加载失败": "Failed to load practice mistakes",
  "现在没有到期复习题": "No reviews due right now",
  "先完成当前关卡，做错的题会自动进入这里。":
    "Finish the current level first; mistakes will appear here automatically.",
  "提交中…": "Submitting…",
  "提交复习": "Submit answer",
  下一题: "Next",
  "提交失败，请稍后重试": "Submission failed. Please retry.",
  复习通过: "Review passed",
  还需要再练: "Needs more practice",
  "← 课程": "← Course",

  // ---- 设置页 ----
  偏好设置: "Preferences",
  "在这里调整外观、字号和界面语言。设置会自动保存在本机。":
    "Adjust appearance, font size and interface language. Changes are saved on this device.",
  外观主题: "Appearance",
  浅色: "Light",
  深色: "Dark",
  跟随系统: "System",
  字号大小: "Font size",
  小: "Small",
  中: "Medium",
  大: "Large",
  界面语言: "Interface language",
  中文: "Chinese",
  英文: "English",
  "恢复默认": "Reset to defaults",
  "设置已保存": "Preferences saved",
  "主题与字号立即生效；界面语言会应用到导航和主要页面。":
    "Theme and font size apply instantly; language applies to navigation and main pages.",
  "课程内容（题目、资料、AI 生成内容）保持原语言，不受此设置影响。":
    "Course content (questions, materials, AI output) keeps its original language and is unaffected.",
  当前设置: "Current settings",

  // ---- 意见反馈 / Feedback ----
  意见反馈: "Feedback",
  "遇到问题或有点子？告诉我们，帮助把学习通道做得更好。":
    "Found a bug or have an idea? Let us know to make Learning Channel better.",
  反馈类型: "Feedback type",
  问题反馈: "Report a problem",
  功能建议: "Suggestion",
  其他: "Other",
  整体体验: "Overall experience",
  星: "stars",
  未评分: "Not rated",
  详细描述: "Details",
  "请描述你遇到的问题或想提的建议…": "Describe the problem or your suggestion…",
  截图: "Screenshots",
  "（选填，最多 3 张）": "(optional, up to 3)",
  移除截图: "Remove screenshot",
  添加截图: "Add screenshot",
  "最多上传 3 张截图": "You can upload up to 3 screenshots",
  "单张截图不能超过 2MB": "Each screenshot must be under 2MB",
  "截图读取失败，请重试": "Failed to read screenshot, please retry",
  "提交成功，感谢你的反馈！": "Submitted. Thanks for your feedback!",
  提交反馈: "Submit feedback",
  我的反馈: "My feedback",
  "只有你能看到自己提交的反馈（按本机匿名标识区分）。":
    "Only you can see your feedback (identified by an anonymous ID on this device).",
  "加载中…": "Loading…",
  反馈列表加载失败: "Failed to load feedback",
  还没有提交过反馈: "No feedback submitted yet",
  待处理: "Pending",
  已处理: "Resolved",
  编号: "ID",
};
