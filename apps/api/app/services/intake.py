# -*- coding: utf-8 -*-
"""用户输入的文字 → 结构化课程配置。

规则优先（离线可用），模型只补规则没识别出的字段；仍缺的字段给默认值并写明。
支持多轮澄清：逐轮提取，后说的明确字段覆盖前面的；规则已识别的字段不被模型覆盖。
"""
import re

from . import llm

GOALS = ["期末备考", "考研", "补基础", "就业"]
MODES = ["fast", "steady", "deep"]
FIELDS = ["subject", "goal_type", "mode", "deadline_days", "daily_minutes"]

_CN = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
    "半": 0.5,
}

_EN_NUM = {
    "a": 1.0,
    "an": 1.0,
    "one": 1.0,
    "two": 2.0,
    "three": 3.0,
    "four": 4.0,
    "five": 5.0,
    "six": 6.0,
    "seven": 7.0,
    "eight": 8.0,
    "nine": 9.0,
    "ten": 10.0,
    "eleven": 11.0,
    "twelve": 12.0,
    "half": 0.5,
}

_SUBJECT_ALIASES = {
    "高数": "高等数学",
    "线代": "线性代数",
    "概率": "概率论",
    "数构": "数据结构",
    "计网": "计算机网络",
    "大物": "大学物理",
    "汇编": "汇编语言",
}

_EN_SUBJECT_ALIASES = {
    "linear algebra": "线性代数",
    "probability theory": "概率论",
    "probability": "概率论",
    "data structures": "数据结构",
    "data structure": "数据结构",
    "operating systems": "操作系统",
    "operating system": "操作系统",
    "computer networks": "计算机网络",
    "computer network": "计算机网络",
    "discrete mathematics": "离散数学",
    "calculus": "微积分",
    "assembly language": "汇编语言",
}


def _cn_number(text: str) -> float | None:
    text = text.strip().replace("个", "")
    if not text:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    if text == "半":
        return 0.5
    if text.endswith("半") and len(text) > 1:
        base = _cn_number(text[:-1])
        if base is not None:
            return base + 0.5
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN.get(left, 1) if left else 1
        ones = _CN.get(right, 0) if right else 0
        return float(tens * 10 + ones)
    if len(text) == 1 and text in _CN:
        return float(_CN[text])
    return None


def _en_number(text: str) -> float | None:
    text = text.strip().lower()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    return _EN_NUM.get(text)


def _find_deadline(text: str) -> int | None:
    # 先把“30 minutes a day / 1.5h/day”这类每日时长从期限文本里去掉，
    # 否则其中的 “a day” 会被误认为“1 天期限”。
    deadline_text = re.sub(
        r"(?:minutes?|mins?|hours?|hrs?|m|h)\s*(?:a|per|each|every|/)\s*(?:day|d|天)",
        " ",
        text,
        flags=re.I,
    )
    deadline_text = re.sub(
        r"\b(?:daily|every\s+day|each\s+day|per\s+day)\s*"
        r"(?:study|learn|spend|for|about)?\s*"
        r"\d+(?:\.\d+)?\s*(?:minutes?|mins?|hours?|hrs?|h|m)\b",
        " ",
        deadline_text,
        flags=re.I,
    )
    # 中文“两周半/一个半月/一年半”等，先于简单单位匹配。
    for pattern, unit in [
        (r"([一二两三四五六七八九十]+)\s*个?\s*周\s*半", 7),
        (r"([一二两三四五六七八九十]+)\s*个?\s*月\s*半", 30),
        (r"([一二两三四五六七八九十]+)\s*年\s*半", 365),
    ]:
        match = re.search(pattern, deadline_text)
        if match:
            value = _cn_number(match.group(1))
            if value is not None:
                return int(round((value + 0.5) * unit))

    patterns = [
        (r"(\d+(?:\.\d+)?)\s*个?\s*天", 1),
        (r"(\d+(?:\.\d+)?)\s*个?\s*周", 7),
        (r"(\d+(?:\.\d+)?)\s*个?\s*月", 30),
        (r"(\d+(?:\.\d+)?)\s*年", 365),
        (r"([一二两三四五六七八九十半]+)\s*天", 1),
        (r"([一二两三四五六七八九十半]+)\s*个?\s*周", 7),
        (r"([一二两三四五六七八九十半]+)\s*个?\s*月", 30),
        (r"([一二两三四五六七八九十半]+)\s*年", 365),
        # 英文数字/单位：7 days、2-week、3 months、1 year。
        (r"(\d+(?:\.\d+)?)\s*[- ]?\s*(?:days?|d)\b", 1),
        (r"(\d+(?:\.\d+)?)\s*[- ]?\s*(?:weeks?|wks?)\b", 7),
        (r"(\d+(?:\.\d+)?)\s*[- ]?\s*(?:months?|mos?)\b", 30),
        (r"(\d+(?:\.\d+)?)\s*[- ]?\s*(?:years?|yrs?)\b", 365),
    ]
    candidates: list[tuple[int, float]] = []
    for pattern, unit in patterns:
        match = re.search(pattern, deadline_text, re.I)
        if match:
            value = _cn_number(match.group(1))
            if value is not None and value > 0:
                candidates.append((match.start(), value * unit))

    word_patterns = [
        (r"\b(an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half)\s+days?\b", 1),
        (r"\b(an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half)\s+weeks?\b", 7),
        (r"\b(an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half)\s+months?\b", 30),
        (r"\b(an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half)\s+years?\b", 365),
    ]
    for pattern, unit in word_patterns:
        match = re.search(pattern, deadline_text, re.I)
        if match:
            value = _en_number(match.group(1))
            if value is not None and value > 0:
                candidates.append((match.start(), value * unit))

    if candidates:
        _, value = min(candidates, key=lambda item: item[0])
        return int(round(value))

    if re.search(r"half\s+(?:a|an)\s+month", deadline_text, re.I):
        return 15
    if re.search(r"明天|tomorrow", deadline_text, re.I):
        return 1
    if re.search(
        r"这周|本周|下周|一周内|next\s+week|this\s+week|within\s+a\s+week|in\s+a\s+week",
        deadline_text,
        re.I,
    ):
        return 7
    if re.search(r"下个月|下月|next\s+month", deadline_text, re.I):
        return 30
    return None


def _find_minutes(text: str) -> int | None:
    prefixes = r"(?:每天|每日|每晚|每夜|每个晚上|一天|每天晚上)"
    study = r"(?:学|学习|花|用|看|读|背|写|刷|复习)?"

    # “每天一个半小时 / 每晚两个半小时”。
    half_hours = re.search(
        rf"{prefixes}\s*{study}\s*([一二两三四五六七八九十]+)\s*个?\s*半\s*(?:小时|钟头)",
        text,
    )
    if half_hours:
        value = _cn_number(half_hours.group(1))
        if value is not None and value > 0:
            return int(round((value + 0.5) * 60))

    patterns = [
        (rf"{prefixes}\s*{study}\s*(\d+(?:\.\d+)?)\s*(?:分钟|分|min|mins|minutes?)\b", 1),
        (rf"{prefixes}\s*{study}\s*(\d+(?:\.\d+)?)\s*(?:小时|钟头|h|hr|hrs|hours?)\b", 60),
        (rf"{prefixes}\s*{study}\s*([一二两三四五六七八九十半]+)\s*个?\s*分钟", 1),
        (rf"{prefixes}\s*{study}\s*([一二两三四五六七八九十半]+)\s*个?\s*(?:小时|钟头)", 60),
    ]
    for pattern, unit in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            value = _cn_number(match.group(1))
            if value is not None and value > 0:
                return int(round(value * unit))

    # “30 minutes a day / 1.5h per day / 30min/day / 30 分钟/天”。
    daily = r"(?:per|a|each|every|/)\s*(?:day|d|天)"
    en_patterns = [
        rf"\b(\d+(?:\.\d+)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|half)\s*(minutes?|mins?|m)\s*{daily}",
        rf"\b(\d+(?:\.\d+)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|half)\s*(hours?|hrs?|h)\s*{daily}",
        rf"\b(?:每天|daily|every\s+day|each\s+day|per\s+day)\s*(?:study|learn|spend|for|about)?\s*(\d+(?:\.\d+)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|half)\s*(minutes?|mins?|hours?|hrs?|h)\b",
    ]
    for pattern in en_patterns:
        match = re.search(pattern, text, re.I)
        if match:
            value = _en_number(match.group(1))
            unit_text = match.group(2).lower()
            if value is not None and value > 0:
                unit = 1 if unit_text in {"m", "min", "mins", "minute", "minutes"} else 60
                return int(round(value * unit))

    weekly = re.search(
        r"(?:每周|一周|每星期|每个星期)\s*(?:学|学习|花|用|看|读|背|写|刷|复习)?\s*"
        r"(\d+(?:\.\d+)?|[一二两三四五六七八九十半]+)\s*(分钟|分|min|mins|minutes?|小时|钟头|h|hr|hrs|hours?)\b",
        text,
        re.I,
    )
    if weekly:
        value = _cn_number(weekly.group(1))
        if value is not None and value > 0:
            unit_text = weekly.group(2).lower()
            unit = 60 if unit_text in {"小时", "钟头", "h", "hr", "hrs", "hour", "hours"} else 1
            return int(round(value * unit / 7))

    weekly_en = re.search(
        r"\b(\d+(?:\.\d+)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|half)\s*"
        r"(minutes?|mins?|hours?|hrs?)\s*(?:a|per|each|every)\s*week\b",
        text,
        re.I,
    )
    if weekly_en:
        value = _en_number(weekly_en.group(1))
        if value is not None and value > 0:
            unit = 1 if weekly_en.group(2).lower().startswith("min") else 60
            return int(round(value * unit / 7))

    return None


def _find_goal(text: str) -> str | None:
    groups = [
        ("考研", r"考研|研究生|postgraduate|grad(?:uate)?\s+school|kaoyan"),
        (
            "补基础",
            r"补.{0,8}基础|把.{0,16}基础|零基础|打基础|基础差|基础薄弱|基础不好|从头学|入门|"
            r"from\s+scratch|beginner|basics?|fundamentals?|brush\s+up",
        ),
        (
            "就业",
            r"就业|求职|找工作|面试|实习|employment|job|career|interview|internship",
        ),
        (
            "期末备考",
            r"期末|考试|备考|复习|冲刺|考前|及格|不挂科|测验|期末考|期中|小测|补考|重修|"
            r"finals?|final\s+exam|midterm|exam|test|quiz|review|revise|pass\s+the\s+(?:course|class)",
        ),
    ]
    best: tuple[int, str] | None = None
    for label, pattern in groups:
        match = re.search(pattern, text, re.I)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), label)
    return best[1] if best else None


def _find_mode(text: str) -> str | None:
    groups = [
        (
            "fast",
            r"速成|快速|突击|冲刺|赶时间|来不及|尽快|临时|最短|只求|及格|抱佛脚|速通|"
            r"crash\s+course|intensive|fast\s+track|sprint|asap|in\s+a\s+hurry|shortest|just\s+pass|bare\s+pass|quick",
        ),
        (
            "deep",
            r"厚积|深入|系统学习|系统地学|彻底|全面|扎实|慢慢学|慢慢|多练|细学|精学|透彻|学透|吃透|夯实|打牢|"
            r"系统掌握|深入理解|thorough|in[-\s]?depth|systematic|deep\s+dive|mastery|solid\s+foundation|detailed",
        ),
        (
            "steady",
            r"稳扎稳打|稳扎|正常|适中|按部就班|常规|循序渐进|standard|regular|balanced|normal\s+pace",
        ),
    ]
    best: tuple[int, str] | None = None
    for label, pattern in groups:
        match = re.search(pattern, text, re.I)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), label)
    return best[1] if best else None


_GOAL_PHRASES = [
    "期末备考", "期末考试", "期末冲刺", "期末", "考研", "补基础", "零基础",
    "打基础", "基础差", "就业", "求职", "找工作", "面试", "实习", "备考", "复习",
    "考试", "冲刺", "考前", "及格", "不挂科", "期中", "小测", "补考", "重修",
]
_MODE_PHRASES = [
    "稳扎稳打", "厚积薄发", "速成", "快速", "突击", "赶时间", "来不及", "尽快",
    "临时", "最短", "只求", "深入", "系统学习", "系统地学", "彻底", "全面", "扎实",
    "慢慢学", "多练", "细学", "精学", "透彻", "按部就班", "正常", "适中", "稳扎",
    "循序渐进", "常规", "抱佛脚", "速通",
]
_EN_GOAL_PHRASES = [
    "final exam", "finals", "final", "midterm", "exam", "test", "quiz",
    "review", "revise", "pass the course", "pass the class", "postgraduate",
    "graduate school", "kaoyan", "from scratch", "beginner", "basics",
    "fundamentals", "employment", "career", "interview", "internship",
]
_EN_MODE_PHRASES = [
    "crash course", "fast track", "in a hurry", "deep dive", "solid foundation",
    "normal pace", "intensive", "systematic", "thorough", "in-depth", "shortest",
    "sprint", "asap", "quick", "detailed", "mastery", "standard", "regular",
    "balanced",
]
_EN_FILLER_PHRASES = [
    "i would like to", "i'd like to", "i want to", "i need to", "help me",
    "please", "learn", "learning", "study", "studying", "prepare for",
    "prepare", "review", "revise", "cram for", "cram", "master", "understand",
    "course", "class", "subject", "topic", "material", "content", "the", "a",
    "an", "my", "me", "for", "about",
]
_TIME_PATTERNS = [
    r"\d+(?:\.\d+)?\s*个?\s*(?:天|周|月|年|小时|分钟|min|mins|minutes?|h|hr|hrs|hours?)",
    r"[一二两三四五六七八九十半]+\s*个?\s*(?:天|周|月|年|小时|分钟|分钟|分)",
    r"(?:每天|每日|每晚|每夜|每个晚上|一天|每天晚上|每周|一周|每星期|每个星期|这周|本周|下周|明天|一周内)",
    r"\b(?:an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half)\s*[- ]?\s*(?:days?|weeks?|months?|years?)\b",
    r"\b(?:in|within|for|over|by|after)?\s*\d+(?:\.\d+)?\s*[- ]?\s*(?:days?|weeks?|months?|years?)\b",
    r"\b\d+(?:\.\d+)?\s*[- ]?\s*(?:minutes?|mins?|hours?|hrs?|h|m)\b",
    r"\b(?:daily|every\s+day|each\s+day|per\s+day|a\s+day)\b",
    r"\b(?:this|next|a)\s+week\b",
    r"\b(?:tomorrow|weekend)\b",
]
_FILLER_PHRASES = [
    "请问", "帮我", "帮忙", "我想", "想要", "我要", "准备", "打算", "希望", "麻烦",
    "一下", "一点", "学一下", "自学", "想要学", "想学", "想学习", "要学", "学习",
    "学完", "准备学", "开始学", "把", "将", "的", "这门课", "课程", "内容", "知识",
    "知识点", "资料", "课件", "入门", "补一下", "复习一下", "准备一下", "需要",
]
_GENERIC_SUBJECTS = {
    "考试", "内容", "复习", "准备", "学习", "资料", "安排", "计划", "制定",
    "规划", "课程", "知识点", "任务", "目标", "默认", "就按默认", "按默认",
    "都可以", "随便", "你定", "你决定", "按你说的", "不用改了", "就这样",
    "没问题", "好的", "可以", "行", "ok", "okay", "default", "use defaults",
    "subject", "topic", "course", "exam", "test",
}
_CONFIRMATION = re.compile(
    r"^(?:就?按默认|默认|都可以|随便|你定|你决定|按你说的|不用改了|就这样|没问题|"
    r"好的|可以|行|ok(?:ay)?|default|use\s+defaults?)$",
    re.I,
)


def _clean_subject(raw: str) -> str:
    text = raw or ""
    for pattern in _TIME_PATTERNS:
        text = re.sub(pattern, " ", text, flags=re.I)
    for phrase in sorted(_GOAL_PHRASES + _MODE_PHRASES + _FILLER_PHRASES, key=len, reverse=True):
        text = text.replace(phrase, " ")
    for phrase in sorted(
        _EN_GOAL_PHRASES + _EN_MODE_PHRASES + _EN_FILLER_PHRASES,
        key=len,
        reverse=True,
    ):
        text = re.sub(rf"\b{re.escape(phrase)}\b", " ", text, flags=re.I)
    text = text.strip()
    text = re.sub(r"^(?:补|学|想|要|看|背|刷|听|准备|复习|备考|learn|study)+[:\s]*", "", text, flags=re.I)
    text = re.sub(r"[的了呢吧啊呀嘛]+$", "", text)
    text = re.sub(r"^[的了呢吧啊呀嘛]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(?:的)?基础$", "", text).strip()
    parts = [part for part in re.split(r"[，。！？；;、,.!?：:\n]+", text) if part.strip()]
    for part in parts:
        candidate = part.strip()
        candidate = re.sub(r"[的了呢吧啊呀嘛]+$", "", candidate)
        candidate = re.sub(r"^[的了呢吧啊呀嘛]+", "", candidate).strip()
        if candidate:
            return candidate[:30]
    return ""


def _find_subject(text: str) -> str:
    try:
        from .catalog import list_packs

        for pack in list_packs():
            subject = pack.get("subject", "")
            if subject and subject.lower() in text.lower():
                return subject
    except Exception:  # noqa: BLE001
        pass

    lowered = text.lower()
    for alias, canonical in sorted(
        _EN_SUBJECT_ALIASES.items(), key=lambda item: len(item[0]), reverse=True
    ):
        if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", lowered):
            return canonical
    for alias, canonical in sorted(
        _SUBJECT_ALIASES.items(), key=lambda item: len(item[0]), reverse=True
    ):
        if alias in text:
            return canonical

    if _CONFIRMATION.fullmatch(text.strip()):
        return ""

    patterns = [
        r"(?:想学|想学习|要学|学习|自学|学完|学一下|学点|学|准备学|补一下|补|复习|备考|准备)\s*([A-Za-z0-9\u4e00-\u9fa5·+]{2,24})",
        r"(?:把|将)\s*([A-Za-z0-9\u4e00-\u9fa5·+]{2,24}?)\s*(?:的)?(?:基础|知识点|内容|课程|补|复习|学)",
        r"(?:期末|考研|补基础|就业|备考|复习)\s*([A-Za-z0-9\u4e00-\u9fa5·+]{2,24})",
        r"考(?!试|研|前|点|场)\s*([A-Za-z0-9\u4e00-\u9fa5·+]{2,24}?)(?:的|期末|考试|，|,|。|$)",
        r"([A-Za-z0-9\u4e00-\u9fa5·+]{2,24}?)\s*的?\s*(?:期末|考研|入门|基础|冲刺|复习|考试|怎么学|知识点|课程|内容)",
        r"(?:learn|study|take|prepare\s+for|review|revise|cram(?:\s+for)?|master|understand|practice)\s+([A-Za-z][A-Za-z0-9 +#._-]{1,40})",
        r"(?:for|about)\s+([A-Za-z][A-Za-z0-9 +#._-]{1,40}?)(?:\s+(?:exam|course|class|final|test|interview))?",
        r"([A-Za-z][A-Za-z ]{1,40}?)\s+(?:exam|final|test|course|interview)\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            subject = _clean_subject(match.group(1))
            if (
                len(subject) >= 2
                and subject not in _GENERIC_SUBJECTS
                and subject.lower() not in _GENERIC_SUBJECTS
            ):
                return subject

    first = re.split(r"[，。！？；;、,.!?：:\n]+", text.strip())[0]
    subject = _clean_subject(first)
    if (
        len(subject) >= 2
        and subject not in _GENERIC_SUBJECTS
        and subject.lower() not in _GENERIC_SUBJECTS
    ):
        return subject
    return ""


def _llm_parse(text: str) -> dict:
    system = (
        "你是学习需求解析器。从用户的一句话或多轮对话里提取课程配置，只输出 JSON："
        '{"subject":"科目或主题（不含目标/时间/强度）",'
        '"goal_type":"期末备考|考研|补基础|就业",'
        '"mode":"fast|steady|deep",'
        '"deadline_days":整数,"daily_minutes":整数}。'
        "规则：deadline_days 是总天数（1-60），daily_minutes 是每天分钟数（5-240）；"
        "不确定的字段直接省略，不要编造科目；subject 去掉“期末/考研/每天/速成”等修饰；"
        "多轮对话中用户后来明确纠正的内容优先。"
    )
    data = llm.chat_json(system, text, timeout=20)
    return data if isinstance(data, dict) else {}


def _extract_fields(text: str) -> dict:
    return {
        "subject": _find_subject(text),
        "goal_type": _find_goal(text),
        "mode": _find_mode(text),
        "deadline_days": _find_deadline(text),
        "daily_minutes": _find_minutes(text),
    }


def _merge_fields(base: dict, incoming: dict) -> None:
    for key in FIELDS:
        value = incoming.get(key)
        if value not in (None, ""):
            base[key] = value


def parse(text: str, history: list[str] | None = None, clarify: bool = True) -> dict:
    text = (text or "").strip()
    prior = [item.strip() for item in (history or []) if isinstance(item, str) and item.strip()]
    turns = [*prior, text] if text else prior

    fields = {key: None for key in FIELDS}
    for turn in turns:
        _merge_fields(fields, _extract_fields(turn))

    combined = "\n".join(turns)
    used_model = False
    needs_model = (not fields["subject"]) or (
        len(combined) > 12
        and not (
            fields["goal_type"]
            and fields["mode"]
            and fields["deadline_days"]
            and fields["daily_minutes"]
        )
    )
    if needs_model and llm.enabled():
        data = _llm_parse(combined)
        if data:
            if not fields["subject"] and isinstance(data.get("subject"), str):
                fields["subject"] = _clean_subject(data["subject"])
            if not fields["goal_type"] and data.get("goal_type") in GOALS:
                fields["goal_type"] = data["goal_type"]
            if not fields["mode"] and data.get("mode") in MODES:
                fields["mode"] = data["mode"]
            if fields["deadline_days"] is None:
                try:
                    value = int(data.get("deadline_days"))
                    if 1 <= value <= 3650:
                        fields["deadline_days"] = value
                except Exception:  # noqa: BLE001
                    pass
            if fields["daily_minutes"] is None:
                try:
                    value = int(data.get("daily_minutes"))
                    if 1 <= value <= 1440:
                        fields["daily_minutes"] = value
                except Exception:  # noqa: BLE001
                    pass
            used_model = True

    missing_fields = [key for key in FIELDS if not fields[key]]

    subject = fields["subject"] or ""
    goal = fields["goal_type"]
    mode = fields["mode"]
    deadline = fields["deadline_days"]
    minutes = fields["daily_minutes"]

    notes: list[str] = []
    if prior:
        notes.append(f"已结合 {len(turns)} 轮对话解析")
    if not subject:
        notes.append("没听出具体学什么，请手动填写“学什么”")
    if goal is None:
        goal = "期末备考"
        notes.append("未说学习目的，默认期末备考")
    if mode is None:
        mode = "steady"
        notes.append("未说学习强度，默认稳扎稳打")
    if deadline is None:
        deadline = 7
        notes.append("未说期限，默认 7 天")
    elif deadline > 60:
        deadline = 60
        notes.append("期限超过 60 天，按上限 60 天")
    if deadline < 1:
        deadline = 1
    if minutes is None:
        minutes = 30
        notes.append("未说每天时长，默认每天 30 分钟")
    elif minutes > 240:
        minutes = 240
        notes.append("每天时长超过 4 小时，按 240 分钟")
    elif minutes < 5:
        minutes = 5
        notes.append("每天时长太短，按 5 分钟")
    if used_model:
        notes.append("缺失项由模型辅助补全")

    clarifying_questions: list[str] = []
    if clarify and not subject:
        clarifying_questions.append(
            "你想学什么科目或主题？例如：线性代数、概率论、数据结构；也可以直接说英文。"
        )

    return {
        "subject": subject,
        "goal_type": goal,
        "mode": mode,
        "deadline_days": deadline,
        "daily_minutes": minutes,
        "notes": notes,
        "source": "rules+model" if used_model else "rules",
        "missing_fields": missing_fields,
        "clarifying_questions": clarifying_questions,
        "needs_clarification": bool(clarifying_questions),
    }
