"""Tests for the ADR-0065 ranking benchmark sheet import gate."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "benchmarks" / "resume_ranking_benchmark.py"

COLUMNS = [
    "序号",
    "job_id",
    "标题",
    "公司",
    "城市",
    "岗位族",
    "岗位要求摘要",
    "JD摘要(前160字)",
    "简历A相关(0/1)",
    "简历B相关(0/1)",
    "备注",
]

PROXY_NOTE = "proxy 预填，未人工复核"
PROXY_HINT = "这是 proxy 草稿不是人工标注；确要用请加 --allow-proxy-draft"


def _write_fixture(tmp_path: Path, draft_rows=(), invalid_row=None):
    sheet = tmp_path / "annotation-sheet.csv"
    with sheet.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        for index in range(1, 41):
            label_a = "1" if index % 2 else "0"
            label_b = "0" if index % 3 else "1"
            if index == invalid_row:
                label_a = "2"
            note = ""
            if index in draft_rows:
                # 首尾空白必须被 strip，仍算草稿行
                note = "  " + PROXY_NOTE + "  "
            writer.writerow(
                [
                    index,
                    "job-%03d" % index,
                    "标题 %d" % index,
                    "公司",
                    "深圳",
                    "后端",
                    "要求：Java",
                    "JD 摘要",
                    label_a,
                    label_b,
                    note,
                ]
            )

    meta = tmp_path / "annotation-meta.json"
    meta.write_text(
        json.dumps(
            {
                "resume_a": {"id": "resume-a", "title": "简历 A"},
                "resume_b": {"id": "resume-b", "title": "简历 B"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return sheet, meta


def _run_import(sheet: Path, meta: Path, labels: Path, *extra: str):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--import-sheet",
            str(sheet),
            "--meta",
            str(meta),
            "--labels",
            str(labels),
            *extra,
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def test_human_sheet_imports_normally(tmp_path):
    sheet, meta = _write_fixture(tmp_path)
    labels = tmp_path / "resume_job_labels.json"

    result = _run_import(sheet, meta, labels)

    assert result.returncode == 0, result.stderr
    data = json.loads(labels.read_text(encoding="utf-8"))
    assert len(data["items"]) == 40
    assert "proxy" not in result.stdout


def test_proxy_draft_rejected_without_flag(tmp_path):
    sheet, meta = _write_fixture(tmp_path, draft_rows={2, 5, 7})
    labels = tmp_path / "resume_job_labels.json"

    result = _run_import(sheet, meta, labels)

    assert result.returncode != 0
    assert "拒绝导入：3 行备注为 proxy 草稿" in result.stderr
    assert "前 3 个序号：2、5、7" in result.stderr
    assert PROXY_HINT in result.stderr
    assert not labels.exists()
    assert "labels:" not in result.stdout


def test_proxy_draft_allowed_with_flag(tmp_path):
    sheet, meta = _write_fixture(tmp_path, draft_rows={2, 5, 7})
    labels = tmp_path / "resume_job_labels.json"

    result = _run_import(sheet, meta, labels, "--allow-proxy-draft")

    assert result.returncode == 0, result.stderr
    assert (
        "已按草稿导入 3 行，标签含 proxy 推断，不可作为人工标注证据"
        in result.stdout
    )
    data = json.loads(labels.read_text(encoding="utf-8"))
    assert len(data["items"]) == 40


def test_invalid_label_cell_still_rejected(tmp_path):
    sheet, meta = _write_fixture(tmp_path, invalid_row=4)
    labels = tmp_path / "resume_job_labels.json"

    result = _run_import(sheet, meta, labels)

    assert result.returncode != 0
    assert "annotation incomplete" in result.stderr
    assert "expected 0/1" in result.stderr
    assert not labels.exists()
