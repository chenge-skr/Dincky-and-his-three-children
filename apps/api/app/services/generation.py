"""P2：用 DeepSeek 结构化生成检查题，并做确定性校验、盲审比对、反事实修复。"""
import re

from ..models.entities import Card, Concept, Course, Question, Stage
from . import llm, verify
from .catalog import DIMENSIONS
from .debate import quote_hit

QUESTION_SYSTEM = (
    "你是出题助手。只根据给定证据出一道选择题，只输出 JSON："
    '{"questions":[{"stem":"...","options":[{"id":"a","text":"...","correct":true},'
    '{"id":"b","text":"...","correct":false,"error_cause":"错因代码",'
    '"remedy_title":"针对这个错因的纠正标题","remedy":"针对这个错因的具体纠正建议"}],'
    '"dimension":"概念辨析","difficulty_prior":2,'
    '"hints":{"1":"一句话提示","2":["第一步","第二步"],"3":"完整讲解"},'
    '"source_quote":"从证据里逐字摘的一句"}]}。'
    "每道题给 3-4 个选项，正确项位置不要总固定在 a；必须恰好一个正确项；"
    "每个错误选项都要有错因、纠错标题和纠错正文，干扰项要针对概念误区而不是随便凑数；"
    "不要把解释写成泛泛的“再检查一遍”；不要编造证据里没有的结论。"
    "只考学科知识：定义、原理、方法、应用、辨析、计算或例题。"
    "禁止考教师/主讲人姓名、学校/学院、课程中英文名、课程主题、QQ群/群号、联系方式/联系渠道、"
    "教材版本/页码/出版社/书号、课程安排、考核方式/比例、学分学时、教学目的、课程介绍、"
    "课程要求/教学要求/学习要求/考核要求/作业与出勤要求/评分标准/毕业要求/课程目标、"
    "教学环境/学习重点/上机实践/实验要求/授课方式/教学安排等课程管理与要求信息；"
    "不要以“本课程/该课程/这门课”为对象提问；"
    "不要考课程章节目录、教材目录、Prompt/提示词/AI 指令等非学科内容；"
    "如果证据只有这些信息，不要出题。"
)
ADMIN_META_PATTERN = re.compile(
    r"主讲人|主讲教师|授课教师|任课教师|教师姓名|老师姓名|哪位老师|老师是谁|"
    r"QQ\s*群|群号|联系方式|联系渠道|联系信息|课程联系|"
    r"(?:本|该|这)(?:门)?课程|"
    r"课程名称|课程主题|课程信息|课程介绍|课程简介|课程概述|课程性质|课程归属|课程代码|课程编号|"
    r"英文名称|课程英文名|英文名是什么|英文名|"
    r"开课学院|开课单位|授课对象|授课时间|授课地点|上课时间|上课地点|课程安排|"
    r"教学环境|学习重点|教学重点|学习难点|教学难点|上机实践|上机要求|实践要求|"
    r"实验环境|实验要求|上机环境|教学方式|授课方式|教学形式|教学模式|课程任务|课程定位|"
    r"课程要求|教学要求|学习要求|考核要求|作业要求|出勤要求|考试要求|成绩要求|"
    r"评分标准|考核标准|评分规则|成绩评定|毕业要求|教学目标|"
    r"教学计划|课程计划|教学安排|作业安排|考试安排|"
    r"要求.{0,10}(?:掌握|理解|了解|熟悉|熟练|具备|能够|完成|达到)|"
    r"课程.{0,6}(?:要求|目标|安排|计划|环境|大纲)|"
    r"教学目的|课程目的|培养目标|课程目标|教学大纲|"
    r"考核方式|考核比例|成绩构成|平时成绩|期末(?:成绩)?占比|学分|学时|"
    r"教材(?:名称|版本|信息|目录)|课程目录|课程教材|参考教材|参考书目|出版社|书号|ISBN|主编|版次|"
    r"学院|学校|教务处|"
    r"本课程.{0,12}(?:属于|主要|内容|介绍|简介|概述|主题|联系|主讲|教师|名称|性质|目标|目的|安排|考核)|"
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\b1[3-9]\d{9}\b|"
    r"封面|目录|致谢|自我介绍|about\s*me",
    re.I,
)
ADMIN_QUESTION_PATTERN = ADMIN_META_PATTERN
ADMIN_CONCEPT_PATTERN = ADMIN_META_PATTERN
ADMIN_CONTENT_PATTERN = ADMIN_META_PATTERN
GENERIC_GOAL_PATTERN = re.compile(
    r"^学完这一(?:节|关)，能说清「.+」的要点。?$"
)
GENERIC_SUMMARY_PATTERN = re.compile(
    r"^本关小结：[^。]{1,40}。(?:建议回到原文对应页再核对一遍。?)?$"
)
OUTLINE_LINE_PATTERN = re.compile(
    r"^(?:第\s*[0-9一二三四五六七八九十百]+\s*[章节讲]|chapter\s*\d+|lecture\s*\d+|part\s*\d+)",
    re.I,
)
PROMPT_LIKE_PATTERN = re.compile(
    r"prompt\s*\d*\s*[:：]|提示词|我想为这个课堂|我想为这门课|"
    r"给我一个你的实施计划|根据这些信息搭建|你根据这些信息.{0,20}(?:搭建|设计)|"
    r"帮我(?:搭建|设计|做一个).{0,12}(?:课程|课堂|问答|系统|机器人)",
    re.I,
)
PLACEHOLDER_TEXTS = {
    "（这一节的内容见原资料）",
    "本关暂无考试知识点",
}
GENERIC_STUDY_PATTERNS = (
    re.compile(r"本关的主题是"),
    re.compile(r"本关内容围绕|本关围绕"),
    re.compile(r"学习主题\s*[:：]"),
    re.compile(r"学习方式\s*[:：]"),
    re.compile(r"本关以.{0,20}为主题"),
    re.compile(r"初步认识.{0,20}(?:主题|学习对象)"),
)
ADMIN_STRONG_PATTERN = re.compile(
    r"主讲人|主讲教师|授课教师|任课教师|教师姓名|老师姓名|联系方式|联系渠道|联系信息|课程联系|"
    r"(?:本|该|这)(?:门)?课程|"
    r"课程名称|英文名称|英文名|课程主题|课程归属|课程代码|课程编号|开课学院|开课单位|"
    r"教学环境|学习重点|教学重点|学习难点|教学难点|上机实践|上机要求|实践要求|"
    r"实验环境|实验要求|上机环境|教学方式|授课方式|教学形式|教学模式|课程任务|课程定位|"
    r"课程要求|教学要求|学习要求|考核要求|作业要求|出勤要求|考试要求|成绩要求|"
    r"评分标准|考核标准|评分规则|成绩评定|毕业要求|教学目标|"
    r"教学计划|课程计划|教学安排|作业安排|考试安排|"
    r"要求.{0,10}(?:掌握|理解|了解|熟悉|熟练|具备|能够|完成|达到)|"
    r"课程.{0,6}(?:要求|目标|安排|计划|环境|大纲)|"
    r"教学目的|课程目的|培养目标|课程目标|教学大纲|"
    r"学院开设|学校开设|教务处|QQ\s*群|群号|考核方式|考核比例|成绩构成|平时成绩|学分|学时|"
    r"教材(?:名称|版本|信息|目录)|课程目录|课程教材|参考教材|参考书目|出版社|书号|ISBN|主编|版次|"
    r"本课程.{0,12}(?:主题|联系|主讲|教师|名称|介绍|简介|概述|性质|安排|考核)|"
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\b1[3-9]\d{9}\b",
    re.I,
)


def is_admin_question_text(text: str) -> bool:
    return bool(ADMIN_QUESTION_PATTERN.search(text or ""))


def is_admin_content_text(text: str) -> bool:
    """生成的目标/讲义/小结也做同一套课程管理信息审查。"""
    return bool(ADMIN_CONTENT_PATTERN.search(text or ""))


def is_admin_dominant_text(text: str) -> bool:
    """判断一段资料是否主要讲课程管理信息（用于过滤整段资料型概念）。"""
    value = text or ""
    hits = ADMIN_STRONG_PATTERN.findall(value)
    if len(hits) >= 2:
        return True
    return len(hits) == 1 and len(value) <= 140


def is_generic_goal_text(text: str) -> bool:
    """规则降级生成的“学完这一节，能说清……”目标卡没有学科信息，不再展示。"""
    return bool(GENERIC_GOAL_PATTERN.match((text or "").strip()))


def is_outline_only_text(text: str) -> bool:
    """判断一段内容是否只是章节目录（没有具体知识点讲解）。"""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if len(lines) < 3:
        return False
    chapter_lines = [line for line in lines if OUTLINE_LINE_PATTERN.match(line)]
    return len(chapter_lines) >= 2 and len(chapter_lines) / len(lines) >= 0.5


def is_prompt_like_text(text: str) -> bool:
    """Prompt/提示词/“帮我搭建课堂问答机器人”等指令性文本不是学科知识。"""
    return bool(PROMPT_LIKE_PATTERN.search(text or ""))


def is_low_information_text(text: str) -> bool:
    """目录清单、提示词、模板化小结/占位文案等无具体学科信息的内容。"""
    value = (text or "").strip()
    if not value:
        return False
    if value in PLACEHOLDER_TEXTS:
        return True
    if GENERIC_SUMMARY_PATTERN.match(value):
        return True
    if OUTLINE_LINE_PATTERN.match(value) and len(value) <= 30:
        return True
    if sum(1 for pattern in GENERIC_STUDY_PATTERNS if pattern.search(value)) >= 2:
        return True
    if re.match(r"^学习.{0,30}时", value):
        return True
    return is_outline_only_text(value) or is_prompt_like_text(value)


def is_blocked_question(item: dict) -> bool:
    """题目不能涉及课程管理/要求信息，也不能只是目录、提示词或元信息。"""
    if is_admin_question(item):
        return True
    parts = [str(item.get("stem") or "")]
    parts.extend(
        str(option.get("text") or "")
        for option in (item.get("options") or [])
        if isinstance(option, dict)
    )
    return any(is_low_information_text(part) for part in parts if part)


def strip_admin_lines(text: str) -> str:
    """规则降级讲义里去掉主讲人、联系方式、教材版本等管理信息行。"""
    kept = [
        line.strip()
        for line in (text or "").splitlines()
        if line.strip() and not is_admin_content_text(line)
    ]
    return "\n".join(kept)


def _compact(text: str) -> str:
    return re.sub(r"[\s·:：,，。.、\-—_（）()《》]+", "", str(text or "")).lower()


_NAME_TRIM = re.compile(
    r"^[\s;,，。、:：\-—_()（）【】\[\]{}<>《》\"'“”‘’]+|"
    r"[\s;,，。、:：\-—_()（）【】\[\]{}<>《》\"'“”‘’]+$"
)
_ASM_STATEMENT = re.compile(
    r"^(?:MOV|ADD|SUB|PUSH|POP|CALL|JMP|JZ|JNZ|CMP|TEST|XOR|AND|OR|NOT|SHL|SHR|ROL|ROR|SAR|"
    r"LEA|INT|RET|INC|DEC|DB|DW|DD|ASSUME|SEGMENT|ENDS|PROC|ENDP)\b",
    re.I,
)


def clean_concept_name(name: str) -> str:
    """去掉知识点名首尾标点、分号与多余空白。"""
    value = _NAME_TRIM.sub("", str(name or ""))
    return re.sub(r"\s+", " ", value).strip()[:40]


def is_valid_concept_name(name: str, subject: str | None = None) -> bool:
    """关卡/知识点名称审查：只接受学科知识点名称。"""
    value = clean_concept_name(name)
    if not (1 <= len(value) <= 30) or not re.search(r"[\u4e00-\u9fff]", value):
        return False
    if (
        is_admin_concept_name(value)
        or is_low_information_text(value)
        or is_generic_goal_text(value)
    ):
        return False
    if subject and _compact(value) == _compact(subject):
        return False
    if re.match(r"^(?:第\s*\d+\s*[章节讲页]|chapter\s*\d+|slide\s*\d+|page\s*\d+)", value, re.I):
        return False
    if re.match(r"^(?:例|例题|习题|练习|作业|课件|幻灯片)", value):
        return False
    if re.search(r"(?:示例|例题|例子|案例|习题|练习)", value):
        return False
    if re.match(r"^(?:理解|掌握|了解|认识|学习|初识|熟悉|能够|学会|说明)", value):
        return False
    if re.search(r"(?:^|[^\d])\d{2}$", value):
        return False
    if re.search(r"[;；,，]", value) or _ASM_STATEMENT.match(value):
        return False
    return True


def is_admin_question(item: dict) -> bool:
    parts = [str(item.get("stem") or "")]
    parts.extend(
        str(option.get("text") or "")
        for option in (item.get("options") or [])
        if isinstance(option, dict)
    )
    return is_admin_question_text(" ".join(parts))


def is_admin_concept_name(name: str) -> bool:
    return bool(ADMIN_CONCEPT_PATTERN.search(name or ""))
SOLVER_SYSTEM = "你是解题者。只看题面和选项，输出 JSON：{\"answer\":\"正确选项 id\"}。"
STAGE_SYSTEM = (
    "你是课程讲义编写助手。只根据给定证据为这一关写学习目标、讲义、引导例题和小结，只输出 JSON："
    '{"goal":"学习目标","lecture":"可以直接教学的讲义正文","example":"一道由证据支持的引导例题与思路","summary":"本关小结",'
    '"citations":[{"evidence_id":1,"quote":"从对应证据里逐字摘录的一句"}]}。'
    "讲义要条理清楚、适合初学者，尽量给出一个由证据支持的具体例子或应用；"
    "只能使用给定证据，不得补充常识或编造结论；"
    "学习目标只能写学科能力目标；不要写课程主题、教师/主讲人、学院/学校、QQ群、联系方式/联系渠道、"
    "课程中英文名、教材出处、课程安排、考核方式、教学目的、课程要求/考核要求/学习要求/评分标准、"
    "教学环境/学习重点/上机实践/实验要求/授课方式/教学安排等课程管理信息；"
    "不要只罗列课程章节目录或教材目录，不要输出 Prompt/提示词/AI 指令等非学科内容；"
    "如果证据只有这些信息，就写“本关暂无考试知识点”；"
    "citations 至少一条，quote 必须与对应证据原文一致；不要输出页码或虚构引用。"
)
CONCEPT_SYSTEM = (
    "你是课程设计助手。根据给出的章节与摘要整理知识点，只输出 JSON："
    '{"concepts":[{"name":"规范名称","aliases":["别名"],"prereq":["前置知识点名称"],'
    '"source_names":["来源章节名"]}]}。'
    "知识点名称必须是学科知识点的规范名称（2-20字），例如“寻址方式”“数据段”“分支程序设计”；"
    "不能使用文件名、幻灯片编号、章节编号、例题/习题编号、汇编指令语句、英文人名、课程名或课程管理信息；"
    "如果章节标题是例题、习题或示例，请提取它实际考查的知识点名称，或合并到相关知识点；"
    "去掉编号、标点、上下册/第几部分等后缀；不要出现“理解/掌握/了解/初识”等目标句式；"
    "每个名称必须唯一；source_names 只能使用给定章节名；按由浅入深排序；可以合并同义章节，但不要编造章节。"
    "不要提取教师/主讲人、学院/学校、课程中英文名、课程主题、QQ群/群号、联系方式/联系渠道、"
    "教材版本/教材信息/出版社/书号、课程安排、考核方式、学分学时、教学目的、课程介绍/课程归属、"
    "课程要求/考核要求/学习要求/评分标准/毕业要求/课程目标、教学环境/学习重点/上机实践/实验要求、"
    "封面目录等课程管理与要求信息；不要提取纯目录、Prompt/提示词/AI 指令等非学科内容；"
    "只提取可考查的学科知识概念。"
)


def generate_concepts(
    sections: list[dict],
    max_concepts: int = 12,
    subject: str | None = None,
) -> list[dict] | None:
    """用模型把章节/标题整理成概念图；失败或无 key 返回 None（由调用方降级）。"""
    if not llm.enabled() or not sections:
        return None
    listing = "\n".join(
        f"- {s['name']}：{str(s.get('body') or '')[:120]}" for s in sections[:20]
    )
    data = llm.chat_json(CONCEPT_SYSTEM, f"章节列表：\n{listing}")
    items = data.get("concepts") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    known = {s["name"]: s for s in sections}
    out: list[dict] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        name = clean_concept_name(str(item.get("name") or ""))
        sources = [s for s in (item.get("source_names") or []) if s in known]
        if (
            not name
            or not sources
            or name in seen
            or not is_valid_concept_name(name, subject)
        ):
            continue
        source_bodies = [
            str(known[source].get("body") or "") for source in sources
        ]
        if source_bodies and all(
            is_admin_dominant_text(body) or is_low_information_text(body)
            for body in source_bodies
        ):
            continue
        seen.add(name)
        out.append(
            {
                "name": name,
                "aliases": [str(a) for a in (item.get("aliases") or [])][:4],
                "prereq": [str(p) for p in (item.get("prereq") or [])][:4],
                "source_names": sources,
            }
        )
        if len(out) >= max_concepts:
            break
    return out or None


def _question_prompt(
    concept_name: str, evidence: list[str], count: int, dimensions: list[str] | None = None
) -> str:
    joined = "\n".join(evidence)[:1600]
    dims = "、".join(dimensions or DIMENSIONS)
    return (
        f"知识点：{concept_name}\n可选能力维度：{dims}（dimension 必须从中选一个）\n"
        f"证据：\n{joined}\n请出 {count} 道题。"
    )


def _repair_question(item: dict) -> dict | None:
    """反事实修复的一小步：修补可由规则确定的缺陷，再交给校验。"""
    if not isinstance(item, dict):
        return None
    repairs: list[str] = []
    stem = str(item.get("stem") or "").strip()
    if not stem:
        return None
    options = item.get("options") or []
    if not isinstance(options, list):
        return None
    cleaned = []
    seen_ids = set()
    correct_seen = False
    for raw in options:
        if not isinstance(raw, dict):
            continue
        oid = str(raw.get("id") or "").strip()
        text = str(raw.get("text") or "").strip()
        if not oid or not text or oid in seen_ids:
            continue
        seen_ids.add(oid)
        is_correct = bool(raw.get("correct"))
        if is_correct and correct_seen:
            is_correct = False  # 多余的正确项降级为干扰项
            repairs.append("duplicate_correct_downgraded")
        if is_correct:
            correct_seen = True
        entry = {"id": oid, "text": text, "correct": is_correct}
        if not is_correct:
            cause = str(raw.get("error_cause") or "").strip()
            if not cause:
                repairs.append("missing_error_cause_filled")
            entry["error_cause"] = cause or "misconception"
            remedy_title = str(raw.get("remedy_title") or "").strip()
            remedy = str(raw.get("remedy") or "").strip()
            if remedy_title:
                entry["remedy_title"] = remedy_title
            if remedy:
                entry["remedy"] = remedy
        cleaned.append(entry)
    if len(cleaned) < 2 or not correct_seen:
        return None
    dimension = str(item.get("dimension") or "概念辨析")
    if dimension not in DIMENSIONS:
        dimension = "概念辨析"
        repairs.append("dimension_defaulted")
    try:
        difficulty = float(item.get("difficulty_prior") or 2)
    except Exception:  # noqa: BLE001
        difficulty = 2
    hints = item.get("hints") if isinstance(item.get("hints"), dict) else {}
    return {
        "stem": stem,
        "options": cleaned,
        "dimension": dimension,
        "difficulty_prior": max(1.0, min(5.0, difficulty)),
        "hints": hints,
        "source_quote": str(item.get("source_quote") or "").strip(),
        "_repairs": repairs,
    }


def parse_questions(data) -> list[dict]:
    items = data.get("questions") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    out = []
    for raw in items:
        fixed = _repair_question(raw)
        if fixed:
            out.append(fixed)
    return out


def _split_source_sentences(text: str) -> list[str]:
    return [
        part.strip()
        for part in re.split(r"(?<=[。！？!?；;])|\n+", text or "")
        if part.strip()
    ]


def _pick_blank_term(sentence: str, concept_name: str, keywords: list[str]) -> str | None:
    # A video-derived title can be the entire OCR sentence. Keep surrounding
    # text in every cloze question so it can actually be answered from context.
    if 2 <= len(concept_name) <= 12 and concept_name in sentence and len(sentence) - len(concept_name) >= 4:
        return concept_name
    for keyword in sorted(keywords, key=len, reverse=True):
        value = str(keyword or "").strip()
        if 2 <= len(value) <= 12 and value in sentence and len(sentence) - len(value) >= 4 and re.fullmatch(r"[\w]+", value):
            return value
    return None


def generate_rule_questions(
    concept_name: str,
    evidence: list[dict],
    count: int = 2,
    *,
    other_concepts: list[str] | None = None,
    keywords: list[str] | None = None,
) -> list[dict]:
    """无模型时的原文完形题：只挖空证据原句，答案、引用与干扰项都可追溯。"""
    if count <= 0 or is_admin_concept_name(concept_name) or is_low_information_text(concept_name):
        return []
    source_terms = [str(word) for word in (keywords or []) if str(word).strip()]
    candidates: list[tuple[str, dict, str]] = []
    for row in evidence:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "")
        if is_admin_content_text(text) or is_low_information_text(text):
            continue
        for sentence in _split_source_sentences(text):
            if not (8 <= len(sentence) <= 240):
                continue
            if is_admin_content_text(sentence) or is_low_information_text(sentence):
                continue
            target = _pick_blank_term(sentence, concept_name, source_terms)
            if target is None:
                runs = sorted(re.findall(r"[\u4e00-\u9fff]{2,}", sentence), key=len, reverse=True)
                if runs:
                    target = runs[0][:8]
            if target is None or len(sentence) - len(target) < 4:
                continue
            candidates.append((sentence, row, target))
    if not candidates:
        return []

    distractor_pool: list[str] = []
    for name in other_concepts or []:
        value = str(name or "").strip()
        if (
            value
            and value != concept_name
            and value not in distractor_pool
            and not is_admin_concept_name(value)
            and not is_low_information_text(value)
        ):
            distractor_pool.append(value)
    for word in source_terms:
        value = str(word or "").strip()
        if (
            2 <= len(value) <= 12
            and value != concept_name
            and value not in distractor_pool
            and not is_admin_concept_name(value)
            and not is_low_information_text(value)
        ):
            distractor_pool.append(value)

    out: list[dict] = []
    seen_stems: set[str] = set()
    for sentence, row, target in candidates:
        stem = "根据资料，填入空缺处最合适的是？\n\n" + sentence.replace(target, "____", 1)
        if stem in seen_stems:
            continue
        distractors = [
            value
            for value in distractor_pool
            if value != target and value not in target and target not in value and value not in sentence
        ][:3]
        if not distractors:
            continue
        entries = [
            {
                "id": "a",
                "text": target,
                "correct": True,
            }
        ]
        for index, text in enumerate(distractors, start=1):
            entries.append(
                {
                    "id": chr(ord("a") + index),
                    "text": text,
                    "correct": False,
                    "error_cause": "confuse_concept",
                    "remedy_title": "回到原文核对",
                    "remedy": "回到引用的原文句，看看上下文如何说明这个空缺处。",
                }
            )
        # 正确项轮换位置，避免规则题答案总在 a。
        shift = len(out) % len(entries)
        entries = entries[-shift:] + entries[:-shift] if shift else entries
        seen_stems.add(stem)
        citation = {
            "evidence_id": row.get("evidence_id"),
            "page": row.get("page"),
            "bbox": row.get("bbox"),
            "locator": row.get("locator") or {},
            "quote": sentence,
        }
        out.append(
            {
                "stem": stem,
                "options": entries,
                "dimension": "概念辨析",
                "difficulty_prior": 1.5,
                "hints": {
                    "1": f"回忆资料中与「{concept_name}」相关的原句。",
                    "2": ["先看空缺前后的关键词。", "再对照本关讲义中的原句。"],
                    "3": f"资料原句是：「{sentence}」",
                },
                "source_quote": sentence,
                "citations": [citation],
                "repair_log": [{"result": "rule_question", "source": "evidence"}],
                "authored_by": "rules",
            }
        )
        if len(out) >= count:
            break
    return out


def _solver_answer(question: dict, perspective: str = "standard") -> str | None:
    """盲审：只看题面与选项独立作答；模型不可用时返回 None。"""
    answer = next((o["id"] for o in question["options"] if o.get("correct")), None)
    if answer is None:
        return None
    options = "\n".join(f"{o['id']}. {o['text']}" for o in question["options"])
    system = SOLVER_SYSTEM
    if perspective == "adversarial":
        system = (
            "你是独立的反例解题者。先检查题目是否歧义、是否有多个可成立选项，再独立作答。"
            '只输出 JSON：{"answer":"正确选项 id","ambiguous":false}。'
        )
    data = llm.chat_json(
        system,
        f"题目：{question['stem']}\n选项：\n{options}",
    )
    if not isinstance(data, dict) or not data.get("answer"):
        return None
    return str(data["answer"]).strip().lower()


def _solver_agrees(question: dict) -> bool:
    answer = next(o["id"] for o in question["options"] if o["correct"])
    solver = _solver_answer(question)
    if solver is None:
        return True
    return solver == str(answer).lower()


def _run_conflict_debate(
    db, q: dict, course_id: int, concept_code: str, solver_answer: str | None = None
) -> dict | None:
    """盲审与出题冲突时，触发规则裁判辩论（含 swap 双向）。"""
    from . import debate

    try:
        temp = Question(
            course_id=course_id,
            code="tmp",
            concept_code=concept_code,
            stem=q["stem"],
            options=q["options"],
            answer_key=next(o["id"] for o in q["options"] if o["correct"]),
            dimension=q["dimension"],
            difficulty_prior=q["difficulty_prior"],
        )
        verdict = debate.run(db, temp, solver_answer=solver_answer)["verdict"]
        return {
            "decision": verdict.get("decision"),
            "swap_consistent": verdict.get("swap_consistent"),
            "defects": [d.get("type") for d in verdict.get("defects", [])],
            "pass": verdict.get("decision") == "pass",
            "reason": verdict.get("reason"),
        }
    except Exception:  # noqa: BLE001
        return None


def _stage_prompt(concept_name: str, evidence: list[dict]) -> str:
    lines = []
    for item in evidence[:14]:
        locator = item.get("locator") or {}
        label = f"第{item.get('page')}页" if item.get("page") else "文档/网页"
        if locator.get("kind") in {"video_frame", "video_cue"}:
            label = f"视频 {locator.get('t_start', 0) / 1000:.2f} 秒"
            if locator.get("derived"):
                label += "（算法解析；保留验证条件与估算误差）"
        lines.append(f"[{item.get('evidence_id')}] {label}：{str(item.get('text') or '')[:420]}")
    return f"知识点：{concept_name}\n证据：\n" + "\n".join(lines)


def generate_stage_content(concept_name: str, evidence: list[dict]) -> dict | None:
    """用模型编撰关卡目标/讲义/小结；引用必须能逐字命中证据，否则整体降级。"""
    if (
        not llm.enabled()
        or not evidence
        or is_admin_concept_name(concept_name)
        or is_low_information_text(concept_name)
    ):
        return None
    data = llm.chat_json(
        STAGE_SYSTEM,
        _stage_prompt(concept_name, evidence),
        timeout=50.0,
    )
    if not isinstance(data, dict):
        return None
    goal = str(data.get("goal") or "").strip()
    lecture = str(data.get("lecture") or "").strip()
    example = str(data.get("example") or "").strip()
    summary = str(data.get("summary") or "").strip()
    if not lecture or not summary:
        return None
    if any(
        is_admin_content_text(text) or is_low_information_text(text)
        for text in (goal, lecture, example, summary)
        if text
    ):
        # 生成后审查：课程管理信息、目录清单、提示词等不得进入关卡卡片。
        return None
    if not goal:
        goal = f"学完这一关，能说清「{concept_name}」的要点。"
    by_id = {}
    for item in evidence:
        try:
            by_id[int(item.get("evidence_id"))] = item
        except (TypeError, ValueError):
            continue
    citations = []
    seen_ids: set[int] = set()
    for raw in data.get("citations") or []:
        if not isinstance(raw, dict):
            continue
        try:
            evidence_id = int(raw.get("evidence_id"))
        except (TypeError, ValueError):
            continue
        quote = str(raw.get("quote") or "").strip()
        item = by_id.get(evidence_id)
        if item is None or evidence_id in seen_ids or not quote:
            continue
        if not quote_hit(quote, [str(item.get("text") or "")]):
            continue
        seen_ids.add(evidence_id)
        citations.append(
            {
                "evidence_id": evidence_id,
                "page": item.get("page"),
                "bbox": item.get("bbox"),
                "locator": item.get("locator") or {},
                "quote": quote,
            }
        )
        if len(citations) >= 4:
            break
    if not citations:
        return None
    return {
        "goal": goal,
        "lecture": lecture,
        "example": example,
        "summary": summary,
        "citations": citations,
    }


def apply_stage_content(db, stage: Stage, content: dict) -> bool:
    """替换 goal/lecture/summary，并在缺少时补一张引导例题卡。"""
    cards = (
        db.query(Card)
        .filter_by(course_id=stage.course_id, stage_id=stage.id)
        .order_by(Card.order_index)
        .all()
    )
    by_type = {card.type: card for card in cards}
    changed = False
    for card_type in ("goal", "lecture", "summary"):
        card = by_type.get(card_type)
        text = content.get(card_type)
        if not card or not text:
            continue
        payload = dict(card.payload or {})
        payload["text"] = text
        payload["authored_by"] = "llm"
        if card_type == "lecture":
            payload["citations"] = content.get("citations") or []
        card.payload = payload
        changed = True
    example = str(content.get("example") or "").strip()
    if example and "example" not in by_type:
        lecture = by_type.get("lecture")
        summary = by_type.get("summary")
        questions = [c for c in cards if c.type == "question"]
        candidates = []
        if lecture:
            candidates.append(lecture.order_index + 1)
        if questions:
            candidates.append(min(c.order_index for c in questions))
        if summary:
            candidates.append(summary.order_index)
        insert_at = min(candidates) if candidates else len(cards)
        db.query(Card).filter(
            Card.course_id == stage.course_id,
            Card.order_index >= insert_at,
        ).update({Card.order_index: Card.order_index + 1}, synchronize_session=False)
        code = ""
        if lecture:
            code = str((lecture.payload or {}).get("concept") or "")
        if not code:
            concept = db.get(Concept, stage.concept_id)
            code = concept.code if concept else ""
        db.add(
            Card(
                course_id=stage.course_id,
                stage_id=stage.id,
                order_index=insert_at,
                type="example",
                payload={
                    "text": example,
                    "concept": code,
                    "citations": content.get("citations") or [],
                    "authored_by": "llm",
                },
            )
        )
        changed = True
    elif example and by_type.get("example"):
        card = by_type["example"]
        payload = dict(card.payload or {})
        payload["text"] = example
        payload["citations"] = content.get("citations") or []
        payload["authored_by"] = "llm"
        card.payload = payload
        changed = True
    return changed


def author_stage(
    db,
    course: Course,
    stage: Stage,
    concept: Concept,
    evidence: list[dict],
    question_count: int = 2,
    *,
    allow_questions: bool = True,
    allow_content: bool = True,
) -> dict:
    """编撰一个关卡：资料优先模式下只用规则题，增强模式下 LLM 输出仍走同一套校验。"""
    result = {"authored": False, "questions": 0}
    if (
        not evidence
        or is_admin_concept_name(concept.name)
        or is_low_information_text(concept.name)
    ):
        return result
    source_mode = getattr(course, "learning_mode", "source") != "assist"
    if allow_content and llm.enabled() and not source_mode:
        content = generate_stage_content(concept.name, evidence)
        if content and apply_stage_content(db, stage, content):
            result["authored"] = True
    if allow_questions:
        existing = (
            db.query(Question)
            .filter_by(course_id=course.id, concept_code=concept.code)
            .first()
        )
        if existing is None:
            other_concepts = [
                row.name
                for row in db.query(Concept)
                .filter(Concept.course_id == course.id, Concept.code != concept.code)
                .all()
            ]
            if llm.enabled() and not source_mode:
                questions = generate_questions(
                    concept.name,
                    evidence,
                    question_count,
                    db=db,
                    course_id=course.id,
                    concept_code=concept.code,
                )
            else:
                questions = []
            if not questions:
                questions = generate_rule_questions(
                    concept.name,
                    evidence,
                    question_count,
                    other_concepts=other_concepts,
                    keywords=list(concept.keywords or []),
                )
            result["questions"] = add_questions_to_stage(
                db, course, stage, concept, questions
            )
            if questions:
                result["rule_questions"] = all(
                    str(item.get("authored_by") or "") == "rules" for item in questions
                )
    return result


def generate_questions(
    concept_name: str,
    evidence,
    count: int,
    db=None,
    course_id: int | None = None,
    concept_code: str | None = None,
    dimensions: list[str] | None = None,
    run_solver: bool = True,
) -> list[dict]:
    """evidence 是带 evidence_id/page/bbox/locator 的字典列表。

    流程：模型出题 → 反事实修复门（规则找缺陷→最小补丁→重跑全部检查）。
    """
    if (
        not llm.enabled()
        or not evidence
        or is_admin_concept_name(concept_name)
        or is_low_information_text(concept_name)
    ):
        return []
    if dimensions is None and db is not None and course_id is not None:
        course = db.get(Course, course_id)
        if course is not None:
            from .catalog import course_dimensions

            dimensions = course_dimensions(db, course)
    texts = []
    for e in evidence:
        texts.append(e.get("text", "") if isinstance(e, dict) else str(e))
    data = llm.chat_json(
        QUESTION_SYSTEM,
        _question_prompt(concept_name, texts, count, dimensions),
    )
    items = data.get("questions") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    accepted = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        if is_blocked_question(raw):
            continue
        state: dict = {"solver_answer": None, "debate": None}

        def solver_fn(question: dict) -> bool:
            answer = _solver_answer(question)
            state["solver_answer"] = answer
            if answer is None:
                return True
            correct = next(o["id"] for o in question["options"] if o.get("correct"))
            return answer == str(correct).lower()

        debate_fn = None
        if db is not None and course_id is not None:
            def debate_fn(question: dict) -> dict | None:
                info = _run_conflict_debate(
                    db,
                    question,
                    course_id,
                    concept_code or "",
                    state["solver_answer"],
                )
                state["debate"] = info
                return info
        evidence_payload = evidence if isinstance(evidence[0], dict) else [
            {"evidence_id": None, "text": str(e), "page": None, "bbox": None}
            for e in evidence
        ]
        result = verify.counterfactual_repair(
            raw,
            evidence_payload,
            solver=solver_fn if run_solver else None,
            debate=debate_fn,
            max_rounds=2,
            dimensions=dimensions,
        )
        if not result["accepted"]:
            continue
        q = result["question"]
        if is_blocked_question(q):
            continue
        q.setdefault("dimension", "概念辨析")
        q.setdefault("difficulty_prior", 2.0)
        q.setdefault("hints", {})
        q["repair_log"] = list(result["log"])
        if state["debate"]:
            q["repair_log"].append({"debate": state["debate"]})
        accepted.append(q)
        if len(accepted) >= count:
            break
    return accepted


def add_questions_to_stage(
    db, course: Course, stage: Stage, concept: Concept, questions: list[dict]
) -> int:
    if not questions:
        return 0
    db.flush()
    db.expire_all()
    summary = (
        db.query(Card)
        .filter_by(course_id=course.id, stage_id=stage.id, type="summary")
        .order_by(Card.order_index.desc())
        .first()
    )
    if not summary:
        return 0
    base = summary.order_index
    db.query(Card).filter(
        Card.course_id == course.id, Card.order_index >= base
    ).update(
        {Card.order_index: Card.order_index + len(questions)},
        synchronize_session=False,
    )
    db.expire_all()
    added = 0
    for i, q in enumerate(questions):
        code = f"gen_{concept.code}_{i + 1}"
        answer_key = next(o["id"] for o in q["options"] if o["correct"])
        db.add(
            Question(
                course_id=course.id,
                code=code,
                concept_code=concept.code,
                stem=q["stem"],
                options=q["options"],
                answer_key=answer_key,
                dimension=q["dimension"],
                difficulty_prior=q["difficulty_prior"],
                hints={str(k): v for k, v in (q.get("hints") or {}).items()},
                citations=q.get("citations") or [],
                repair_log=q.get("repair_log") or [],
            )
        )
        db.add(
            Card(
                course_id=course.id,
                stage_id=stage.id,
                order_index=base + added,
                type="question",
                payload={
                    "question_code": code,
                    "concept": concept.code,
                    "authored_by": str(q.get("authored_by") or "llm"),
                },
            )
        )
        added += 1
    return added
