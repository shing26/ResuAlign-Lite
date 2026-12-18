"""ADR-0067: applications are the spine, bound to a final-draft version."""

from __future__ import annotations

import pytest

from resualign.job_library import JobLibraryStore, StatusTransitionError
from resualign.store_base import UserStoreError

TENANT = "t1"


def _store(tmp_path) -> JobLibraryStore:
    return JobLibraryStore(db_path=tmp_path / "jobs.db")


def _job(store: JobLibraryStore) -> dict:
    return store.create_job(TENANT, title="后端工程师", jd_text="Java 后端")


def test_record_application_without_final_draft_is_unbound(tmp_path):
    store = _store(tmp_path)
    job = _job(store)
    row = store.upsert_job_application(TENANT, job["job_id"], channel="官网")
    assert row["version_id"] is None
    assert row["final_draft_version"] == 0
    assert row["draft_sha256"] == ""
    assert row["status"] == "applied"
    projected = store.get_job(TENANT, job["job_id"])
    assert projected["status"] == "已投递"
    assert projected["applied_at"]


def test_record_application_binds_version_and_projects_state(tmp_path):
    store = _store(tmp_path)
    job = _job(store)
    saved = store.save_final_draft(TENANT, job["job_id"], "定稿正文", accepted_diff_ids=["d1"])

    row = store.upsert_job_application(
        TENANT, job["job_id"], channel="官网", applied_at="2026-10-28", notes="内推码"
    )
    assert row["version_id"] == saved["version_id"]
    assert row["final_draft_version"] == 1
    assert row["draft_sha256"] == saved["sha256"]
    assert row["channel"] == "官网"
    assert row["status"] == "applied"

    projected = store.get_job(TENANT, job["job_id"])
    assert projected["applied_at"] == "2026-10-28"
    assert projected["status"] == "已投递"

    again = store.upsert_job_application(TENANT, job["job_id"], channel="平台")
    assert again["application_id"] == row["application_id"]
    assert again["channel"] == "平台"
    assert len(store.list_job_applications(TENANT)) == 1


def test_outcome_moves_projection_status(tmp_path):
    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿")
    store.upsert_job_application(TENANT, job["job_id"], channel="官网")

    row = store.update_job_application_outcome(
        TENANT, job["job_id"], "interview", outcome_at="2026-11-02"
    )
    assert row["status"] == "interview"
    assert row["outcome_at"] == "2026-11-02"
    assert store.get_job(TENANT, job["job_id"])["status"] == "面试中"

    with pytest.raises(UserStoreError):
        store.update_job_application_outcome(TENANT, job["job_id"], "bogus")


def test_timeline_orders_events(tmp_path):
    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "第一版")
    store.save_final_draft(TENANT, job["job_id"], "第二版")
    store.upsert_job_application(TENANT, job["job_id"], channel="官网")
    store.update_job_application_outcome(TENANT, job["job_id"], "offer")

    timeline = store.job_timeline(TENANT, job["job_id"])
    kinds = [event["kind"] for event in timeline["events"]]
    assert kinds[0] == "created"
    assert kinds.count("final_draft") == 2
    assert "application" in kinds
    assert "outcome" in kinds
    assert kinds.index("final_draft") < kinds.index("application") < kinds.index("outcome")
    timestamps = [event["at"] for event in timeline["events"]]
    assert timestamps == sorted(timestamps)

    assert store.job_timeline(TENANT, "missing") is None


@pytest.mark.parametrize("target", ["applied", "interview"])
def test_revive_never_delivered_withdrawn_is_rejected_at_store(tmp_path, target):
    """Issue #226 (Q2=A): the guard lives in the store, before any write."""
    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿正文")
    withdrawn = store.update_job(
        TENANT, job["job_id"], status="withdrawn", rejected_at="2026-12-01"
    )
    assert withdrawn["status"] == "withdrawn"
    assert store.get_job_application(TENANT, job["job_id"]) is None

    with pytest.raises(StatusTransitionError):
        store.update_job(TENANT, job["job_id"], status=target, revive=True)

    current = store.get_job(TENANT, job["job_id"])
    assert current["status"] == "withdrawn"
    assert current["applied_at"] is None
    assert current["rejected_at"] == "2026-12-01"
    assert store.get_job_application(TENANT, job["job_id"]) is None
    assert store.list_job_applications(TENANT) == []
    assert store.list_application_snapshots(TENANT, job["job_id"]) == []


@pytest.mark.parametrize("target", ["applied", "interview"])
def test_revive_delivered_withdrawn_is_allowed_at_store(tmp_path, target):
    """Issue #226: an existing application is a genuine delivery fact."""
    store = _store(tmp_path)
    job = _job(store)
    store.upsert_job_application(TENANT, job["job_id"], channel="官网")
    store.update_job_application_outcome(TENANT, job["job_id"], "withdrawn")
    store.update_job(
        TENANT, job["job_id"], status="withdrawn", rejected_at="2026-12-01"
    )
    assert (
        store.get_job_application(TENANT, job["job_id"])["status"]
        == "withdrawn"
    )

    revived = store.update_job(
        TENANT, job["job_id"], status=target, revive=True
    )
    assert revived["status"] == target
    assert revived["rejected_at"] == "2026-12-01"
    assert store.get_job_application(TENANT, job["job_id"]) is not None
    assert len(store.list_job_applications(TENANT)) == 1


def test_funnel_counts(tmp_path):
    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿", accepted_diff_ids=["d1", "d2"])
    store.upsert_job_application(TENANT, job["job_id"], channel="官网")
    counts = store.application_funnel_counts(TENANT)
    assert counts["jobs"] == 1
    assert counts["drafts"] == 1
    assert counts["versions"] == 1
    assert counts["accepted_diffs"] == 2
    assert counts["applications"] == 1


def test_funnel_counts_extended_keys_empty_store(tmp_path):
    """B29-B (#161-A): empty store returns zero for old and new keys."""
    store = _store(tmp_path)
    counts = store.application_funnel_counts(TENANT)
    assert counts == {
        "jobs": 0,
        "aligned": 0,
        "usable": 0,
        "drafts": 0,
        "versions": 0,
        "accepted_diffs": 0,
        "applications": 0,
        "started": 0,
        "reason_no_safe_rewrite": 0,
        "reason_model_failed": 0,
        "reason_no_gap": 0,
    }


def test_funnel_counts_extended_keys_keep_existing_values(tmp_path):
    """B29-B (#161-A): started + reason_* aggregate persisted facts only."""
    store = _store(tmp_path)
    ok_job = store.create_job(TENANT, title="A", jd_text="Java 后端 A")
    nsr_job = store.create_job(TENANT, title="B", jd_text="Java 后端 B")
    mf_job = store.create_job(TENANT, title="C", jd_text="Java 后端 C")
    ng_job = store.create_job(TENANT, title="D", jd_text="Java 后端 D")

    store.save_alignment(
        TENANT,
        ok_job["job_id"],
        diffs=[{"diff_id": "d1"}],
        alignment_status="succeeded",
    )
    store.save_alignment(
        TENANT,
        nsr_job["job_id"],
        diffs=[],
        usable_diffs=0,
        alignment_status="failed",
        alignment_reason="no_safe_rewrite",
    )
    store.save_alignment(
        TENANT,
        mf_job["job_id"],
        diffs=[],
        usable_diffs=0,
        alignment_status="failed",
        alignment_reason="model_failed",
    )
    store.save_alignment(
        TENANT,
        ng_job["job_id"],
        diffs=[],
        usable_diffs=0,
        alignment_status="succeeded",
        alignment_reason="no_gap",
    )
    store.record_alignment_run(TENANT)
    store.record_alignment_run(TENANT)
    store.record_alignment_run(TENANT)
    store.save_final_draft(
        TENANT, ok_job["job_id"], "定稿", accepted_diff_ids=["d1", "d2"]
    )
    store.upsert_job_application(TENANT, ok_job["job_id"], channel="官网")

    counts = store.application_funnel_counts(TENANT)
    # Existing 7 keys keep their exact semantics/values.
    assert counts["jobs"] == 4
    assert counts["aligned"] == 2
    assert counts["usable"] == 1
    assert counts["drafts"] == 1
    assert counts["versions"] == 1
    assert counts["accepted_diffs"] == 2
    assert counts["applications"] == 1
    # New visibility keys.
    assert counts["started"] == 3
    assert counts["reason_no_safe_rewrite"] == 1
    assert counts["reason_model_failed"] == 1
    assert counts["reason_no_gap"] == 1


# --- B20-A (item 1): store-level guards for never-delivered closed terminals ---


@pytest.mark.parametrize("target", ["applied", "interview"])
def test_non_revive_withdrawn_delivered_target_without_fact_is_rejected_at_store(
    tmp_path, target
):
    """B20-A AC1/AC2: direct store call is rejected before any persistence."""
    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿正文")
    withdrawn = store.update_job(
        TENANT, job["job_id"], status="withdrawn", rejected_at="2026-12-01"
    )
    assert withdrawn["status"] == "withdrawn"
    assert store.get_job_application(TENANT, job["job_id"]) is None

    with pytest.raises(StatusTransitionError) as excinfo:
        store.update_job(TENANT, job["job_id"], status=target, revive=False)
    detail = str(excinfo.value)
    assert "从未投递" in detail
    assert "记录投递" in detail

    current = store.get_job(TENANT, job["job_id"])
    assert current["status"] == "withdrawn"
    assert current["applied_at"] is None
    assert current["rejected_at"] == "2026-12-01"
    assert store.get_job_application(TENANT, job["job_id"]) is None
    assert store.list_job_applications(TENANT) == []
    assert store.list_application_snapshots(TENANT, job["job_id"]) == []


def test_applied_at_only_on_never_delivered_withdrawn_is_rejected_at_store(tmp_path):
    """B20-A AC1/AC2 (Q2=A): applied_at-only is guarded at the store too."""
    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿正文")
    withdrawn = store.update_job(
        TENANT, job["job_id"], status="withdrawn", rejected_at="2026-12-01"
    )
    assert withdrawn["status"] == "withdrawn"
    assert store.get_job_application(TENANT, job["job_id"]) is None

    with pytest.raises(StatusTransitionError) as excinfo:
        store.update_job(TENANT, job["job_id"], applied_at="2026-11-01")
    detail = str(excinfo.value)
    assert "从未投递" in detail
    assert "记录投递" in detail

    current = store.get_job(TENANT, job["job_id"])
    assert current["status"] == "withdrawn"
    assert current["applied_at"] is None
    assert current["rejected_at"] == "2026-12-01"
    assert store.get_job_application(TENANT, job["job_id"]) is None
    assert store.list_job_applications(TENANT) == []
    assert store.list_application_snapshots(TENANT, job["job_id"]) == []


@pytest.mark.parametrize(
    "action",
    ["applied", "interview", "revive_applied", "applied_at"],
)
def test_dirty_rejected_without_application_is_rejected_at_store(tmp_path, action):
    """B20-A Q3=A: rejected dirty rows without a delivery fact take the same guard."""
    import sqlite3

    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿正文")
    store.update_job(
        TENANT, job["job_id"], status="withdrawn", rejected_at="2026-12-01"
    )
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE library_jobs SET status = 'rejected' "
            "WHERE job_id = ? AND tenant_id = ?",
            (job["job_id"], TENANT),
        )
        conn.commit()
    assert store.get_job_application(TENANT, job["job_id"]) is None

    kwargs = {
        "applied": {"status": "applied", "revive": False},
        "interview": {"status": "interview", "revive": False},
        "revive_applied": {"status": "applied", "revive": True},
        "applied_at": {"applied_at": "2026-11-01"},
    }[action]
    with pytest.raises(StatusTransitionError) as excinfo:
        store.update_job(TENANT, job["job_id"], **kwargs)
    detail = str(excinfo.value)
    assert "从未投递" in detail
    assert "记录投递" in detail

    current = store.get_job(TENANT, job["job_id"])
    assert current["status"] == "rejected"
    assert current["applied_at"] is None
    assert current["rejected_at"] == "2026-12-01"
    assert store.get_job_application(TENANT, job["job_id"]) is None
    assert store.list_job_applications(TENANT) == []
    assert store.list_application_snapshots(TENANT, job["job_id"]) == []


@pytest.mark.parametrize("payload", [{"applied_at": ""}, {"applied_at": None}])
def test_applied_at_clear_on_never_delivered_withdrawn_is_allowed_at_store(
    tmp_path, payload
):
    """B20-A AC5: clearing applied_at is not a delivery and stays allowed."""
    store = _store(tmp_path)
    job = _job(store)
    store.update_job(
        TENANT, job["job_id"], status="withdrawn", rejected_at="2026-12-01"
    )
    cleared = store.update_job(TENANT, job["job_id"], **payload)
    assert cleared["status"] == "withdrawn"
    assert cleared["applied_at"] is None
    assert cleared["rejected_at"] == "2026-12-01"
    assert store.get_job_application(TENANT, job["job_id"]) is None
    assert store.list_job_applications(TENANT) == []


# --- B20-D (item 4): store-level bulk guard for never-delivered closed terminals ---


@pytest.mark.parametrize("target", ["applied", "interview", "offer"])
def test_bulk_update_status_rejects_closed_terminal_without_fact_at_store(
    tmp_path, target
):
    """B20-D Q1=A/Q2=A/Q3=A/Q4=A: bulk rejects before any write or snapshot."""
    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿正文")
    withdrawn = store.update_job(
        TENANT, job["job_id"], status="withdrawn", rejected_at="2026-12-01"
    )
    assert withdrawn["status"] == "withdrawn"
    assert store.get_job_application(TENANT, job["job_id"]) is None

    results = store.bulk_update_status(TENANT, [job["job_id"]], target)
    assert len(results) == 1
    item = results[0]
    assert item["job_id"] == job["job_id"]
    assert item["updated"] is False
    assert item["status"] == "conflict"
    assert item["job"]["status"] == "withdrawn"
    assert "从未投递" in item["error"]
    assert "记录投递" in item["error"]

    current = store.get_job(TENANT, job["job_id"])
    assert current["status"] == "withdrawn"
    assert current["applied_at"] is None
    assert current["rejected_at"] == "2026-12-01"
    assert store.get_job_application(TENANT, job["job_id"]) is None
    assert store.list_job_applications(TENANT) == []
    assert store.list_application_snapshots(TENANT, job["job_id"]) == []


def test_bulk_update_status_dirty_rejected_without_fact_is_conflict_at_store(
    tmp_path,
):
    """B20-D Q3=A: existing rejected guard keeps blocking dirty rows."""
    import sqlite3

    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿正文")
    store.update_job(
        TENANT, job["job_id"], status="withdrawn", rejected_at="2026-12-01"
    )
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE library_jobs SET status = 'rejected' "
            "WHERE job_id = ? AND tenant_id = ?",
            (job["job_id"], TENANT),
        )
        conn.commit()

    for target in ("applied", "interview", "offer"):
        results = store.bulk_update_status(TENANT, [job["job_id"]], target)
        assert results[0]["updated"] is False
        assert results[0]["status"] == "conflict"
    current = store.get_job(TENANT, job["job_id"])
    assert current["status"] == "rejected"
    assert store.get_job_application(TENANT, job["job_id"]) is None
    assert store.list_application_snapshots(TENANT, job["job_id"]) == []


# --- B20-B (item 2): store-level alignment of terminal applications ---


@pytest.mark.parametrize("terminal", ["withdrawn", "offer", "rejected"])
def test_upsert_job_application_aligns_terminal_status_after_revive_at_store(
    tmp_path, terminal
):
    """B20-B Q1=A/Q2=A/Q3=A/Q5=A: upsert aligns the terminal fact source."""
    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿正文")
    store.upsert_job_application(
        TENANT, job["job_id"], channel="官网", applied_at="2026-11-01"
    )
    store.update_job_application_outcome(
        TENANT, job["job_id"], terminal, outcome_at="2026-11-20"
    )
    store.update_job(TENANT, job["job_id"], status="applied", revive=True)

    row = store.upsert_job_application(TENANT, job["job_id"])
    assert row["status"] == "applied"
    assert row["applied_at"] == "2026-11-01"
    assert row["outcome_at"] == "2026-11-20"
    assert row["channel"] == "官网"
    assert len(store.list_job_applications(TENANT)) == 1


@pytest.mark.parametrize("terminal", ["withdrawn", "offer", "rejected"])
def test_sync_job_application_status_applied_aligns_after_revive_at_store(
    tmp_path, terminal
):
    """B20-B Q1=A: the sync path shares the same alignment predicate."""
    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿正文")
    store.upsert_job_application(
        TENANT, job["job_id"], channel="官网", applied_at="2026-11-01"
    )
    store.update_job_application_outcome(
        TENANT, job["job_id"], terminal, outcome_at="2026-11-20"
    )
    store.update_job(TENANT, job["job_id"], status="applied", revive=True)

    row = store.sync_job_application_status(TENANT, job["job_id"], "applied")
    assert row is not None
    assert row["status"] == "applied"
    assert row["applied_at"] == "2026-11-01"
    assert row["outcome_at"] == "2026-11-20"
    assert row["channel"] == "官网"
    assert len(store.list_job_applications(TENANT)) == 1


def test_upsert_job_application_preserves_applied_at_without_explicit_date(tmp_path):
    """B20-B Q3=A: a refresh with no explicit date keeps the original date."""
    store = _store(tmp_path)
    job = _job(store)
    first = store.upsert_job_application(
        TENANT, job["job_id"], channel="官网", applied_at="2026-10-28"
    )
    again = store.upsert_job_application(TENANT, job["job_id"], channel="平台")
    assert again["application_id"] == first["application_id"]
    assert again["channel"] == "平台"
    assert again["applied_at"] == "2026-10-28"
    assert len(store.list_job_applications(TENANT)) == 1


def test_upsert_job_application_preserves_channel_when_not_provided(tmp_path):
    """B20-B Q5=A: a refresh without a channel keeps the recorded channel."""
    store = _store(tmp_path)
    job = _job(store)
    first = store.upsert_job_application(
        TENANT, job["job_id"], channel="官网", applied_at="2026-10-28"
    )
    again = store.upsert_job_application(TENANT, job["job_id"])
    assert again["application_id"] == first["application_id"]
    assert again["channel"] == "官网"
    assert again["applied_at"] == "2026-10-28"


@pytest.mark.parametrize("terminal", ["withdrawn", "offer"])
def test_upsert_job_application_does_not_align_when_job_stays_terminal(
    tmp_path, terminal
):
    """B20-B Q2=A: non-revive append-only leaves the terminal status alone."""
    from resualign.job_library import canonical_status

    store = _store(tmp_path)
    job = _job(store)
    store.save_final_draft(TENANT, job["job_id"], "定稿正文")
    store.upsert_job_application(
        TENANT, job["job_id"], channel="官网", applied_at="2026-11-01"
    )
    store.update_job_application_outcome(
        TENANT, job["job_id"], terminal, outcome_at="2026-11-20"
    )
    store.update_job(TENANT, job["job_id"], status="applied", revive=False)
    current = store.get_job(TENANT, job["job_id"])
    assert canonical_status(current["status"]) == terminal

    again = store.upsert_job_application(TENANT, job["job_id"])
    assert again["status"] == terminal
    assert again["applied_at"] == "2026-11-01"
    assert again["channel"] == "官网"
    assert len(store.list_job_applications(TENANT)) == 1
