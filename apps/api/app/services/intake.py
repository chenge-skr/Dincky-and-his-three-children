# -*- coding: utf-8 -*-
"""用户输入的文字 → 结构化课程配置。

规则优先（离线可用），模型只补规则没识别出的字段；仍缺的字段给默认值并写明。
"""
import re

from . import llm

GOALS = ["期末备考", "考研", "补基础", "就业"]
MODES = ["fast", "steady", "deep"]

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


def _cn_number(text: str) -> float | None:
    text = text.strip()
    if not text:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    if text == "半":
        return 0.5
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN.get(left, 1) if left else 1
        ones = _CN.get(right, 0) if right else 0
        return float(tens * 10 + ones)
    if len(text) == 1 and text in _CN:
        return float(_CN[text])
    return None


def _find_deadline(text: str) -> int | None:
    patterns = [
        (r"(\d+)\s*天", 1),
        (r"(\d+)\s*个?\s*周", 7),
        (r"(\d+)\s*个?\s*月", 30),
        (r"(\d+)\s*年", 365),
        (r"([一二两三四五六七八九十半]+)\s*天", 1),
        (r"([一二两三四五六七八九十半]+)\s*个?\s*周", 7),
        (r"([一二两三四五六七八九十半]+)\s*个?\s*月", 30),
        (r"([一二两三四五六七八九十半]+)\s*年", 365),
    ]
    for pattern, unit in patterns:
        match = re.search(pattern, text)
        if match:
            value = _cn_number(match.group(1))
            if value is not None and value > 0:
                return int(round(value * unit))
    if "明天" in text:
        return 1
    if re.search(r"这周|本周|下周|一周内", text):
        return 7
    return None


def _find_minutes(text: str) -> int | None:
    patterns = [
        (r"(?:每天|每日|一天)\s*(?:学|学习|花|用)?\s*(\d+(?:\.\d+)?)\s*(分钟|min)", 1),
        (r"(?:每天|每日|一天)\s*(?:学|学习|花|用)?\s*(\d+(?:\.\d+)?)\s*(小时|h)", 60),
        (r"(?:每天|每日|一天)\s*(?:学|学习|花|用)?\s*([一二两三四五六七八九十半]+)\s*个?\s*分钟", 1),
        (r"(?:每天|每日|一天)\s*(?:学|学习|花|用)?\s*([一二两三四五六七八九十半]+)\s*个?\s*(小时|h)", 60),
    ]
    for pattern, unit in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            value = _cn_number(match.group(1))
            if value is not None and value > 0:
                return int(round(value * unit))
    weekly = re.search(
        r"(?:每周|一周)\s*(?:学|学习|花|用)?\s*(\d+(?:\.\d+)?)\s*(小时|h)", text, re.I
    )
    if weekly:
        return int(round(float(weekly.group(1)) * 60 / 7))
    return None


def _find_goal(text: str) -> str | None:
    groups = [
        ("考研", r"考研|研究生"),
        ("补基础", r"补.{0,8}基础|把.{0,16}基础|零基础|打基础|基础差|基础薄弱|基础不好|从头学|入门"),
        ("就业", r"就业|求职|找工作|面试|实习"),
        ("期末备考", r"期末|考试|备考|复习|冲刺|考前|及格|不挂科|测验"),
    ]
    best: tuple[int, str] | None = None
    for label, pattern in groups:
        match = re.search(pattern, text)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), label)
    return best[1] if best else None


def _find_mode(text: str) -> str | None:
    groups = [
        ("fast", r"速成|快速|突击|冲刺|赶时间|来不及|尽快|临时|最短|只求|及格"),
        ("deep", r"厚积|深入|系统学习|系统地学|彻底|全面|扎实|慢慢学|慢慢|多练|细学|精学|透彻"),
        ("steady", r"稳扎稳打|稳扎|正常|适中|按部就班"),
    ]
    best: tuple[int, str] | None = None
    for label, pattern in groups:
        match = re.search(pattern, text)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), label)
    return best[1] if best else None


_GOAL_PHRASES = [
    "期末备考", "期末考试", "期末冲刺", "期末", "考研", "补基础", "零基础",
    "打基础", "基础差", "就业", "求职", "找工作", "面试", "实习", "备考", "复习",
    "考试", "冲刺", "考前", "及格", "不挂科",
]
_MODE_PHRASES = [
    "稳扎稳打", "厚积薄发", "速成", "快速", "突击", "赶时间", "来不及", "尽快",
    "临时", "最短", "只求", "深入", "系统学习", "系统地学", "彻底", "全面", "扎实",
    "慢慢学", "多练", "细学", "精学", "透彻", "按部就班", "正常", "适中", "稳扎",
]
_TIME_PATTERNS = [
    r"\d+(?:\.\d+)?\s*个?\s*(?:天|周|月|年|小时|分钟|min|h)",
    r"[一二两三四五六七八九十半]+\s*个?\s*(?:天|周|月|年|小时|分钟)",
    r"(?:每天|每日|一天|每周|一周|这周|本周|下周|明天|一周内)",
]
_FILLER_PHRASES = [
    "请问", "帮我", "帮忙", "我想", "想要", "我要", "准备", "打算", "希望", "麻烦",
    "一下", "一点", "学一下", "自学", "想要学", "想学", "想学习", "要学", "学习",
    "学完", "准备学", "开始学", "把", "将", "的", "这门课", "课程", "内容", "知识",
    "知识点", "资料", "课件", "入门",
]
_GENERIC_SUBJECTS = {
    "考试", "内容", "复习", "准备", "学习", "资料", "安排", "计划", "制定",
    "规划", "课程", "知识点", "任务", "目标",
}


def _clean_subject(raw: str) -> str:
    text = raw
    for pattern in _TIME_PATTERNS:
        text = re.sub(pattern, " ", text)
    for phrase in sorted(_GOAL_PHRASES + _MODE_PHRASES + _FILLER_PHRASES, key=len, reverse=True):
        text = text.replace(phrase, " ")
    text = text.strip()
    text = re.sub(r"^(?:补|学|想|要|看|背|刷|听|准备|复习|备考)+\s*", "", text)
    parts = [part for part in re.split(r"[，。！？；;、,.!?：:\s]", text.strip()) if part]
    text = parts[0] if parts else ""
    text = re.sub(r"[的了呢吧啊呀嘛]+$", "", text)
    text = re.sub(r"^[的了呢吧啊呀嘛]+", "", text)
    return text.strip()[:30]


def _find_subject(text: str) -> str:
    try:
        from .catalog import list_packs

        for pack in list_packs():
            subject = pack.get("subject", "")
            if subject and subject in text:
                return subject
    except Exception:  # noqa: BLE001
        pass

    patterns = [
        r"(?:想学|想学习|要学|学习|自学|学完|学|准备学)\s*([A-Za-z0-9\u4e00-\u9fa5·+]{2,24})",
        r"(?:把|将)\s*([A-Za-z0-9\u4e00-\u9fa5·+]{2,24}?)\s*(?:的)?(?:基础|知识点|内容|课程|补|复习|学)",
        r"(?:期末|考研|补基础|就业|备考|复习)\s*([A-Za-z0-9\u4e00-\u9fa5·+]{2,24})",
        r"考(?!试|研|前|点|场)\s*([A-Za-z0-9\u4e00-\u9fa5·+]{2,24}?)(?:的|期末|考试|，|,|。|$)",
        r"([A-Za-z0-9\u4e00-\u9fa5·+]{2,24}?)\s*的?\s*(?:期末|考研|入门|基础|冲刺|复习|考试|怎么学|知识点|课程|内容)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            subject = _clean_subject(match.group(1))
            if len(subject) >= 2 and subject not in _GENERIC_SUBJECTS:
                return subject
    first = re.split(r"[，。！？；;、,.!?：:\s]", text.strip())[0]
    subject = _clean_subject(first)
    if len(subject) >= 2 and subject not in _GENERIC_SUBJECTS:
        return subject
    return ""


def _llm_parse(text: str) -> dict:
    system = (
        "你是学习需求解析器。从用户一句话里提取课程配置，只输出 JSON："
        '{"subject":"科目或主题（不含目标/时间/强度）",'
        '"goal_type":"期末备考|考研|补基础|就业",'
        '"mode":"fast|steady|deep",'
        '"deadline_days":整数,"daily_minutes":整数}。'
        "规则：deadline_days 是总天数（1-60），daily_minutes 是每天分钟数（5-240）；"
        "不确定的字段直接省略，不要编造科目；subject 去掉“期末/考研/每天/速成”等修饰。"
    )
    data = llm.chat_json(system, text, timeout=20)
    return data if isinstance(data, dict) else {}


def parse(text: str) -> dict:
    text = (text or "").strip()
    subject = _find_subject(text)
    goal = _find_goal(text)
    mode = _find_mode(text)
    deadline = _find_deadline(text)
    minutes = _find_minutes(text)

    used_model = False
    needs_model = (
        not subject
        or (len(text) > 12 and not (goal and mode and deadline and minutes))
    )
    if needs_model and llm.enabled():
        data = _llm_parse(text)
        if data:
            if not subject and isinstance(data.get("subject"), str):
                subject = _clean_subject(data["subject"])
            if not goal and data.get("goal_type") in GOALS:
                goal = data["goal_type"]
            if not mode and data.get("mode") in MODES:
                mode = data["mode"]
            if deadline is None:
                try:
                    value = int(data.get("deadline_days"))
                    if 1 <= value <= 3650:
                        deadline = value
                except Exception:  # noqa: BLE001
                    pass
            if minutes is None:
                try:
                    value = int(data.get("daily_minutes"))
                    if 1 <= value <= 1440:
                        minutes = value
                except Exception:  # noqa: BLE001
                    pass
            used_model = True

    notes: list[str] = []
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

    return {
        "subject": subject,
        "goal_type": goal,
        "mode": mode,
        "deadline_days": deadline,
        "daily_minutes": minutes,
        "notes": notes,
        "source": "rules+model" if used_model else "rules",
    }
