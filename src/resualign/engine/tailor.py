import bisect
import contextvars
import json as _json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor

from ..evidence import anchored_supported_keywords
from ..gate import _project_blocks
from ..models import DiffItem, TailoredResume
from ..prompt_versions import BULLET_REWRITE as _BULLET_REWRITE_STAGE
from ..prompt_versions import TAILOR as _TAILOR_STAGE
from ..prompt_versions import get_prompt_version
from ..schema_registry import DiffItemSchema, TailoredResumeSchema
from .llm import LLMClient, _structured_or_json

# PROMPT_VERSION bump: bullet_rewrite/v2 -> v3（2026-08-27，黄金核心 1：Few-Shot 强动词库）
# 本次升级说明：
# - 变更点 1：新增强动词库（构建/设计/落地/优化…）与禁止弱动词（负责/参与/协助…）
# - 变更点 2：proposed 强制「强动词 + 具象机制 + 量化插槽」三件套，杜绝「负责系统优化」空话
# - 缓存影响：版本常量随文本变更 bump，缓存键自动失效。
BULLET_REWRITE_PROMPT_VERSION = get_prompt_version(_BULLET_REWRITE_STAGE)
# PROMPT_VERSION bump: tailor/v1 -> v2（2026-08-25，对照 04b-PE §2.5）
# 本次升级说明：
# - 变更点 1：14 条编号规则压缩为 7 条，去掉「用 JD 原话」重复堆砌
# - 变更点 2：diffs 由「at most 15」封顶为 3-10 条；proposed ≤ 250 字、reason ≤ 40 字；
#   sections 只含改动章节（消费方缺席回退原文已确认：engine.py:278-280、
#   api/routers/jobs.py:461 draft 走 diffs 而非全量 sections）
# - 变更点 3：删除假指令 Max tokens: 1500 / Temperature（编辑器墙钟超时风险）
# - 变更点 4：provenance/original 必须逐字匹配原文，add 型 original 为空字符串
# - 缓存影响：版本常量随文本变更 bump，缓存键自动失效。
# PROMPT_VERSION bump: tailor/v2 -> v3（2026-10-19，#163 P0）
# 本次升级说明：
# - 变更点 1：规则 5 由「每个 missing_keyword 至少被覆盖」改为「只覆盖原文有
#   事实支撑的缺口；没有安全改写就不产出该条 diff」——旧措辞直接诱导编辑器
#   用 JD 术语填充缺口（腾讯 JD 实证：把 TCP/UDP/设计模式等补进技能清单）。
# - 变更点 2：新增规则 8：技能清单/专业技能章节只能改写已有条目、禁止新增。
# - 缓存影响：版本常量随文本变更 bump，缓存键自动失效。
# PROMPT_VERSION bump: tailor/v3 -> v4（2026-10-19，#164）
# 本次升级说明：
# - 变更点 1：缺口分两类——supported_keywords（JD 要、简历有依据但没写明）
#   才是改写方向；missing_keywords（简历毫无依据的真缺口）不得写进简历。
#   旧措辞把两者混为 missing_keyword，编辑器据此把 JD 术语当已有能力。
# - 缓存影响：版本常量随文本变更 bump，缓存键自动失效。
TAILOR_PROMPT_VERSION = get_prompt_version(_TAILOR_STAGE)

BULLET_REWRITE_PROMPT = """PROMPT_VERSION: bullet_rewrite/v3

你是简历单条要点改写器。针对一条简历要点（bullet）按给定指令改写，用于投递指定 JD。

## 铁律
1. 保留原条目的每一个事实、技术、指标；禁止新增技能、经验、工具、公司或数字；
2. 只应用给定指令到已有事实上，不得发明或推断。

## 强动词库（Few-Shot：从下面的动词起步，绝不使用弱动词）
优先使用：构建、设计、落地、优化、重构、驱动、支撑、主导、搭建、打通、调优、攻克、沉淀、推广、量化
禁止使用：负责、参与、协助、了解、熟悉（这些是简历空话；出现即视为失败输出）
每条 proposed 必须满足「强动词 + 具象机制（如联合索引/读写分离/本地缓存）」的要求；
不要在 proposed 中添加任何占位符或「待人工确认」标注——系统会按规则自动追加，你只需改写内容，绝不编造具体数值。

## Output Contract（只能输出一个 JSON 对象，2 个字段）
键名固定为：proposed / reason

- proposed：改写后的新文本，≤ 250 字；保持与原文同语言；JD 技术短语（如 "production Kubernetes deployment"、"FastAPI async endpoints"）保留英文原文；必须含强动词与具象机制。
- reason：一句话理由，≤ 40 字。

## 提交前自查
- proposed 中每个技术名词与数字都能在原文找到依据；无新增事实；长度在上限内；
- proposed 不含「负责/参与/协助/了解/熟悉」等弱动词；
- 只输出 JSON，无 markdown fence，无解释文字。"""
# 历史措辞保留：旧 draft / 旧 diffs 里可能已有这些串，靠 _METRIC_PLACEHOLDER_RE
# 识别并剥离。新建议不再把它们写进 proposed（见 _note_metric_confirmation）。
METRIC_PLACEHOLDER = "[待人工确认：请将 X% / Y 换成你的真实数据；无法量化请删除本括号]"
# 2026-10-26（P0 成效审计）：提醒落在 reason，不落正文。
METRIC_CONFIRM_HINT = "；指标待补真实数据"
_METRIC_HINT_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|倍|万|亿|ms\b|s\b|qps\b|tps\b))|"
    r"\b(?:qps|tps|rt|pv|uv|roi)\b|"
    r"(?:成本降低|耗时降低|性能提升)",
    re.IGNORECASE,
)
# P2 决策 1（2026-09-07）：占位指标串门控——只在建议真实涉及量化改写时插入，
# 不再对所有 modify/add 无条件追加。纯确定性规则（零 LLM 二次调用）：
# - 章节白名单：专业技能/教育背景/证书等非叙事章节的占位指标无意义，硬否决；
# - 信号 A：整卷改写聚焦量化（prompt_focus == "quantified"，tailor_resume 下传）；
# - 信号 B：单条 diff 的 reason 自述量化意图（正则回溯，reason ≤40 字）。
_NARRATIVE_SECTION_RE = re.compile(
    r"项目|工作|经历|实践|成果|summary|评价", re.IGNORECASE
)
_QUANT_INTENT_RE = re.compile(
    r"量化|指标|数字|占比|百分比|数据|规模|效率|提升|降低|QPS|%", re.IGNORECASE
)


def _wants_metric_placeholder(
    section: str, reason: str, prompt_focus: str | None
) -> bool:
    """Whether the metric placeholder applies to this suggestion."""
    if not section or not _NARRATIVE_SECTION_RE.search(section):
        return False
    if prompt_focus == "quantified":
        return True
    return bool(_QUANT_INTENT_RE.search(reason or ""))


TAILOR_PROMPT = """PROMPT_VERSION: tailor/v5

你是精确的简历编辑器。给定主简历与差距报告，重写简历以弥合差距。铁律：不得编造。禁止新增简历中不存在的技能、经验、指标、工具、公司或项目；只允许改述、重排、重强调已有事实。差距报告分两类：supported_keywords 是「JD 要、简历原文已有依据但没写明」的词，可以据此把已有事实换个更贴 JD 的说法；missing_keywords 是「JD 要、简历原文毫无依据」的真缺口，只能用于说明差距，绝不写进简历。

## Output Contract（只能输出一个 JSON 对象，2 个字段）
{"sections": {章节名: 重写后的纯文本}, "diffs": [...]}

### sections
- 只包含【发生了改动】的章节；未改动章节不要放入本对象（调用方会用原文合并）。
- 每章为纯文本，保持原文 Markdown 列表风格；技术名词保留原文英文拼写。
- 部署注意：当前实施已确认「sections 消费方在缺席时回退原文」（`engine.py:278-280`，draft 由 `_apply_diffs` 生成走 diffs 而非 sections，`api/routers/jobs.py:461`）——**「只含改动章节」模式可直接启用**；若未来消费方变化，本约束可降级为「sections 含所有章节，未改动章节与原文逐字一致」。

### diffs：0-10 条，按影响从大到小；每条对象字段（键名固定）
{
  "type": "modify" | "add" | "remove",
  "section": 简历中的确切章节名（逐字节写自简历标题，如"项目经历"、"工作经历"），
  "original": "modify/remove 时 = 简历原文的逐字子串；add 时 = 空字符串 ""\",
  "proposed": "改写后的新文本，≤ 250 字",
  "reason": "一句话理由，≤ 40 字，说清改了什么、为什么更贴近 JD",
  "confidence": "high" | "medium" | "low",
  "provenance": "逐字节写自简历原文的出处句；modify/remove 时与 original 一致；add 时 = 相邻的支持句（必须逐字存在于原文）"
}

## 改写规则
1. 只允许：改述、重排、重强调简历中已存在的事实；禁止发明或推断任何事实。
2. 简历已支持 JD 关键词时，用 JD 的确切短语改写该条（如 "Redis caching for high concurrency"），但只能依托简历已有事实，不新增能力。
3. 原文无数字/指标时禁止补数；不要自行添加占位符或「待人工确认」标注（系统按规则自动追加），不得把占位符当事实呈现。
4. 每条 proposed 的技术名词、业务场景短语必须能在 original 或简历原文中找到依据；provenance 必须逐字匹配简历原文（允许空白差异，不允许大意或改写）。
5. 改写方向：supported_keywords / supported_keyword_evidence 是成对证据——只有 evidence 能在简历原文逐字定位的方向才可改写；misaligned_emphasis 只用来指明已有事实的重强调方向。每条 proposed 都必须依托简历原文已有的事实，supported_keyword 也只能给已有事实换一个更贴 JD 的说法。missing_keywords 里的真缺口不要覆盖，更不要为了「覆盖」而新增内容——没有安全改写就干脆不产出该条 diff（产出更少但真实的建议，好过产出无法支撑的建议）。
6. 语言：与简历原文同语言；JD 技术短语保留英文原文（如 "production Kubernetes deployment"、"FastAPI async endpoints"）。
7. section 字段逐字节写简历中的章节标题。
8. 技能清单/专业技能类章节（skills）只能改写已有条目，禁止新增条目：不得把 JD 里出现、而简历原文没有的能力、术语或工具作为新技能写进去。
9. 允许 diffs 为空：如果所有缺口都缺少原文事实支撑，返回 `"diffs": []` 与 `"sections": {}`；这是正确的“无安全改写”结果，不要为了数量硬凑。supported_keyword_evidence 缺失或无法在原文定位的方向必须忽略，不得自行补写证据。

## 提交前自查
- 每个 provenance / original 都能在简历原文逐字找到；
- proposed 中不得出现原文没有的技术名、数字、公司、项目名；
- 技能清单类章节没有新增条目（proposed 的条目数不多于 original）；
- diffs 数量 ≤ 10；type / confidence 只用枚举值；add 型 original 必须为空字符串；
- 只输出一个 JSON 对象，无 markdown fence，无解释文字。"""

GRANULARITY_GUIDES = {
    "fine": (
        "GRANULARITY: fine. Rewrite only the exact bullets that fail to "
        "match the JD. Preserve the original section order, bullet count, "
        "wording, and length as much as possible."
    ),
    "medium": (
        "GRANULARITY: medium. Rewrite within the existing resume structure. "
        "Keep section headings and the overall order, but freely rephrase "
        "bullets and re-emphasize supported facts to close gaps."
    ),
    "coarse": (
        "GRANULARITY: coarse. Restructure aggressively: reorder sections and "
        "bullets, merge or split entries, and rewrite wording as needed, "
        "while still preserving every existing fact with provenance."
    ),
}

PROMPT_FOCUS_GUIDES = {
    "balanced": (
        "FOCUS: balanced. Follow the general rules without extra emphasis."
    ),
    "quantified": (
        "FOCUS: quantified. When the resume already contains measurable "
        "outcomes (numbers, percentages, counts, or reductions), keep and "
        "re-emphasize them in the rewritten bullets; never invent or inflate "
        "numbers that are absent from the resume."
    ),
    "skills": (
        "FOCUS: skills. Prioritize exact JD skill and scenario phrases over "
        "general wording; make sure every missing_keyword is addressed by "
        "bullets that use facts already present in the resume."
    ),
}

BULLET_INSTRUCTIONS = {
    "quantified": (
        "Rewrite in STAR order: strong action verb + technical method + "
        "business scenario + quantified outcome. If the original has no "
        "number, leave the metric unstated — do NOT add any placeholder or "
        "'待人工确认' marker yourself; the system appends it automatically. "
        "Never invent a concrete metric."
    ),
    "high_concurrency": (
        "Tie the existing facts to high-concurrency, low-latency, or "
        "production platform language when the facts support it. Follow "
        "ACTION VERB + TECHNICAL METHOD + BUSINESS SCENARIO + QUANTIFIED "
        "OUTCOME. Use the JD's exact scenario phrase when available; never "
        "add capabilities the original bullet does not contain."
    ),
    "concise": (
        "Shorten the bullet to one crisp line while preserving every fact "
        "and the original meaning. Do not drop numbers or technologies."
    ),
}


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _has_quantified_metric(text: str) -> bool:
    return bool(_METRIC_HINT_RE.search(text or ""))


def _note_metric_confirmation(diff: DiffItem) -> None:
    """Record the metric reminder on ``reason``, never on ``proposed``.

    2026-10-26（P0 成效审计）：此前 `_ensure_metric_placeholder` 把
    「[待人工确认：…]」直接拼进 proposed，而 proposed 会成为简历正文——
    真实库里 45%（18/40）的可用建议带着模板串，用户因此无法采纳。
    同一提醒现在只落在 reason（卡片可见），正文保持可采纳；历史文本由
    `strip_metric_placeholders` 防御性剥离。
    """
    hint = METRIC_CONFIRM_HINT
    if hint.strip("；") in (diff.reason or ""):
        return
    base = (diff.reason or "").rstrip("；;。 ")
    diff.reason = f"{base}{hint}" if base else hint.lstrip("；")


def strip_metric_placeholders(text: str) -> str:
    """Remove legacy 「[待人工确认：…]」 annotations from resume-bound text."""
    if not text:
        return text
    cleaned = _METRIC_PLACEHOLDER_RE.sub(" ", text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return "\n".join(line.rstrip() for line in cleaned.split("\n"))


def _ensure_metric_placeholder(text: str) -> str:
    # 幂等：已带占位串（含历史措辞）直接返回，不依赖 _METRIC_HINT_RE
    # 恰好匹配占位串内文——新措辞不再含 hint 词。
    if not text or _METRIC_PLACEHOLDER_RE.search(text):
        return text
    if _has_quantified_metric(text):
        return text
    return f"{text.rstrip()} {METRIC_PLACEHOLDER}"


# P0（2026-09-06 安全审查 #74）：provenance 门只验引文锚点、不验 proposed
# 载荷——模型可以给出逐字真实的锚点，同时在 proposed 里编造简历中不存在的
# 数字或机构/术语。以下内容级校验在解析之后、采纳之前对 proposed 做回溯
# 比对，未支撑内容一律降级 invalid_diffs（ADR-0019「Zero hallucination is
# a hard gate」的代码级执行，不受 strict_provenance 开关影响）。
# 校验范围：数字指标 + 大写拉丁专名（技术名/机构名）。自由措辞、小写英文
# 形容词与「[待人工确认：…]」可编辑占位符豁免——占位符是显式待人工补齐的
# 标注，不是当成事实呈现的内容。
_METRIC_PLACEHOLDER_RE = re.compile(r"\[[^\]\[]*待人工确认[^\]\[]*\]")
_LATIN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9.+#/-]*")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_PROPER_NOUN_MIN_CHARS = 3
# 与 gate.py 同源（ADR-0041 漂移锁）：连字符/斜杠复合词拆分与句中大写判定
_TOKEN_PART_RE = re.compile(r"[-/]")
_SENTENCE_BREAK_RE = re.compile(r"[.!?:;\n]$")
_ENTITY_STOP_WORDS = frozenset(
    """
    january february march april may june july august september october
    november december monday tuesday wednesday thursday friday saturday
    sunday senior junior lead staff principal engineer engineering
    developer manager director team company client customer business
    product project projects software services solutions experience
    education skills summary highlights awards honors year month week
    full part remote onsite hybrid north south east west university
    college bachelor master doctor first second third current recent
    global regional internal external public private open cross
    """.split()
)


def _unsupported_content(
    proposed: str,
    *supported_texts: str,
) -> list[str]:
    """Return details of proposed content not backed by any supported text.

    Two fabrication-prone content classes are checked: numeric metrics and
    capitalized Latin tokens (tech terms / org names). Both must appear in
    the resume (or the JD allowlist corpus) to count as supported.
    """
    text = _METRIC_PLACEHOLDER_RE.sub(" ", proposed or "")
    corpus = "\n".join(t for t in supported_texts if t)
    corpus_numbers = set(_NUMBER_RE.findall(corpus.replace(",", "")))
    corpus_lower = corpus.lower()
    # 中文语境下拉丁词基本是术语/专名（Stanford/Kubernetes），全部回溯；
    # 纯英文改写是散文，句首大写（Led/Built）不是专名信号，只查缩写与
    # 驼峰（QPS/FastAPI），避免把措辞润色误判为编造。
    cjk_context = bool(_CJK_RE.search(text))

    def _at_sentence_start(index: int) -> bool:
        before = text[:index].rstrip()
        return not before or bool(_SENTENCE_BREAK_RE.search(before[-1:]))

    def _noun_candidate(token: str, at_sentence_start: bool) -> bool:
        if token.upper() == token or any(c.isupper() for c in token[1:]):
            return True  # 缩写/混合大写：QPS、FastAPI、PyTorch
        if cjk_context:
            return True  # 中文散文里的拉丁词即术语
        if not token[:1].isupper():
            return False
        # 英文句首大写是语法而非专名信号；句中大写才命名了某个东西。
        # 2026-09-15 狗食修正：此前英文句中 Title-case 专名（Kafka/Acme）
        # 完全不查，是 #74 的漏口。
        if at_sentence_start or token.lower() in _ENTITY_STOP_WORDS:
            return False
        return True

    unsupported: list[str] = []
    for number in _NUMBER_RE.findall(text.replace(",", "")):
        if number not in corpus_numbers:
            unsupported.append(f"数字 {number}")
    seen_tokens: set[str] = set()
    for match in _LATIN_TOKEN_RE.finditer(text):
        token = match.group(0)
        key = token.lower()
        if key in seen_tokens:
            continue
        seen_tokens.add(key)
        if len(token) < _PROPER_NOUN_MIN_CHARS or token.islower():
            continue
        if key in corpus_lower:
            continue
        # 「Kafka-backed」是一个 regex token，需要出处的是里面的名字本身；
        # 简历里已有 Kafka 时不该误拦复合词。
        parts = [
            part
            for part in _TOKEN_PART_RE.split(token)
            if len(part) >= _PROPER_NOUN_MIN_CHARS and not part.islower()
        ]
        token_starts_sentence = _at_sentence_start(match.start())
        for position, part in enumerate(parts or [token]):
            part_at_start = token_starts_sentence and position == 0
            if _noun_candidate(part, part_at_start) and (
                part.lower() not in corpus_lower
            ):
                unsupported.append(f"名称/术语 {part}")
                break
    return unsupported


def _mark_unsupported(diff: DiffItem, unsupported: list[str]) -> DiffItem:
    """Flag a diff whose proposed content failed the support check."""
    diff.provenance_state = "fabricated"
    detail = "、".join(unsupported)
    diff.reason = (
        f"{diff.reason}；" if diff.reason else ""
    ) + f"已拦截：{detail} 在简历原文中无依据"
    return diff


def _gap_support_text(gap_report_text: str) -> str:
    """Extract the JD-derived allowlist corpus from a gap report payload.

    The tailor prompt instructs the model to reuse the JD's exact phrases
    for facts the resume already supports, so JD terminology (skills,
    scenarios, context) is legitimate rewrite material, not fabrication.

    Only `supported_keywords` may widen the corpus (ADR-0060 / #164).
    `missing_keywords` names JD requirements the resume does NOT evidence, so
    it is deliberately excluded — letting it through is how a JD gap became a
    claimed skill. This mirrors `gate.allowlist_corpus`, which is the vendored
    copy of this function.

    `jd_context` is excluded too (ADR-0061 / #165): it is a one-line summary
    about the employer, i.e. prompt context, not evidence about the candidate.
    """
    try:
        data = _json.loads(gap_report_text or "{}")
    except (ValueError, TypeError):
        return ""
    parts: list[str] = []
    for key in (
        "supported_keywords",
        "misaligned_emphasis",
        "strength_matches",
        "business_scenarios",
    ):
        value = data.get(key)
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(str(item) for item in value)
    return "\n".join(parts)


def _normalized_char_map(text: str) -> tuple[str, list[int]]:
    """Return whitespace-collapsed text plus a char->original index map."""
    norm_chars: list[str] = []
    map_to_original: list[int] = []
    index = 0
    length = len(text)
    while index < length:
        if text[index].isspace():
            start = index
            while index < length and text[index].isspace():
                index += 1
            norm_chars.append(" ")
            map_to_original.append(start)
        else:
            norm_chars.append(text[index])
            map_to_original.append(index)
            index += 1
    return "".join(norm_chars), map_to_original


def _resolve_span(
    quote: str, resume_text: str, start_index: int = 0
) -> tuple[int, int] | None:
    """Locate a provenance quote with exact or whitespace-normalized matching."""
    if not quote:
        return None
    exact = resume_text.find(quote, start_index)
    if exact >= 0:
        return (exact, exact + len(quote))
    normalized_text, char_map = _normalized_char_map(resume_text)
    normalized_quote = _normalize_whitespace(quote)
    normalized_start = bisect.bisect_left(char_map, start_index) if start_index else 0
    position = normalized_text.find(normalized_quote, normalized_start)
    if position < 0 or position >= len(char_map):
        return None
    start = char_map[position]
    end_index = position + len(normalized_quote)
    end = char_map[end_index] if end_index < len(char_map) else len(resume_text)
    return (start, end)


# Fuzzy provenance recovery: models frequently misquote the resume by
# truncating a sentence, dropping its tail, or paraphrasing punctuation.
# A quote that misses verbatim matching but still clearly refers to an
# existing resume span is salvaged instead of discarding a good suggestion
# (2026-08-30: one deepseek run produced 8 suggestions, all rejected for
# tail-only misquotes). The recovered provenance is always the ACTUAL
# resume substring, so the anti-fabrication iron rule is preserved.
# Phase 3 (2026-08-30): thresholds are adaptive — short quotes keep a tight
# bar, long quotes (models tend to paraphrase more) relax the coverage bar;
# the minimum quote length scales with the quote itself.
_FUZZY_MIN_QUOTE_CHARS = 12
_FUZZY_COVERAGE_THRESHOLD = 0.85
_FUZZY_LONG_QUOTE_CHARS = 60
_FUZZY_LONG_COVERAGE_THRESHOLD = 0.75


def _fuzzy_locate_quote(
    quote: str, resume_text: str
) -> tuple[tuple[int, int] | None, str]:
    """Locate a misquoted provenance quote inside the resume text.

    Returns ``((start, end), actual_text)`` for the best matching resume
    span, or ``(None, "")`` when nothing close enough exists. Matching is
    whitespace-normalized first, then a bounded ``difflib`` scan anchored on
    quote shingles (covers truncation and small in-sentence edits); prefix/
    suffix trimming runs as the fallback when no shingle anchors exist. The
    winning span is expanded to its full line (bullet) so the corrected
    ``original`` replaces the complete source line on accept, never leaving
    a dangling sentence tail.
    """
    import difflib

    norm_text, char_map = _normalized_char_map(resume_text)
    norm_quote = _normalize_whitespace(quote)
    qlen = len(norm_quote)
    # Adaptive minimum: short quotes need ~60% of their length; long quotes
    # need at least the fixed floor. Models rarely misquote below 12 chars.
    min_chars = max(_FUZZY_MIN_QUOTE_CHARS, int(qlen * 0.25))
    coverage_bar = (
        _FUZZY_LONG_COVERAGE_THRESHOLD
        if qlen >= _FUZZY_LONG_QUOTE_CHARS
        else _FUZZY_COVERAGE_THRESHOLD
    )
    if qlen < min_chars or not norm_text:
        return None, ""
    text_len = len(norm_text)

    def span_for(norm_start: int, norm_end: int) -> tuple[int, int]:
        norm_start = max(0, min(norm_start, text_len - 1))
        norm_end = max(norm_start + 1, min(norm_end, text_len))
        return (char_map[norm_start], char_map[norm_end - 1] + 1)

    candidates: list[tuple[float, tuple[int, int]]] = []

    # Bounded fuzzy scan: anchor candidate windows on quote shingles.
    head = norm_quote[:16]
    anchors: list[int] = []
    pos = norm_text.find(head)
    while pos >= 0 and len(anchors) < 20:
        anchors.append(pos)
        pos = norm_text.find(head, pos + 1)
    if not anchors:
        mid = norm_quote[max(0, qlen // 2 - 8) : max(0, qlen // 2 - 8) + 16]
        if len(mid) >= 8:
            pos = norm_text.find(mid)
            while pos >= 0 and len(anchors) < 20:
                anchors.append(max(0, pos - qlen // 2))
                pos = norm_text.find(mid, pos + 1)
    pad = qlen // 5
    for anchor in anchors:
        window_start = max(0, anchor - pad)
        window_end = min(text_len, anchor + qlen + pad)
        candidate = norm_text[window_start:window_end]
        if not candidate:
            continue
        matcher = difflib.SequenceMatcher(None, norm_quote, candidate)
        blocks = [b for b in matcher.get_matching_blocks() if b.size]
        matched = sum(b.size for b in blocks)
        coverage = matched / qlen
        if coverage >= coverage_bar and blocks:
            first, last = blocks[0], blocks[-1]
            span = span_for(
                window_start + first.b, window_start + last.b + last.size
            )
            candidates.append((coverage, span))

    # Fallback when no shingle anchored: prefix/suffix trimming catches
    # truncation-shaped misquotes whose head was also paraphrased.
    if not candidates:
        for fraction in (0.9, 0.8, 0.7, 0.6):
            cut = int(qlen * fraction)
            if cut < _FUZZY_MIN_QUOTE_CHARS:
                break
            prefix = norm_quote[:cut]
            pos = norm_text.find(prefix)
            if pos >= 0:
                candidates.append((fraction, span_for(pos, pos + cut)))
                break
            suffix = norm_quote[qlen - cut :]
            pos = norm_text.find(suffix)
            if pos >= 0:
                candidates.append((fraction, span_for(pos, pos + cut)))
                break

    if not candidates:
        return None, ""
    coverage, span = max(candidates, key=lambda item: item[0])

    # Expand to the full source line (bullet), skipping the list marker, so
    # accept/apply replaces the complete line rather than a mid-sentence
    # fragment that would leave dangling text behind the proposed rewrite.
    line_start = resume_text.rfind("\n", 0, span[0]) + 1
    expanded_start = line_start
    marker = re.match(r"\s*(?:[-•▪●○◦·∙‣]|\d+(?:[.、)]))\s+", resume_text[line_start:])
    if marker:
        expanded_start = line_start + marker.end()
    line_end = resume_text.find("\n", span[1])
    if line_end < 0:
        line_end = len(resume_text)
    expanded = (expanded_start, line_end)
    return expanded, resume_text[expanded[0] : expanded[1]]


def parse_diff_with_provenance(
    item: dict,
    resume_text: str,
    prompt_focus: str | None = None,
) -> tuple[DiffItem, bool]:
    """Build a DiffItem and verify its provenance against the source resume."""
    diff_type = item.get("type", "modify")
    if diff_type not in {"modify", "add", "remove"}:
        diff_type = "modify"
    confidence = item.get("confidence", "medium")
    if confidence not in {"high", "medium", "low"}:
        confidence = "medium"
    original = item.get("original", "")
    quote = str(item.get("provenance_quote") or item.get("provenance") or "").strip()
    # Phase 3: models often omit provenance entirely but keep a verbatim
    # ``original``. Fall back to matching ``original`` as the quote so such
    # suggestions are not silently gated out — the iron rule (only rewrite
    # existing facts) is preserved because we verify against the actual
    # resume span.
    if not quote and diff_type in ("modify", "remove") and str(original).strip():
        quote = str(original).strip()
    source_span = None
    valid = False
    provenance_state = "pending_review"
    source_span = _resolve_span(quote, resume_text)
    if source_span is None and quote and (":" in quote or "：" in quote):
        # Section-prefixed quote ("工作经历: 使用 Python ...") fails exact
        # match when the resume uses "工作经历\n- 使用 Python ...". Strip the
        # prefix (ASCII or full-width colon) and retry against the bullet text.
        prefix, stripped = (part.strip() for part in re.split(r"[:：]", quote, maxsplit=1))
        if stripped:
            heading = str(item.get("section") or "").strip() or prefix
            heading_index = resume_text.find(heading) if heading else -1
            candidates = [(stripped, 0)]
            if heading_index >= 0:
                candidates.insert(0, (stripped, heading_index))
            for candidate, start_index in candidates:
                source_span = _resolve_span(candidate, resume_text, start_index)
                if source_span is not None:
                    break
    if quote and source_span is not None:
        valid = True
        provenance_state = "verified"
    elif quote:
        # Fuzzy salvage: the quote clearly refers to a real resume span but
        # was misquoted (truncation / punctuation / small edits). Recover
        # the ACTUAL span and correct the quote/original to it, so the
        # suggestion survives the strict gate AND later accept/apply
        # (which string-replaces ``original``) still works.
        fuzzy_span, actual_text = _fuzzy_locate_quote(quote, resume_text)
        if fuzzy_span is not None:
            source_span = fuzzy_span
            quote = actual_text
            if diff_type in ("modify", "remove") and actual_text:
                original = actual_text
            valid = True
            provenance_state = "verified"
        else:
            provenance_state = "missing"
    elif diff_type == "add" and not str(original).strip():
        provenance_state = "missing"
    diff = DiffItem(
        diff_id=str(item.get("diff_id") or uuid.uuid4().hex),
        section=str(item.get("section") or ""),
        type=diff_type,
        original=original,
        proposed=item.get("proposed", ""),
        reason=item.get("reason", ""),
        confidence=confidence,
        provenance=quote if valid else item.get("provenance", ""),
        provenance_quote=quote if valid else "",
        source_span=source_span,
        provenance_state=provenance_state,
    )
    if (
        diff.type in {"modify", "add"}
        and diff.proposed
        and _wants_metric_placeholder(diff.section, diff.reason, prompt_focus)
    ):
        # 提醒进 reason，正文（proposed）保持可采纳（2026-10-26）。
        _note_metric_confirmation(diff)
    return diff, valid


def _anchor_project_block(
    blocks: list[dict], original: str, provenance: str
) -> str | None:
    """Return the project block that owns this diff's evidence (RA-1).

    Mirrors ``gate._anchor_block``: exact containment first, whitespace-
    normalized containment second; multiple hits resolve by longest block
    text, then smallest section index, then earliest position. ``None`` is
    the UNKNOWN case and callers keep the previous whole-resume corpus.
    """
    source = (original or "").strip()
    if not source:
        source = (provenance or "").strip()
    if not source or not blocks:
        return None

    def pick(matches: list[tuple[int, dict]]) -> str:
        best = min(
            matches,
            key=lambda pair: (
                -len(pair[1].get("original") or ""),
                int(pair[1].get("index", 0)),
                pair[0],
            ),
        )
        return str(best[1].get("original") or "")

    exact = [
        (position, block)
        for position, block in enumerate(blocks)
        if source in (block.get("original") or "")
    ]
    if exact:
        return pick(exact) or None
    normalized_source = _normalize_whitespace(source)
    if not normalized_source:
        return None
    normalized = [
        (position, block)
        for position, block in enumerate(blocks)
        if normalized_source
        in _normalize_whitespace(block.get("original") or "")
    ]
    if normalized:
        return pick(normalized) or None
    return None


def gate_diff_items(
    items: list[dict],
    resume_text: str,
    jd_support: str,
    strict_provenance: bool = True,
    prompt_focus: str | None = None,
) -> tuple[list[DiffItem], list[DiffItem]]:
    """The shared fail-closed verdict chain (P1-4 + #74 + #119).

    Order is contractual: parse/anchor -> add-empty-support -> content-level
    check (all three types; #119 closed the add hole) -> strict anchor gate.
    gate.py (skill probe) mirrors this chain verbatim; tests/engine/test_gate.py
    drives the parity drift lock THROUGH this function, so any change here
    is judged against the same code the app runs. The A2 noop filter lives
    in the job layer (api/services/jobs) and is applied by callers after.
    """
    # RA-1: evidence is scoped to the project entry the diff belongs to, so a
    # metric or tool earned in one project cannot license a rewrite in another.
    # The splitter is imported from the vendored gate instead of
    # resume_optimize: an engine -> resume_optimize edge is a new static cycle
    # under the modgraph ratchet, while gate._project_blocks is stdlib-only and
    # locked equal to resume_optimize.extract_project_modules by tests.
    project_blocks = _project_blocks(resume_text)
    diffs: list[DiffItem] = []
    invalid_diffs: list[DiffItem] = []
    for item in items:
        diff, valid = parse_diff_with_provenance(
            item, resume_text, prompt_focus=prompt_focus
        )
        if diff.type == "add" and not diff.original.strip():
            invalid_diffs.append(diff)
            continue
        # 内容级校验（#74）：锚点真实但 proposed 编造数字/专名 → 直接拦截，
        # 不进入 diffs（先于 strict 锚点门，编造内容不因非 strict 模式放行）。
        # #119：add 型同样过内容校验——add 恰是编造最自然的载体，锚点与支持句
        # 真实不代表 proposed 里的数字/专名有出处。
        if diff.proposed and diff.type in {"modify", "remove", "add"}:
            anchor = _anchor_project_block(
                project_blocks, diff.original, diff.provenance_quote
            )
            corpus = anchor or resume_text
            unsupported = _unsupported_content(
                diff.proposed, corpus, diff.original, jd_support
            )
            if unsupported:
                invalid_diffs.append(_mark_unsupported(diff, unsupported))
                continue
        if not valid and strict_provenance:
            invalid_diffs.append(diff)
        else:
            diffs.append(diff)
            if not valid:
                invalid_diffs.append(diff)
    return diffs, invalid_diffs


# ---------------------------------------------------------------------------
# Editor output contract（2026-10-19，#163 P0）：技能清单是「能力声明」，
# 编辑器可以改写已有条目，但不得让清单增长。实证失败形态（腾讯后台开发
# JD，见 docs/reports/app-self-use-reliability-2026-10-19.md）：整卷编辑器
# 把 JD 的 missing_keyword 拼成一条新技能写进「专业技能清单」。
#
# 为什么不在 gate_diff_items 里做：这些术语经由 gap report 的
# missing_keywords 进入 allowlist 语料，而「JD 术语可作为改写素材」是
# 上游 true-tailor 的既定规则（tests/fixtures/gate 的 d8/e6 场景就是它，
# VENDOR.json 锁了字节）。改语料语义 = 改上游 gate 规则，必须先在
# truetailor 落地再同步。因此本契约作为**编辑器产出约束**留在 app 侧，
# 不进入 parity 链；上游等价规则在 P0 报告里登记为 handoff。
# ---------------------------------------------------------------------------
_SKILLS_SECTION_RE = re.compile(r"技能|skill", re.IGNORECASE)
_BULLET_ENTRY_RE = re.compile(r"^\s*(?:[-•▪●○◦·∙‣*]|\d+(?:[.、)]))\s+")
_SKILLS_GROWTH_REASON = (
    "已拦截：技能清单只能改写已有条目，不能新增（JD 术语不等于你的能力）"
)
_MISSING_KEYWORD_REASON = (
    "已拦截：JD 缺口术语在简历原文中无依据（不得把岗位要求写成已有能力）"
)


def _bullet_entry_count(text: str) -> int:
    """Count bullet entries in a block; plain text counts as a single entry."""
    marked = [
        line
        for line in (text or "").splitlines()
        if _BULLET_ENTRY_RE.match(line)
    ]
    if marked:
        return len(marked)
    return 1 if (text or "").strip() else 0


def _skills_entry_growth(diff: DiffItem) -> bool:
    """Whether a diff grows a skills list beyond its source entry count."""
    if diff.type not in {"modify", "add"}:
        return False
    if not _SKILLS_SECTION_RE.search(diff.section or ""):
        return False
    return _bullet_entry_count(diff.proposed) > _bullet_entry_count(diff.original)


def _gap_missing_keywords(gap_report_text: str | dict | None) -> list[str]:
    """Return the gap report's missing_keywords, accepting JSON or a dict."""
    if isinstance(gap_report_text, dict):
        data = gap_report_text
    else:
        try:
            data = _json.loads(gap_report_text or "{}")
        except (ValueError, TypeError):
            return []
    if not isinstance(data, dict):
        return []
    value = data.get("missing_keywords")
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _keyword_present(text: str, keyword: str) -> bool:
    """Case-insensitive term match; Latin tokens need token boundaries."""
    haystack = (text or "").lower()
    needle = (keyword or "").strip().lower()
    if not needle:
        return False
    if re.search(r"[\u4e00-\u9fff]", needle):
        return needle in haystack
    if re.fullmatch(r"[a-z0-9]+", needle):
        return (
            re.search(
                rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])",
                haystack,
            )
            is not None
        )
    return needle in haystack


def _filter_gap_report_for_editor(
    gap_report_text: str | dict | None, resume_text: str
) -> str:
    """Keep only gap directions backed by the resume before editing.

    The app's gap analyzer uses `missing_keywords` for true JD gaps, while the
    upstream gate treats the same key as a resume-supported allowlist. Filtering
    here keeps the upstream gate contract untouched and prevents true gaps from
    entering either the editor prompt or `_gap_support_text`.

    Since #166, a supported keyword is usable only when its
    `supported_keyword_evidence` quote can be located in the resume. Missing
    evidence fails closed: the keyword is removed rather than letting the model
    invent an anchor.
    """
    if isinstance(gap_report_text, dict):
        data = dict(gap_report_text)
    else:
        try:
            data = _json.loads(gap_report_text or "{}")
        except (ValueError, TypeError):
            return gap_report_text if isinstance(gap_report_text, str) else ""
        if not isinstance(data, dict):
            return gap_report_text if isinstance(gap_report_text, str) else ""
        data = dict(data)
    missing = data.get("missing_keywords")
    if isinstance(missing, list):
        data["missing_keywords"] = [
            str(keyword)
            for keyword in missing
            if str(keyword).strip()
            and _keyword_present(resume_text, str(keyword))
        ]

    supported = data.get("supported_keywords")
    raw_evidence = data.get("supported_keyword_evidence")
    evidence = raw_evidence if isinstance(raw_evidence, dict) else {}
    if isinstance(supported, list):
        kept, kept_evidence = anchored_supported_keywords(
            supported, evidence, resume_text
        )
        data["supported_keywords"] = kept
        data["supported_keyword_evidence"] = kept_evidence
    return _json.dumps(data, ensure_ascii=False)


def _gap_report_data(gap_report_text: str | dict | None) -> dict:
    """Return a structured gap report payload, or an empty dict if malformed."""
    if isinstance(gap_report_text, dict):
        return dict(gap_report_text)
    try:
        data = _json.loads(gap_report_text or "{}")
    except (ValueError, TypeError):
        return {}
    return dict(data) if isinstance(data, dict) else {}


def _no_safe_rewrite_reason(
    gap_report_text: str | dict | None,
    editor_gap_report: str,
) -> str | None:
    """Explain why a gap cannot be rewritten without adding unsupported facts."""
    raw = _gap_report_data(gap_report_text)
    editor = _gap_report_data(editor_gap_report)
    if (
        editor.get("supported_keywords")
        or editor.get("misaligned_emphasis")
        or editor.get("strength_matches")
    ):
        return None
    if not (raw.get("supported_keywords") or raw.get("missing_keywords")):
        return None
    return (
        "岗位存在能力或经历缺口，但没有可在简历原文中逐字定位的证据，"
        "因此没有安全改写依据。"
    )


def _missing_keyword_violation(
    diff: DiffItem,
    resume_text: str,
    gap_report_text: str | dict | None,
) -> str | None:
    """Return a missing keyword copied into proposed without resume support.

    `missing_keywords` is the JD-side gap list. It is legitimate rewrite
    direction, never evidence that the candidate already has the term. This
    app-side guard closes the gap where the upstream allowlist lets those
    terms through the content check.
    """
    if diff.type not in {"modify", "add"} or not diff.proposed:
        return None
    for keyword in _gap_missing_keywords(gap_report_text):
        if not _keyword_present(diff.proposed, keyword):
            continue
        if _keyword_present(resume_text, keyword):
            continue
        if _keyword_present(diff.original, keyword):
            continue
        return keyword
    return None


def _apply_editor_output_contract(
    diffs: list[DiffItem],
    invalid_diffs: list[DiffItem],
    *,
    resume_text: str = "",
    gap_report_text: str | dict | None = None,
) -> list[DiffItem]:
    """Demote skills-list growth from usable diffs to blocked ones (#163).

    Mutates the moved diffs (state/reason) and appends them to
    ``invalid_diffs``, mirroring how the content check reports a block so the
    UI projection shows the same「已拦截」shape.
    """
    kept: list[DiffItem] = []
    for diff in diffs:
        growth = _skills_entry_growth(diff)
        missing_keyword = _missing_keyword_violation(
            diff, resume_text, gap_report_text
        )
        if not growth and not missing_keyword:
            kept.append(diff)
            continue
        diff.provenance_state = "fabricated"
        diff.confidence = "low"
        reasons: list[str] = []
        if growth:
            reasons.append(_SKILLS_GROWTH_REASON)
        if missing_keyword:
            reasons.append(
                f"{_MISSING_KEYWORD_REASON}；命中术语：{missing_keyword}"
            )
        diff.reason = (
            (f"{diff.reason}；" if diff.reason else "") + "；".join(reasons)
        )
        invalid_diffs.append(diff)
    return kept


_SECTION_SPAN_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:个人(?:信息|简介)|教育(?:背景|经历)|工作经历|"
    r"项目(?:经历|经验)|专业技能|技能清单|证书|荣誉|自我评价|"
    r"summary|education|work\s+experience|projects?|skills|"
    r"certifications?|awards?)\s*[:：]?\s*$",
    re.IGNORECASE,
)


def _locate_section_span(
    heading: str, resume_text: str
) -> tuple[int, int] | None:
    """Return the [start, end) span of a section's CONTENT in the resume.

    Finds the heading line (exact match, ignoring markdown markers and
    trailing colon), then returns the span of everything AFTER that heading
    line up to the next heading (or the end of the document). The heading
    line itself is excluded so a section-level accept replaces content only
    and never deletes the heading. Returns None when the heading is absent.
    """
    target = heading.strip().lstrip("#").strip().rstrip(":：").strip()
    if not target:
        return None
    lines = (resume_text or "").splitlines()
    start_line = -1
    for index, raw in enumerate(lines):
        candidate = raw.strip().lstrip("#").strip().rstrip(":：").strip()
        if candidate == target:
            start_line = index
            break
    if start_line < 0:
        return None
    start = sum(len(line) + 1 for line in lines[: start_line + 1])
    end = len(resume_text)
    for index in range(start_line + 1, len(lines)):
        raw = lines[index].strip()
        if _SECTION_SPAN_RE.match(raw):
            end = sum(len(line) + 1 for line in lines[:index])
            break
    return (start, end)


def derive_section_diffs(
    tailored: TailoredResume,
    resume_text: str,
) -> list[DiffItem]:
    """Build coarse section-level diffs when the model returned no bullet diffs.

    Whole-document editors sometimes return ``sections`` (a full rewrite of
    changed chapters) but omit the ``diffs`` array entirely — previously
    that rendered as a "succeeded" alignment with zero actionable advice
    (2026-08-30 diagnosis: 大模型应用开发工程师 diffs=0/invalid=0 with a
    draft). This converts each changed section into one accept-able modify
    diff, provenance-verified against the actual resume span.
    """
    if tailored.diffs:
        return tailored.diffs
    if tailored.invalid_diffs:
        # P0（2026-09-06 安全审查 #75）：strict 门把全部 diffs 过滤成
        # invalid 时（invalid_diffs 非空），整章派生会把未校验的 sections
        # 重写包装成 verified ——「模型越幻觉越容易触发」的确定性绕过放大器。
        # 仅当模型真的没给 diffs（invalid_diffs 为空）才允许章节派生。
        return []
    derived: list[DiffItem] = []
    for heading, new_text in (tailored.sections or {}).items():
        span = _locate_section_span(heading, resume_text)
        if span is None:
            continue
        original = resume_text[span[0] : span[1]].strip()
        proposed = str(new_text or "").strip()
        if not original or not proposed or original == proposed:
            continue
        derived.append(
            DiffItem(
                diff_id=uuid.uuid4().hex,
                section=heading,
                type="modify",
                original=original,
                proposed=proposed,
                reason="按差距报告整体改写该章节",
                confidence="medium",
                provenance=original,
                provenance_quote=original,
                source_span=span,
                provenance_state="verified",
            )
        )
    return derived


def tailor_resume(
    client: LLMClient,
    resume_text: str,
    gap_report_text: str,
    granularity: str = "medium",
    prompt_focus: str = "balanced",
    custom_prompt: str = "",
) -> TailoredResume:
    """Rewrite resume to close gaps. Every diff carries provenance."""
    guide = GRANULARITY_GUIDES.get(granularity)
    if guide is None:
        raise ValueError(
            f"Invalid granularity: {granularity}; expected "
            "fine, medium, or coarse"
        )
    focus_guide = PROMPT_FOCUS_GUIDES.get(prompt_focus)
    if focus_guide is None:
        raise ValueError(
            f"Invalid prompt_focus: {prompt_focus}; expected "
            "balanced, quantified, or skills"
        )
    editor_gap_report = _filter_gap_report_for_editor(
        gap_report_text, resume_text
    )
    no_safe_reason = _no_safe_rewrite_reason(
        gap_report_text, editor_gap_report
    )
    if no_safe_reason:
        return TailoredResume(
            no_safe_rewrite=True,
            no_safe_rewrite_reason=no_safe_reason,
        )
    user = f"Resume:\n{resume_text}\n\nGap Report:\n{editor_gap_report}"
    system = f"{TAILOR_PROMPT}\n\n{guide}\n\n{focus_guide}"
    custom = (custom_prompt or "").strip()
    if custom:
        system += (
            f"\n\nUSER REQUIREMENTS:\n{custom}\n\n"
            "The user requirements above may only prioritize, reorder, "
            "rephrase, or re-emphasize facts already present in the original "
            "resume. They may never instruct you to invent, infer, or "
            "fabricate skills, experience, metrics, tools, or any other fact "
            "not present in the original resume."
        )
    result = _structured_or_json(client, system, user, TailoredResumeSchema)
    # P1-4（2026-09-06 安全审查）：fail-closed——未显式声明 strict_provenance
    # 的 client（鸭子类型/mock）一律按 strict 处理；真实 OpenAIClient 本就
    # 默认 True（llm.py）。
    strict_provenance = bool(getattr(client, "strict_provenance", True))
    diffs, invalid_diffs = gate_diff_items(
        result.get("diffs", []),
        resume_text,
        _gap_support_text(editor_gap_report),
        strict_provenance=strict_provenance,
        prompt_focus=prompt_focus,
    )
    diffs = _apply_editor_output_contract(
        diffs,
        invalid_diffs,
        resume_text=resume_text,
        gap_report_text=gap_report_text,
    )
    return TailoredResume(
        sections=result.get("sections", {}),
        diffs=diffs,
        invalid_diffs=invalid_diffs,
    )


def rewrite_bullet(
    client: LLMClient,
    original: str,
    instruction: str,
    jd_context: str | None = None,
    cache=None,
    tenant: str = "default",
    model: str | None = None,
) -> DiffItem:
    """Rewrite one resume bullet with a whitelisted instruction."""
    if instruction not in BULLET_INSTRUCTIONS:
        raise ValueError(
            f"Invalid instruction: {instruction}; expected "
            "quantified, high_concurrency, or concise"
        )
    original = (original or "").strip()
    if not original:
        raise ValueError("Original bullet is required")
    resolved_model = model or getattr(client, "model", "default")
    content = f"{instruction}\n{original}\n{jd_context or ''}"
    if cache is not None:
        cached = cache.get(
            tenant,
            resolved_model,
            BULLET_REWRITE_PROMPT_VERSION,
            content,
        )
        if cached is not None:
            diff = DiffItem(
                diff_id=uuid.uuid4().hex,
                type="modify",
                original=original,
                proposed=str(cached.get("proposed") or ""),
                reason=str(cached.get("reason") or ""),
                confidence="high",
                provenance=original,
                provenance_quote=original,
                source_span=(0, len(original)),
            )
            # P0（#76）：缓存产物同样过内容级校验，编造内容不得标 verified。
            # ADR-0061 / #165：jd_context 只留在 prompt 里，不再充当内容许可。
            unsupported = _unsupported_content(diff.proposed, original)
            if unsupported:
                _mark_unsupported(diff, unsupported)
            else:
                diff.provenance_state = "verified"
            return diff

    system = BULLET_REWRITE_PROMPT
    user = (
        f"Original bullet:\n{original}\n\n"
        f"Instruction: {BULLET_INSTRUCTIONS[instruction]}\n\n"
        f"JD context:\n{jd_context or '(none)'}"
    )
    result = _structured_or_json(
        client,
        system,
        user,
        DiffItemSchema,
        model=resolved_model,
    )
    proposed = str(result.get("proposed") or "").strip()
    diff = DiffItem(
        diff_id=uuid.uuid4().hex,
        type="modify",
        original=original,
        proposed=proposed,
        reason=str(result.get("reason") or "").strip(),
        confidence="high",
        provenance=original,
        provenance_quote=original,
        source_span=(0, len(original)),
    )
    # P0（#76）：重写产物过内容级校验后才能标 verified；改写铁律是
    # 「只应用指令到已有事实上」，proposed 中出现 original/JD 语料都
    # 支撑不了的数字或专名即视为编造。
    # ADR-0061 / #165：jd_context 只留在 prompt 里，不再充当内容许可；
    # proposed 的新术语必须能在原 bullet 里找到依据。
    unsupported = _unsupported_content(proposed, original)
    if unsupported:
        _mark_unsupported(diff, unsupported)
    else:
        diff.provenance_state = "verified"
    # 量化/高并发指令：提醒「指标待补」落在 reason，不进 proposed 正文
    # （2026-10-26 P0 成效审计）。
    if instruction in {"quantified", "high_concurrency"}:
        _note_metric_confirmation(diff)
    if cache is not None and diff.provenance_state == "verified":
        cache.put(
            tenant,
            resolved_model,
            BULLET_REWRITE_PROMPT_VERSION,
            content,
            {"proposed": diff.proposed, "reason": diff.reason},
        )
    return diff


# ---------------------------------------------------------------------------
# Bullet-level map-reduce editor (Phase 2, ADR-0032)
# ---------------------------------------------------------------------------

_SECTION_HEADING_MR_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:个人(?:信息|简介)|教育(?:背景|经历)|工作经历|"
    r"项目(?:经历|经验)|专业技能|技能清单|证书|荣誉|自我评价|"
    r"summary|education|work\s+experience|projects?|skills|"
    r"certifications?|awards?)\s*[:：]?\s*$",
    re.IGNORECASE,
)
_BULLET_MR_RE = re.compile(
    r"^\s*(?:[-•▪●○◦·∙‣]|\d+(?:[.、)])|[*])\s+"
)


def split_resume_units(resume_text: str) -> list[dict]:
    """Split a resume into ordered atomic lines for per-bullet editing.

    Each entry is ``{"kind": "heading"|"bullet"|"text", "section": str,
    "text": str}``. Section tracks the nearest preceding heading so bullets
    can be grouped back into ``sections`` for reassembly.
    """
    units: list[dict] = []
    section = ""
    for raw in (resume_text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if _SECTION_HEADING_MR_RE.match(line):
            section = line.lstrip("#").strip()
            units.append({"kind": "heading", "section": section, "text": line})
        elif _BULLET_MR_RE.match(raw):
            bullet_text = _BULLET_MR_RE.sub("", raw).strip()
            units.append({"kind": "bullet", "section": section, "text": bullet_text})
        else:
            units.append({"kind": "text", "section": section, "text": line})
    return units


def _focus_phrases(gap_report: dict) -> list[str]:
    phrases: list[str] = []
    for key in ("supported_keywords", "misaligned_emphasis", "business_scenarios"):
        for item in (gap_report.get(key) or []):
            if isinstance(item, str) and item.strip():
                phrases.append(item.strip())
    evidence = gap_report.get("supported_keyword_evidence")
    if isinstance(evidence, dict):
        for item in evidence.values():
            if isinstance(item, str) and item.strip():
                phrases.append(item.strip())
    return phrases


def _pick_bullet_instruction(granularity: str, prompt_focus: str) -> str:
    if prompt_focus == "quantified":
        return "quantified"
    if prompt_focus == "skills":
        return "high_concurrency"
    return "concise" if granularity == "fine" else "high_concurrency"


def _resolve_bullet_span(original: str, resume_text: str) -> tuple[int, int] | None:
    if not original:
        return None
    start = resume_text.find(original)
    if start < 0:
        return None
    return (start, start + len(original))


def _rewrite_bullet_with_span(
    client: LLMClient,
    original: str,
    resume_text: str,
    section: str,
    instruction: str,
    jd_context: str,
) -> DiffItem:
    diff = rewrite_bullet(
        client,
        original,
        instruction,
        jd_context=jd_context,
    )
    diff.section = section
    span = _resolve_bullet_span(original, resume_text)
    if span is not None:
        diff.source_span = span
    return diff


def _try_rewrite_bullet(
    client: LLMClient,
    original: str,
    resume_text: str,
    section: str,
    instruction: str,
    jd_context: str,
) -> DiffItem:
    """Rewrite one bullet, degrading to a failed DiffItem instead of raising.

    A failed bullet is kept as an ``invalid_diff`` so Phase 4 can offer
    per-item retry without failing the whole map-reduce run.
    """
    try:
        return _rewrite_bullet_with_span(
            client, original, resume_text, section, instruction, jd_context
        )
    except Exception as exc:  # noqa: BLE001 - degrade per bullet
        return DiffItem(
            diff_id=uuid.uuid4().hex,
            section=section,
            type="modify",
            original=original,
            proposed="",
            reason=f"生成失败，可单条重试: {str(exc)[:80]}",
            confidence="low",
            provenance=original,
            provenance_quote="",
            source_span=_resolve_bullet_span(original, resume_text),
            provenance_state="missing",
        )


def tailor_resume_map_reduce(
    client: LLMClient,
    resume_text: str,
    gap_report_text: str,
    granularity: str = "medium",
    prompt_focus: str = "balanced",
    custom_prompt: str = "",
    jd_context: str = "",
    parallel: bool = True,
    whole_doc_fallback: bool = True,
) -> TailoredResume:
    """Rewrite a resume bullet-by-bullet, concurrent where safe (ADR-0032).

    Only bullets that relate to the gap report are sent to the model (small,
    stable per-bullet calls). Non-targeted bullets pass through verbatim and
    sections are reassembled deterministically. A single bullet failure is
    recorded as an ``invalid_diff`` (for Phase 4 per-item retry) instead of
    failing the whole run; when every targeted bullet fails the map-reduce
    falls back to whole-document editing so the callers' role fallback still
    has a stable output. Pass ``whole_doc_fallback=False`` for local nodes:
    the whole-document contract cannot finish inside the editor deadline on
    a small local model, so the fallback there is a guaranteed timeout.
    """
    if granularity not in GRANULARITY_GUIDES:
        raise ValueError(
            f"Invalid granularity: {granularity}; expected fine, medium, or coarse"
        )
    instruction = _pick_bullet_instruction(granularity, prompt_focus)
    editor_gap_report = _filter_gap_report_for_editor(
        gap_report_text, resume_text
    )
    no_safe_reason = _no_safe_rewrite_reason(
        gap_report_text, editor_gap_report
    )
    if no_safe_reason:
        return TailoredResume(
            no_safe_rewrite=True,
            no_safe_rewrite_reason=no_safe_reason,
        )
    try:
        gap_report = _json.loads(editor_gap_report or "{}")
    except (ValueError, TypeError):
        gap_report = {}
    focus = _focus_phrases(gap_report)
    # ADR-0061: only the caller's explicit prompt summary is allowed here.
    # Never fall back to a gap-report field, which may contain legacy raw JD.
    jd_context = (jd_context or "").strip()

    units = split_resume_units(resume_text)
    bullets = [u for u in units if u["kind"] == "bullet"]
    if not bullets:
        # No atomic bullets to rewrite; fall back to whole-document editing.
        return tailor_resume(
            client,
            resume_text,
            gap_report_text,
            granularity=granularity,
            prompt_focus=prompt_focus,
            custom_prompt=custom_prompt,
        )

    focus_lower = [f.lower() for f in focus]

    def _is_target(bullet: dict) -> bool:
        text_lower = bullet["text"].lower()
        return any(f and f in text_lower for f in focus_lower)

    targets = [b for b in bullets if _is_target(b)]
    if not targets:
        # Fall back to the first bullet of the first experience/project/skill
        # section so the editor always yields at least one actionable diff.
        prefer = next(
            (
                section
                for name in ("工作经历", "项目经历", "项目经验", "专业技能",
                             "work experience", "projects", "skills")
                for u in units
                if u["kind"] == "bullet"
                for section in [u["section"]]
                if name.lower() == section.lower()
            ),
            None,
        )
        pool = (
            [b for b in bullets if b["section"] == prefer]
            if prefer
            else bullets
        )
        targets = pool[:1]

    if not parallel or len(targets) <= 1:
        rewrites = [
            _try_rewrite_bullet(
                client, b["text"], resume_text, b["section"],
                instruction, jd_context,
            )
            for b in targets
        ]
    else:
        # P1-3（2026-09-06 安全审查）：ThreadPoolExecutor 不传播 contextvars，
        # 工作线程读到空租户 → LLM 调用静默逃逸租户计量与熔断。父线程为
        # 每个任务复制一份上下文快照（同一 Context 对象不可跨线程并发 run）。
        snapshots = [contextvars.copy_context() for _ in targets]
        with ThreadPoolExecutor(max_workers=min(4, len(targets))) as pool:
            rewrites = list(
                pool.map(
                    lambda pair: pair[0].run(
                        _try_rewrite_bullet,
                        client, pair[1]["text"], resume_text, pair[1]["section"],
                        instruction, jd_context,
                    ),
                    zip(snapshots, targets),
                )
            )

    diffs: list[DiffItem] = []
    invalid_diffs: list[DiffItem] = []
    accepted: set[str] = set()
    for diff in rewrites:
        # 编辑器产出约束（#163）：技能清单增长在此处就拦下——既不进 usable，
        # 也不写回 sections（否则被拦的内容仍会出现在重组后的章节里）。
        growth = _skills_entry_growth(diff)
        missing_keyword = _missing_keyword_violation(
            diff, resume_text, gap_report_text
        )
        if (
            diff.proposed
            and diff.proposed.strip()
            and diff.provenance_state != "fabricated"
            and not growth
            and not missing_keyword
        ):
            accepted.add(diff.original)
            diffs.append(diff)
        else:
            diff.confidence = "low"
            if diff.provenance_state == "fabricated":
                # 内容级校验拦截（#76）：保留「已拦截：…」原因，不冒充生成失败。
                diff.reason = (diff.reason or "") + " [可单条重试]"
            elif growth:
                diff.provenance_state = "fabricated"
                diff.reason = (
                    (diff.reason or "") + _SKILLS_GROWTH_REASON + " [可单条重试]"
                )
            elif missing_keyword:
                diff.provenance_state = "fabricated"
                diff.reason = (
                    (diff.reason or "")
                    + _MISSING_KEYWORD_REASON
                    + f"；命中术语：{missing_keyword}"
                    + " [可单条重试]"
                )
            else:
                diff.provenance_state = "missing"
                diff.reason = (diff.reason or "") + " [生成失败，可单条重试]"
            invalid_diffs.append(diff)

    # Reassemble sections: targeted bullets replaced with proposed text,
    # everything else preserved verbatim; headings/text pass through.
    sections: dict[str, list[str]] = {}
    for unit in units:
        key = unit["section"] or "摘要"
        if unit["kind"] == "bullet" and unit["text"] in accepted:
            proposed = next(
                (d.proposed for d in rewrites if d.original == unit["text"]),
                unit["text"],
            )
            sections.setdefault(key, []).append(proposed)
        else:
            sections.setdefault(key, []).append(unit["text"])

    if not diffs:
        if whole_doc_fallback:
            # Every targeted bullet failed: fall back to whole-document
            # editing so role-level fallback / callers still get a coherent
            # result.
            return tailor_resume(
                client,
                resume_text,
                gap_report_text,
                granularity=granularity,
                prompt_focus=prompt_focus,
                custom_prompt=custom_prompt,
            )
        # Local nodes (whole_doc_fallback=False): the whole-document editor
        # cannot finish inside the editor deadline on a small local model,
        # so keep the honest partial result — invalid_diffs carry
        # 「生成失败，可单条重试」 instead of burning the deadline twice on
        # a fallback that can only end in timeout.
        return TailoredResume(
            sections={k: "\n".join(v) for k, v in sections.items()},
            diffs=[],
            invalid_diffs=invalid_diffs,
        )

    return TailoredResume(
        sections={k: "\n".join(v) for k, v in sections.items()},
        diffs=diffs,
        invalid_diffs=invalid_diffs,
    )
