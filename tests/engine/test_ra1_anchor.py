"""RA-1: gate evidence is bound to the project block that owns the diff.

Two chains must agree: the stdlib ``gate.verdict`` (vendored upstream) and the
app's live ``tailor.gate_diff_items``. Golden fixtures stay untouched and keep
their 21 documented verdicts; the new cases below prove the narrowing and the
UNKNOWN-anchor fallback.
"""

import hashlib
import json
from pathlib import Path

import pytest

from resualign import gate
from resualign.engine.tailor import _anchor_project_block, gate_diff_items
from resualign.resume_optimize import extract_project_modules

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "gate"

SETS = {
    "zh": {
        "resume": "resume.md",
        "diffs": "diffs.json",
        "allowlist": "allowlist.json",
        "expected": "expected.json",
    },
    "en": {
        "resume": "resume.en.md",
        "diffs": "diffs.en.json",
        "allowlist": "allowlist.en.json",
        "expected": "expected.en.json",
    },
}


def _load_set(label: str) -> dict:
    names = SETS[label]
    return {
        "resume_text": (FIXTURES / names["resume"]).read_text(encoding="utf-8"),
        "diffs": json.loads((FIXTURES / names["diffs"]).read_text(encoding="utf-8")),
        "allowlist": gate.allowlist_corpus(
            (FIXTURES / names["allowlist"]).read_text(encoding="utf-8")
        ),
        "expected": json.loads(
            (FIXTURES / names["expected"]).read_text(encoding="utf-8")
        ),
    }


def _app_verdict(item: dict, resume_text: str, jd_support: str) -> tuple[str, str]:
    """Drive the real app chain plus the A2 noop filter (same as test_gate.py)."""
    from resualign.api.services.jobs import _is_noop_diff

    diffs, invalid = gate_diff_items([item], resume_text, jd_support)
    if invalid:
        state = invalid[0].provenance_state
        return "blocked", "fabricated" if state == "fabricated" else "missing"
    if _is_noop_diff(
        {
            "type": diffs[0].type,
            "original": diffs[0].original,
            "proposed": diffs[0].proposed,
        }
    ):
        return "blocked", "noop"
    return "usable", "verified"


def _diff(**overrides) -> dict:
    item = {
        "diff_id": "ra1-case",
        "type": "modify",
        "original": "",
        "proposed": "",
        "provenance_quote": "",
    }
    item.update(overrides)
    return item


CROSS_RESUME = """# 张三 - 后端工程师

## 项目经历

### 订单中台
- 主导订单服务重构，支撑日均 500 万订单
- 使用 Kafka 做异步解耦

### 推荐平台
- 搭建特征平台，服务推荐模型
- 使用 Flink 做实时计算，覆盖 2 亿样本
"""

FALLBACK_RESUME = """# 李四 - 数据工程师

## 技能
- 熟练使用 Kafka 与 Redis

## 项目经历

### 数据管道
- 搭建离线数据管道，支撑日均 500 万订单
"""


class TestAC1CrossProjectNumber:
    def test_both_chains_block_a_number_from_another_block(self):
        item = _diff(
            original="搭建特征平台，服务推荐模型",
            proposed="搭建特征平台，支撑日均 500 万订单，服务推荐模型",
            provenance_quote="搭建特征平台，服务推荐模型",
        )
        got = gate.verdict(item, CROSS_RESUME)
        assert (got["verdict"], got["reason"]) == ("blocked", "fabricated")
        assert "number 500" in got["detail"]

        app = _app_verdict(item, CROSS_RESUME, "")
        assert app == ("blocked", "fabricated")
        _, invalid = gate_diff_items([item], CROSS_RESUME, "")
        assert invalid[0].provenance_state == "fabricated"
        assert "500" in invalid[0].reason


class TestAC2CrossProjectEntity:
    def test_both_chains_block_an_entity_from_another_block(self):
        item = _diff(
            original="搭建特征平台，服务推荐模型",
            proposed="搭建特征平台，使用 Kafka 做异步解耦，服务推荐模型",
            provenance_quote="搭建特征平台，服务推荐模型",
        )
        got = gate.verdict(item, CROSS_RESUME)
        assert (got["verdict"], got["reason"]) == ("blocked", "fabricated")
        assert "term Kafka" in got["detail"]

        app = _app_verdict(item, CROSS_RESUME, "")
        assert app == ("blocked", "fabricated")
        _, invalid = gate_diff_items([item], CROSS_RESUME, "")
        assert "Kafka" in invalid[0].reason


class TestAC3SameBlockAndAllowlist:
    @pytest.mark.parametrize(
        ("original", "proposed"),
        [
            (
                "主导订单服务重构，支撑日均 500 万订单",
                "重构订单服务，支撑日均 500 万订单，保障稳定运行",
            ),
            ("使用 Kafka 做异步解耦", "使用 Kafka 完成异步解耦"),
        ],
        ids=["same-block-number", "same-block-entity"],
    )
    def test_same_block_evidence_stays_usable_in_both_chains(self, original, proposed):
        item = _diff(original=original, proposed=proposed, provenance_quote=original)
        assert gate.verdict(item, CROSS_RESUME)["verdict"] == "usable"
        assert _app_verdict(item, CROSS_RESUME, "") == ("usable", "verified")

    def test_d8_d11_d12_keep_their_allowlist_verdicts(self):
        data = _load_set("zh")
        by_id = {d["diff_id"]: d for d in data["diffs"]}
        expected = {
            "d8-allowlist-term": ("usable", "verified"),
            "d11-missing-keyword-not-a-rewrite-source": ("blocked", "fabricated"),
            "d12-jd-context-is-not-a-license": ("blocked", "fabricated"),
        }
        for diff_id, want in expected.items():
            got = gate.verdict(by_id[diff_id], data["resume_text"], data["allowlist"])
            assert (got["verdict"], got["reason"]) == want, diff_id
            assert (
                _app_verdict(
                    by_id[diff_id], data["resume_text"], data["allowlist"]
                )
                == want
            ), diff_id


class TestAC4GoldenScenarios:
    @pytest.mark.parametrize("label", sorted(SETS))
    def test_all_21_scenarios_match_expected_and_each_other(self, label):
        data = _load_set(label)
        report = gate.run_gate(
            data["diffs"], data["resume_text"], data["allowlist"]
        )
        results = {r["diff_id"]: r for r in report["results"]}
        for exp in data["expected"]["expectations"]:
            got = results[exp["diff_id"]]
            assert got["verdict"] == exp["verdict"], exp["diff_id"]
            assert got["reason"] == exp["reason"], exp["diff_id"]
            assert bool(got["salvaged"]) == exp["salvaged"], exp["diff_id"]
            item = next(d for d in data["diffs"] if d["diff_id"] == exp["diff_id"])
            assert _app_verdict(
                item, data["resume_text"], data["allowlist"]
            ) == (got["verdict"], got["reason"]), exp["diff_id"]
        summary = data["expected"]["summary"]
        assert len(report["results"]) == summary["diffs"]
        assert report["usable"] == summary["usable"]
        assert report["blocked"] == summary["blocked"]

    def test_golden_fixture_files_are_untouched(self):
        manifest = json.loads((FIXTURES / "VENDOR.json").read_text(encoding="utf-8"))
        assert sum(
            len(_load_set(label)["expected"]["expectations"]) for label in SETS
        ) == 21
        for rel, digest in manifest["files"].items():
            if "fixtures/gate" not in rel.replace("\\", "/"):
                continue
            path = FIXTURES.parents[2] / rel
            actual = hashlib.sha256(
                path.read_bytes().replace(b"\r\n", b"\n")
            ).hexdigest()
            assert actual == digest, rel


class TestAC5UnknownAnchorFallback:
    def test_non_project_original_keeps_whole_resume_behavior(self):
        original = "熟练使用 Kafka 与 Redis"
        item = _diff(
            original=original,
            proposed="熟练使用 Kafka 与 Redis 搭建缓存，支撑日均 500 万订单",
            provenance_quote=original,
        )
        blocks = extract_project_modules(FALLBACK_RESUME)
        assert gate._anchor_block(FALLBACK_RESUME, original, "") is None
        assert _anchor_project_block(blocks, original, "") is None
        assert gate.verdict(item, FALLBACK_RESUME)["verdict"] == "usable"
        assert _app_verdict(item, FALLBACK_RESUME, "") == ("usable", "verified")


class TestAC6AddAnchor:
    def test_empty_original_resolves_the_provenance_block_in_both_splitters(self):
        provenance = "搭建特征平台，服务推荐模型"
        blocks = extract_project_modules(CROSS_RESUME)
        assert gate._anchor_block(CROSS_RESUME, "", provenance) == blocks[1][
            "original"
        ]
        assert _anchor_project_block(blocks, "", provenance) == blocks[1]["original"]

    def test_empty_original_add_still_blocks_before_content_check(self):
        item = _diff(
            type="add",
            original="",
            proposed="搭建特征平台，服务推荐模型",
            provenance_quote="搭建特征平台，服务推荐模型",
        )
        assert gate.verdict(item, CROSS_RESUME)["reason"] == "missing"
        assert _app_verdict(item, CROSS_RESUME, "") == ("blocked", "missing")

    def test_same_block_add_is_usable_in_both_chains(self):
        item = _diff(
            type="add",
            original="搭建特征平台，服务推荐模型",
            proposed="搭建特征平台，服务推荐模型，覆盖 2 亿样本",
            provenance_quote="搭建特征平台，服务推荐模型",
        )
        assert gate.verdict(item, CROSS_RESUME)["verdict"] == "usable"
        assert _app_verdict(item, CROSS_RESUME, "") == ("usable", "verified")

    def test_cross_block_add_is_blocked_in_both_chains(self):
        item = _diff(
            type="add",
            original="搭建特征平台，服务推荐模型",
            proposed="搭建特征平台，支撑日均 500 万订单，服务推荐模型",
            provenance_quote="搭建特征平台，服务推荐模型",
        )
        got = gate.verdict(item, CROSS_RESUME)
        assert (got["verdict"], got["reason"]) == ("blocked", "fabricated")
        assert "number 500" in got["detail"]
        assert _app_verdict(item, CROSS_RESUME, "") == ("blocked", "fabricated")


class TestAC7ParityAndSplitterLock:
    @pytest.mark.parametrize(
        "item",
        [
            _diff(
                original="搭建特征平台，服务推荐模型",
                proposed="搭建特征平台，支撑日均 500 万订单，服务推荐模型",
                provenance_quote="搭建特征平台，服务推荐模型",
            ),
            _diff(
                original="搭建特征平台，服务推荐模型",
                proposed="搭建特征平台，使用 Kafka 做异步解耦，服务推荐模型",
                provenance_quote="搭建特征平台，服务推荐模型",
            ),
            _diff(
                original="主导订单服务重构，支撑日均 500 万订单",
                proposed="重构订单服务，支撑日均 500 万订单",
                provenance_quote="主导订单服务重构，支撑日均 500 万订单",
            ),
            _diff(
                type="add",
                original="搭建特征平台，服务推荐模型",
                proposed="搭建特征平台，服务推荐模型，覆盖 2 亿样本",
                provenance_quote="搭建特征平台，服务推荐模型",
            ),
            _diff(
                type="add",
                original="搭建特征平台，服务推荐模型",
                proposed="搭建特征平台，支撑日均 500 万订单，服务推荐模型",
                provenance_quote="搭建特征平台，服务推荐模型",
            ),
            _diff(
                original="熟练使用 Kafka 与 Redis",
                proposed="熟练使用 Kafka 与 Redis 搭建缓存，支撑日均 500 万订单",
                provenance_quote="熟练使用 Kafka 与 Redis",
            ),
        ],
        ids=[
            "cross-number",
            "cross-entity",
            "same-block",
            "add-same-block",
            "add-cross-block",
            "fallback",
        ],
    )
    def test_new_cases_are_parity(self, item):
        resume = (
            FALLBACK_RESUME
            if item["original"] == "熟练使用 Kafka 与 Redis"
            else CROSS_RESUME
        )
        got = gate.verdict(item, resume)
        assert (got["verdict"], got["reason"]) == _app_verdict(item, resume, "")

    @pytest.mark.parametrize(
        "text",
        [
            (FIXTURES / "resume.md").read_text(encoding="utf-8"),
            (FIXTURES / "resume.en.md").read_text(encoding="utf-8"),
            "",
            "just some text\n- bullet",
            "## 项目经历\n### 甲\n- 一\n\n### 乙\n- 二\n\n## 工作经历\n### 丙\n- 三\n",
            "## 项目经历\n### 智能客服系统\n2023.01 - 2023.06\n- 要点\n",
            "## Experience\n### Acme - Dev (2020-2021)\n- Built it\n\n"
            "### Beta - Dev (2019-2020)\n- Ran it\n",
        ],
        ids=[
            "zh-fixture",
            "en-fixture",
            "empty",
            "no-heading",
            "multi-entry",
            "date-merge",
            "english-experience",
        ],
    )
    def test_project_block_splitter_matches_resume_optimize(self, text):
        assert gate._project_blocks(text) == extract_project_modules(text)
