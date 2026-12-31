from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.jobs import JobRegistry
from resualign.workspace import (
    _MASTER_RESUME_SCHEMA,
    MasterResumeStore,
    UserStore,
)
from tests.conftest import fake_password

client = TestClient(app)
_auth_cache = None

CONTENT_V1 = (
    "# Summary\nAlex\n\n"
    "## Projects\n\n"
    "### Alpha\n- Alpha fact\n\n"
    "### Beta\n- Beta fact\n\n"
    "## Skills\nPython\n"
)


@pytest.fixture(autouse=True)
def temp_stores(tmp_path):
    global _auth_cache
    saved = {
        "registry": api_module._registry,
        "users": api_module._users,
        "resumes": api_module._resumes,
        "jobs": api_module._jobs,
        "settings_store": api_module._settings_store,
        "personal_mode": api_module._PERSONAL_MODE,
        "payloads": api_module._payloads,
    }
    db_path = tmp_path / "resume-library-api.db"
    api_module._registry = JobRegistry(db_path=db_path)
    api_module._users = UserStore(db_path=db_path)
    api_module._resumes = MasterResumeStore(db_path=db_path)
    api_module._jobs = api_module.JobLibraryStore(db_path=db_path)
    api_module._settings_store = api_module.SettingsStore(db_path=db_path)
    api_module._PERSONAL_MODE = False
    api_module._payloads = {}
    _auth_cache = None
    yield
    for name, value in saved.items():
        setattr(api_module, name, value)
    _auth_cache = None


def _headers(email: str = "library@example.com") -> dict[str, str]:
    global _auth_cache
    if email == "library@example.com" and _auth_cache is not None:
        return _auth_cache
    client.post(
        "/api/auth/signup",
        json={"email": email, "password": fake_password("library-pass")},
    )
    token = client.post(
        "/api/auth/login",
        json={"email": email, "password": fake_password("library-pass")},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    if email == "library@example.com":
        _auth_cache = headers
    return headers


def _source(content: str = CONTENT_V1) -> dict:
    response = client.post(
        "/api/master-resumes",
        json={"title": "Master", "content": content},
        headers=_headers(),
    )
    assert response.status_code == 201
    return response.json()


def _direction(name: str = "Custom") -> dict:
    response = client.post(
        "/api/resume-directions",
        json={"name": name, "description": "custom direction"},
        headers=_headers(),
    )
    assert response.status_code == 201
    return response.json()


def _projects(source_id: str) -> list[dict]:
    response = client.get(
        f"/api/master-resumes/{source_id}/projects", headers=_headers()
    )
    assert response.status_code == 200
    return response.json()["projects"]


def _variant(
    source_id: str,
    direction_id: str,
    selected_projects: list[dict],
    *,
    rules: list[dict] | None = None,
    sync_mode: str = "auto",
) -> dict:
    response = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction_id,
            "source_resume_id": source_id,
            "name": "Custom variant",
            "selected_projects": selected_projects,
            "project_rules": rules or [],
            "sync_mode": sync_mode,
        },
        headers=_headers(),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_direction_crud_order_conflict_and_tenant_isolation():
    one = _direction("One")
    two = _direction("Two")
    response = client.post(
        "/api/resume-directions",
        json={"name": "  one  "},
        headers=_headers(),
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "direction_name_conflict"

    reordered = client.put(
        "/api/resume-directions/order",
        json={"direction_ids": [two["direction_id"], one["direction_id"]]},
        headers=_headers(),
    )
    assert reordered.status_code == 200
    assert [
        item["direction_id"] for item in reordered.json()["directions"]
    ] == [two["direction_id"], one["direction_id"]]
    invalid = client.put(
        "/api/resume-directions/order",
        json={"direction_ids": [two["direction_id"]]},
        headers=_headers(),
    )
    assert invalid.status_code == 422
    assert invalid.json()["detail"]["code"] == "invalid_direction_order"

    other = client.get(
        "/api/resume-directions", headers=_headers("other@example.com")
    )
    assert other.json()["directions"] == []
    hidden = client.patch(
        f"/api/resume-directions/{one['direction_id']}",
        json={"name": "stolen"},
        headers=_headers("other@example.com"),
    )
    assert hidden.status_code == 404

    archived = client.delete(
        f"/api/resume-directions/{one['direction_id']}",
        headers=_headers(),
    )
    assert archived.status_code == 204
    assert all(
        item["direction_id"] != one["direction_id"]
        for item in client.get(
            "/api/resume-directions", headers=_headers()
        ).json()["directions"]
    )


def test_variant_selects_and_reorders_exact_projects_without_llm():
    source = _source()
    projects = _projects(source["resume_id"])
    assert [item["title"] for item in projects] == ["Alpha", "Beta"]
    direction = _direction()
    rules = [
        {"text": "put business impact first"},
        {"text": "keep metrics factual"},
    ]

    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        [projects[1], projects[0]],
        rules=rules,
    )
    carrier = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert carrier["kind"] == "variant"
    content = carrier["content"]
    assert content.index("### Beta") < content.index("### Alpha")
    assert "- Beta fact" in content
    assert "- Alpha fact" in content
    assert content.endswith("## Skills\nPython\n")
    assert [item["project_key"] for item in variant["selected_projects"]] == [
        projects[1]["project_key"],
        projects[0]["project_key"],
    ]
    assert [item["text"] for item in variant["project_rules"]] == [
        "put business impact first",
        "keep metrics factual",
    ]
    assert variant["available_projects"]
    assert len(client.get("/api/master-resumes", headers=_headers()).json()) == 1
    assert len(
        client.get(
            "/api/master-resumes?include_variants=true", headers=_headers()
        ).json()
    ) == 2

    synced = client.post(
        f"/api/resume-variants/{variant['resume_id']}/sync",
        headers=_headers(),
    )
    assert synced.status_code == 200
    assert synced.json()["changed"] is False
    assert synced.json()["variant"]["current_version"] == 1


def test_auto_sync_appends_only_on_content_change_and_preserves_rules():
    source = _source()
    projects = _projects(source["resume_id"])
    direction = _direction()
    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        projects,
        rules=[{"text": "never rewrite this"}],
        sync_mode="auto",
    )
    changed_source = CONTENT_V1.replace("Alex", "Alex Updated")
    updated = client.patch(
        f"/api/master-resumes/{source['resume_id']}",
        json={"content": changed_source},
        headers=_headers(),
    )
    assert updated.status_code == 200
    detail = client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()
    assert detail["current_version"] == 2
    assert detail["source_version"] == 2
    assert detail["sync_state"] == "current"
    assert [rule["text"] for rule in detail["project_rules"]] == [
        "never rewrite this"
    ]
    carrier = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert carrier["content"].startswith("# Summary\nAlex Updated\n")


def test_manual_mode_marks_stale_and_manual_sync_resolves_it():
    source = _source()
    projects = _projects(source["resume_id"])
    direction = _direction()
    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        projects,
        sync_mode="manual",
    )
    client.patch(
        f"/api/master-resumes/{source['resume_id']}",
        json={"content": CONTENT_V1.replace("Alex", "Manual Alex")},
        headers=_headers(),
    )
    stale = client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()
    assert stale["sync_state"] == "stale"
    assert stale["current_version"] == 1
    synced = client.post(
        f"/api/resume-variants/{variant['resume_id']}/sync",
        headers=_headers(),
    ).json()
    assert synced["variant"]["sync_state"] == "current"
    assert synced["variant"]["current_version"] == 2
    assert synced["changed"] is True


def test_unmatched_project_key_needs_review_and_keeps_last_content():
    source = _source()
    projects = _projects(source["resume_id"])
    direction = _direction()
    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        [projects[0]],
    )
    before = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()["content"]
    altered = CONTENT_V1.replace("- Alpha fact", "- Alpha changed fact")
    client.patch(
        f"/api/master-resumes/{source['resume_id']}",
        json={"content": altered},
        headers=_headers(),
    )
    detail = client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()
    assert detail["sync_state"] == "needs_review"
    assert "未匹配项目键" in detail["sync_error"]
    assert detail["current_version"] == 1
    after = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()["content"]
    assert after == before


def test_variant_is_read_only_and_referenced_source_delete_requires_detach():
    source = _source()
    projects = _projects(source["resume_id"])
    direction = _direction()
    variant = _variant(source["resume_id"], direction["direction_id"], projects)

    edit = client.patch(
        f"/api/master-resumes/{variant['resume_id']}",
        json={"content": "manual override"},
        headers=_headers(),
    )
    assert edit.status_code == 409
    assert edit.json()["detail"]["code"] == "variant_content_read_only"
    assert "方向版本" in edit.json()["detail"]["reason"]
    assert "定向版本" not in edit.json()["detail"]["reason"]
    rollback = client.post(
        f"/api/master-resumes/{variant['resume_id']}/rollback",
        json={"version": 1},
        headers=_headers(),
    )
    assert rollback.status_code == 409
    assert rollback.json()["detail"]["code"] == "variant_content_read_only"
    assert "方向版本" in rollback.json()["detail"]["reason"]
    assert "定向版本" not in rollback.json()["detail"]["reason"]

    blocked = client.delete(
        f"/api/master-resumes/{source['resume_id']}", headers=_headers()
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "source_in_use"
    assert "方向版本" in blocked.json()["detail"]["reason"]
    assert "定向版本" not in blocked.json()["detail"]["reason"]
    assert variant["resume_id"] in blocked.json()["detail"]["fields"][
        "variant_ids"
    ]

    detached = client.post(
        f"/api/resume-variants/{variant['resume_id']}/detach-source",
        headers=_headers(),
    )
    assert detached.status_code == 200
    assert detached.json()["source_resume_id"] is None
    assert detached.json()["sync_state"] == "source_missing"
    assert client.delete(
        f"/api/master-resumes/{source['resume_id']}", headers=_headers()
    ).status_code == 204
    preserved = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert preserved["current_version"] == 1
    assert "Alpha fact" in preserved["content"]


def test_rule_and_selection_limits_are_structured_422_errors():
    source = _source()
    direction = _direction()
    response = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "project_rules": [{"text": f"r{i}"} for i in range(4)],
        },
        headers=_headers(),
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_rules"
    bad_project = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "selected_projects": [{"project_key": "missing"}],
        },
        headers=_headers(),
    )
    assert bad_project.status_code == 422
    assert bad_project.json()["detail"]["code"] == "project_key_unresolved"

    other_get = client.get(
        f"/api/master-resumes/{source['resume_id']}/projects",
        headers=_headers("other@example.com"),
    )
    assert other_get.status_code == 404
    assert other_get.json()["detail"]["code"] == "source_resume_not_found"


def test_explicit_source_and_constraint_errors_are_structured():
    source = _source()
    direction = _direction("Main")
    other_direction = _direction("Other")
    projects = _projects(source["resume_id"])
    variant = _variant(
        source["resume_id"], direction["direction_id"], [projects[0]]
    )

    duplicate_direction = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "name": "Second",
        },
        headers=_headers(),
    )
    assert duplicate_direction.status_code == 409
    assert (
        duplicate_direction.json()["detail"]["code"]
        == "direction_has_active_variant"
    )

    variant_source = client.post(
        "/api/resume-variants",
        json={
            "direction_id": other_direction["direction_id"],
            "source_resume_id": variant["resume_id"],
        },
        headers=_headers(),
    )
    assert variant_source.status_code == 422
    assert (
        variant_source.json()["detail"]["code"]
        == "source_resume_required"
    )
    assert variant_source.json()["request_id"]

    missing_source = client.post(
        "/api/resume-variants",
        json={
            "direction_id": other_direction["direction_id"],
        },
        headers=_headers(),
    )
    assert missing_source.status_code == 422
    assert (
        missing_source.json()["detail"]["code"] == "source_resume_required"
    )
    assert missing_source.json()["request_id"]

    empty_rebind = client.post(
        f"/api/resume-variants/{variant['resume_id']}/rebind-source",
        json={},
        headers=_headers(),
    )
    assert empty_rebind.status_code == 422
    assert (
        empty_rebind.json()["detail"]["code"] == "source_resume_required"
    )
    assert empty_rebind.json()["request_id"]

    too_many_projects = client.post(
        "/api/resume-variants",
        json={
            "direction_id": other_direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "selected_projects": [
                {"project_key": f"p{index}"} for index in range(4)
            ],
        },
        headers=_headers(),
    )
    assert too_many_projects.status_code == 422
    assert (
        too_many_projects.json()["detail"]["code"]
        == "invalid_project_selection"
    )

    duplicate_projects = client.post(
        "/api/resume-variants",
        json={
            "direction_id": other_direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "selected_projects": [projects[0], projects[0]],
        },
        headers=_headers(),
    )
    assert duplicate_projects.status_code == 422
    assert (
        duplicate_projects.json()["detail"]["code"]
        == "invalid_project_selection"
    )

    bad_mode = client.post(
        "/api/resume-variants",
        json={
            "direction_id": other_direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "sync_mode": "sometimes",
        },
        headers=_headers(),
    )
    assert bad_mode.status_code == 422
    assert bad_mode.json()["detail"]["code"] == "invalid_sync_mode"

    duplicate_order = client.put(
        "/api/resume-directions/order",
        json={
            "direction_ids": [
                direction["direction_id"],
                direction["direction_id"],
            ]
        },
        headers=_headers(),
    )
    assert duplicate_order.status_code == 422
    assert duplicate_order.json()["detail"]["code"] == "invalid_direction_order"


def test_archived_variant_is_soft_hidden_and_operations_rejected():
    source = _source()
    direction = _direction()
    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        [],
        rules=[{"text": "keep me"}],
    )
    archived = client.delete(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    )
    assert archived.status_code == 204
    assert client.get(
        "/api/resume-variants", headers=_headers()
    ).json()["variants"] == []
    archived_list = client.get(
        "/api/resume-variants?include_archived=true", headers=_headers()
    ).json()["variants"]
    assert len(archived_list) == 1
    assert archived_list[0]["archived"] is True
    assert len(
        client.get("/api/master-resumes", headers=_headers()).json()
    ) == 1
    assert len(
        client.get(
            "/api/master-resumes?include_variants=true", headers=_headers()
        ).json()
    ) == 1

    detail = client.get(
        f"/api/resume-variants/{variant['resume_id']}",
        headers=_headers(),
    )
    assert detail.status_code == 200
    assert detail.json()["archived"] is True
    assert detail.json()["content"] == source["content"]
    assert detail.json()["project_rules"] == variant["project_rules"]

    for method, path, payload in [
        ("PATCH", f"/api/resume-variants/{variant['resume_id']}", {"name": "x"}),
        ("POST", f"/api/resume-variants/{variant['resume_id']}/sync", None),
        (
            "POST",
            f"/api/resume-variants/{variant['resume_id']}/detach-source",
            None,
        ),
        (
            "POST",
            f"/api/resume-variants/{variant['resume_id']}/rebind-source",
            {"source_resume_id": source["resume_id"]},
        ),
    ]:
        response = client.request(
            method, path, json=payload, headers=_headers()
        )
        assert response.status_code == 409, (method, path, response.text)
        assert response.json()["detail"]["code"] == "variant_archived"

    replacement = _variant(
        source["resume_id"],
        direction["direction_id"],
        [],
        rules=[{"text": "replacement"}],
    )
    assert replacement["resume_id"] != variant["resume_id"]


def test_auto_sync_after_rollback_and_optimize_apply():
    source = _source()
    projects = _projects(source["resume_id"])
    direction = _direction()
    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        [projects[0]],
        rules=[{"text": "never lose this rule"}],
        sync_mode="auto",
    )
    client.patch(
        f"/api/master-resumes/{source['resume_id']}",
        json={"content": CONTENT_V1.replace("Alex", "Alex v2")},
        headers=_headers(),
    )
    updated = client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()
    assert updated["current_version"] == 2
    assert "Alex v2" in updated["content"]

    rolled = client.post(
        f"/api/master-resumes/{source['resume_id']}/rollback",
        json={"version": 1},
        headers=_headers(),
    )
    assert rolled.status_code == 200
    after_rollback = client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()
    assert after_rollback["current_version"] == 3
    assert after_rollback["sync_state"] == "current"
    assert "Alex v2" not in after_rollback["content"]
    assert after_rollback["project_rules"] == [
        {
            "rule_id": variant["project_rules"][0]["rule_id"],
            "text": "never lose this rule",
            "project_key": "",
        }
    ]

    second_source = _source()
    second_direction = _direction("Second")
    second_variant = _variant(
        second_source["resume_id"],
        second_direction["direction_id"],
        [],
        rules=[{"text": "second rule"}],
        sync_mode="auto",
    )
    optimized = client.post(
        f"/api/master-resumes/{second_source['resume_id']}/optimize/apply",
        json={
            "items": [
                {
                    "module": "Projects",
                    "index": 0,
                    "optimized": "### Alpha\n- Alpha polished",
                }
            ]
        },
        headers=_headers(),
    )
    assert optimized.status_code == 200, optimized.text
    assert optimized.json()["applied_count"] == 1
    synced = client.get(
        f"/api/resume-variants/{second_variant['resume_id']}",
        headers=_headers(),
    ).json()
    assert synced["current_version"] == 2
    assert synced["sync_state"] == "current"
    assert "Alpha polished" in synced["content"]
    assert synced["project_rules"][0]["text"] == "second rule"


def test_variant_patch_name_updates_master_title_and_metadata():
    source = _source()
    direction = _direction()
    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        [],
        sync_mode="manual",
    )
    api_module._resumes._clock = lambda: 2000.0
    renamed = client.patch(
        f"/api/resume-variants/{variant['resume_id']}",
        json={"name": "  Renamed variant  "},
        headers=_headers(),
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Renamed variant"
    assert renamed.json()["current_version"] == 1
    assert renamed.json()["updated_at"] == 2000.0
    carrier = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert carrier["title"] == "Renamed variant"
    assert carrier["kind"] == "variant"


def test_manual_paused_selection_change_marks_stale_and_rule_preservation():
    source = _source()
    projects = _projects(source["resume_id"])
    direction = _direction()
    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        [projects[0]],
        rules=[{"text": "keep rule"}],
        sync_mode="manual",
    )
    client.patch(
        f"/api/master-resumes/{source['resume_id']}",
        json={"content": CONTENT_V1.replace("Alex", "Manual source")},
        headers=_headers(),
    )
    stale = client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()
    assert stale["sync_state"] == "stale"
    assert stale["current_version"] == 1

    patched = client.patch(
        f"/api/resume-variants/{variant['resume_id']}",
        json={
            "selected_projects": [projects[1]],
            "project_rules": [{"text": "keep rule"}],
        },
        headers=_headers(),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["sync_state"] == "stale"
    assert [
        item["project_key"]
        for item in patched.json()["selected_projects"]
    ] == [projects[1]["project_key"]]
    assert patched.json()["project_rules"][0]["text"] == "keep rule"

    synced = client.post(
        f"/api/resume-variants/{variant['resume_id']}/sync",
        headers=_headers(),
    ).json()
    assert synced["changed"] is True
    assert synced["variant"]["sync_state"] == "current"
    assert synced["variant"]["current_version"] == 2
    after_beta = client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()["content"]
    assert "Beta fact" in after_beta
    assert "Alpha fact" not in after_beta

    paused = client.patch(
        f"/api/resume-variants/{variant['resume_id']}",
        json={"sync_mode": "paused"},
        headers=_headers(),
    )
    assert paused.status_code == 200
    client.patch(
        f"/api/master-resumes/{source['resume_id']}",
        json={"content": CONTENT_V1.replace("Alex", "Paused source")},
        headers=_headers(),
    )
    assert client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()["sync_state"] == "stale"
    changed_selection = client.patch(
        f"/api/resume-variants/{variant['resume_id']}",
        json={"selected_projects": [projects[0]]},
        headers=_headers(),
    )
    assert changed_selection.status_code == 200
    assert changed_selection.json()["sync_state"] == "stale"
    manual = client.post(
        f"/api/resume-variants/{variant['resume_id']}/sync",
        headers=_headers(),
    ).json()
    assert manual["variant"]["sync_state"] == "current"
    assert manual["variant"]["project_rules"][0]["text"] == "keep rule"

    bad_mode = client.patch(
        f"/api/resume-variants/{variant['resume_id']}",
        json={"sync_mode": "unknown"},
        headers=_headers(),
    )
    assert bad_mode.status_code == 422
    assert bad_mode.json()["detail"]["code"] == "invalid_sync_mode"
    bad_selection = client.patch(
        f"/api/resume-variants/{variant['resume_id']}",
        json={
            "selected_projects": [
                {"project_key": f"p{index}"} for index in range(4)
            ]
        },
        headers=_headers(),
    )
    assert bad_selection.status_code == 422
    assert (
        bad_selection.json()["detail"]["code"]
        == "invalid_project_selection"
    )


def test_rebind_match_and_mismatch_then_detach():
    source_a = _source()
    source_b = _source(
        CONTENT_V1.replace("Alex", "Bob").replace(
            "- Alpha fact", "- Alpha altered"
        )
    )
    source_c = _source(CONTENT_V1.replace("Alex", "Cara"))
    projects = _projects(source_a["resume_id"])
    direction = _direction()
    variant = _variant(
        source_a["resume_id"],
        direction["direction_id"],
        [projects[0]],
        rules=[{"text": "rebind rule"}],
        sync_mode="manual",
    )
    before = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()["content"]

    mismatch = client.post(
        f"/api/resume-variants/{variant['resume_id']}/rebind-source",
        json={"source_resume_id": source_b["resume_id"]},
        headers=_headers(),
    )
    assert mismatch.status_code == 200, mismatch.text
    assert mismatch.json()["sync_state"] == "needs_review"
    assert mismatch.json()["source_resume_id"] == source_b["resume_id"]
    assert mismatch.json()["selected_projects"] == variant["selected_projects"]
    assert mismatch.json()["project_rules"] == variant["project_rules"]
    after_mismatch = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert after_mismatch["current_version"] == 1
    assert after_mismatch["content"] == before

    matched = client.post(
        f"/api/resume-variants/{variant['resume_id']}/rebind-source",
        json={"source_resume_id": source_c["resume_id"]},
        headers=_headers(),
    )
    assert matched.status_code == 200, matched.text
    assert matched.json()["sync_state"] == "current"
    assert matched.json()["source_resume_id"] == source_c["resume_id"]
    assert matched.json()["current_version"] == 2
    after_match = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert "Cara" in after_match["content"]

    detached = client.post(
        f"/api/resume-variants/{variant['resume_id']}/detach-source",
        headers=_headers(),
    )
    assert detached.status_code == 200
    assert detached.json()["source_resume_id"] is None
    assert detached.json()["sync_state"] == "source_missing"
    assert detached.json()["current_version"] == 2
    detached_sync = client.post(
        f"/api/resume-variants/{variant['resume_id']}/sync",
        headers=_headers(),
    )
    assert detached_sync.status_code == 200
    assert detached_sync.json()["changed"] is False
    assert (
        detached_sync.json()["variant"]["sync_state"] == "source_missing"
    )
    assert client.delete(
        f"/api/master-resumes/{source_c['resume_id']}", headers=_headers()
    ).status_code == 204
    preserved = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert "Cara" in preserved["content"]
    assert len(preserved["versions"]) == 2

    missing_rebind = client.post(
        f"/api/resume-variants/{variant['resume_id']}/rebind-source",
        json={"source_resume_id": "missing-source"},
        headers=_headers(),
    )
    assert missing_rebind.status_code == 404
    assert (
        missing_rebind.json()["detail"]["code"]
        == "source_resume_not_found"
    )


def test_no_project_chapter_warns_and_inherits_verbatim():
    plain = "# Summary\nAlex\n\n## Skills\nPython\n"
    source = _source(plain)
    inspection = client.get(
        f"/api/master-resumes/{source['resume_id']}/projects",
        headers=_headers(),
    ).json()
    assert inspection["projects"] == []
    assert inspection["reason"] == "projects_unparsed"

    direction = _direction()
    created = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "name": "Plain",
            "selected_projects": [],
        },
        headers=_headers(),
    )
    assert created.status_code == 201, created.text
    assert created.json()["warning"] == "projects_unparsed"
    detail = client.get(
        f"/api/resume-variants/{created.json()['resume_id']}",
        headers=_headers(),
    ).json()
    assert detail["warning"] == "projects_unparsed"
    assert detail["available_projects"] == []
    assert detail["content"] == plain
    assert detail["content_preview"].startswith("# Summary Alex")
    synced = client.post(
        f"/api/resume-variants/{created.json()['resume_id']}/sync",
        headers=_headers(),
    ).json()
    assert synced["changed"] is False
    assert synced["warning"] == "projects_unparsed"
    assert synced["variant"]["sync_state"] == "current"


def test_selected_projects_go_needs_review_when_source_loses_project_section():
    source = _source()
    projects = _projects(source["resume_id"])
    direction = _direction()
    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        [projects[0]],
    )
    before = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()

    plain = "# Summary\nAlex\n\n## Skills\nPython\n"
    client.patch(
        f"/api/master-resumes/{source['resume_id']}",
        json={"content": plain},
        headers=_headers(),
    )

    detail = client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()
    assert detail["sync_state"] == "needs_review"
    assert "未匹配项目键" in detail["sync_error"]
    assert detail["warning"] == "projects_unparsed"
    assert detail["current_version"] == before["current_version"]
    after = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert after["content"] == before["content"]


def test_archived_variant_does_not_block_source_delete_and_keeps_history():
    source = _source()
    direction = _direction()
    projects = _projects(source["resume_id"])
    variant = _variant(
        source["resume_id"],
        direction["direction_id"],
        [projects[0]],
        rules=[{"text": "keep archived rule"}],
    )
    assert client.delete(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).status_code == 204
    assert client.delete(
        f"/api/master-resumes/{source['resume_id']}", headers=_headers()
    ).status_code == 204

    archived = client.get(
        "/api/resume-variants?include_archived=true", headers=_headers()
    ).json()["variants"]
    assert len(archived) == 1
    item = archived[0]
    assert item["resume_id"] == variant["resume_id"]
    assert item["archived"] is True
    assert item["source_resume_id"] is None
    assert item["sync_state"] == "source_missing"
    assert item["project_rules"][0]["text"] == "keep archived rule"
    carrier = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert carrier["current_version"] == 1
    assert "Alpha fact" in carrier["content"]
    assert len(carrier["versions"]) == 1


def test_variant_read_only_optimize_apply_and_sync_does_not_use_llm(
    monkeypatch,
):
    source = _source()
    projects = _projects(source["resume_id"])
    direction = _direction()
    variant = _variant(
        source["resume_id"], direction["direction_id"], [projects[0]]
    )
    before = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    read_only = client.post(
        f"/api/master-resumes/{variant['resume_id']}/optimize/apply",
        json={
            "items": [
                {
                    "module": "Projects",
                    "index": 0,
                    "optimized": "### Alpha\n- Changed",
                }
            ]
        },
        headers=_headers(),
    )
    assert read_only.status_code == 409
    assert (
        read_only.json()["detail"]["code"] == "variant_content_read_only"
    )
    assert read_only.json()["request_id"]
    after_attempt = client.get(
        f"/api/master-resumes/{variant['resume_id']}", headers=_headers()
    ).json()
    assert after_attempt["content"] == before["content"]
    assert after_attempt["current_version"] == before["current_version"]

    def fail_config(*args, **kwargs):
        raise AssertionError("sync must not read LLM config")

    monkeypatch.setattr(
        api_module._resumes_service.context,
        "build_config",
        fail_config,
    )
    synced = client.post(
        f"/api/resume-variants/{variant['resume_id']}/sync",
        headers=_headers(),
    )
    assert synced.status_code == 200
    updated_source = client.patch(
        f"/api/master-resumes/{source['resume_id']}",
        json={"content": CONTENT_V1.replace("Alex", "Offline sync")},
        headers=_headers(),
    )
    assert updated_source.status_code == 200
    detail = client.get(
        f"/api/resume-variants/{variant['resume_id']}", headers=_headers()
    ).json()
    assert detail["sync_state"] == "current"
    assert "Offline sync" in detail["content"]


def test_cross_tenant_isolation_for_library_resources():
    source = _source()
    direction = _direction()
    projects = _projects(source["resume_id"])
    variant = _variant(
        source["resume_id"], direction["direction_id"], [projects[0]]
    )
    other = _headers("library-other@example.com")
    other_source = client.post(
        "/api/master-resumes",
        json={"title": "Other Master", "content": CONTENT_V1},
        headers=other,
    ).json()

    assert client.get(
        "/api/resume-directions", headers=other
    ).json()["directions"] == []
    assert client.get(
        "/api/resume-variants", headers=other
    ).json()["variants"] == []
    other_direction = client.post(
        "/api/resume-directions",
        json={"name": "Other Direction"},
        headers=other,
    ).json()
    for method, path, payload in [
        ("GET", f"/api/resume-variants/{variant['resume_id']}", None),
        (
            "PATCH",
            f"/api/resume-variants/{variant['resume_id']}",
            {"name": "stolen"},
        ),
        (
            "POST",
            f"/api/resume-variants/{variant['resume_id']}/sync",
            None,
        ),
        (
            "POST",
            f"/api/resume-variants/{variant['resume_id']}/detach-source",
            None,
        ),
        (
            "POST",
            f"/api/resume-variants/{variant['resume_id']}/rebind-source",
            {"source_resume_id": other_source["resume_id"]},
        ),
        ("DELETE", f"/api/resume-variants/{variant['resume_id']}", None),
        (
            "GET",
            f"/api/master-resumes/{source['resume_id']}/projects",
            None,
        ),
        (
            "PATCH",
            f"/api/resume-directions/{direction['direction_id']}",
            {"name": "stolen"},
        ),
        (
            "DELETE",
            f"/api/resume-directions/{direction['direction_id']}",
            None,
        ),
    ]:
        response = client.request(
            method, path, json=payload, headers=other
        )
        assert response.status_code == 404, (method, path, response.text)
        assert response.json()["request_id"]

    foreign_source = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction["direction_id"],
            "source_resume_id": other_source["resume_id"],
        },
        headers=other,
    )
    assert foreign_source.status_code == 404
    assert (
        foreign_source.json()["detail"]["code"] == "direction_not_found"
    )
    foreign_direction = client.post(
        "/api/resume-variants",
        json={
            "direction_id": other_direction["direction_id"],
            "source_resume_id": source["resume_id"],
        },
        headers=other,
    )
    assert foreign_direction.status_code == 404
    assert (
        foreign_direction.json()["detail"]["code"]
        == "source_resume_not_found"
    )
    foreign_order = client.put(
        "/api/resume-directions/order",
        json={"direction_ids": [direction["direction_id"]]},
        headers=other,
    )
    assert foreign_order.status_code == 422
    assert foreign_order.json()["detail"]["code"] == "invalid_direction_order"


def test_strategy_presets_persist_per_variant_and_update():
    source = _source()
    projects = _projects(source["resume_id"])
    direction = _direction()
    presets = {
        "max_three_projects": False,
        "dual_three_project": False,
    }
    variant = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "name": "Preset variant",
            "selected_projects": projects,
            "project_rules": [],
            "strategy_presets": presets,
            "sync_mode": "auto",
        },
        headers=_headers(),
    )
    assert variant.status_code == 201, variant.text
    body = variant.json()
    assert body["strategy_presets"] == {
        "max_three_projects": False,
        "dual_three_project": False,
        "reorder_keeps_content": True,
        "order_is_narrative": True,
    }

    updated = client.patch(
        f"/api/resume-variants/{body['resume_id']}",
        json={
            "strategy_presets": {
                "reorder_keeps_content": False,
                "order_is_narrative": False,
            }
        },
        headers=_headers(),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["strategy_presets"] == {
        "max_three_projects": False,
        "dual_three_project": False,
        "reorder_keeps_content": False,
        "order_is_narrative": False,
    }

    other = _headers("presets-other@example.com")
    hidden = client.get(
        f"/api/resume-variants/{body['resume_id']}", headers=other
    )
    assert hidden.status_code == 404


def test_strategy_presets_reject_non_boolean():
    source = _source()
    direction = _direction()
    response = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "name": "Bad preset variant",
            "strategy_presets": {"max_three_projects": "yes"},
            "sync_mode": "auto",
        },
        headers=_headers(),
    )
    assert response.status_code == 422
    assert (
        response.json()["detail"]["code"] == "invalid_strategy_presets"
    )


def test_migration_6_adds_strategy_presets_column(tmp_path):
    db_path = tmp_path / "legacy-library.db"
    with sqlite3.connect(db_path) as conn:
        conn.executescript(_MASTER_RESUME_SCHEMA)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "store TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL, "
            "applied_at REAL NOT NULL, PRIMARY KEY (store, version))"
        )
        now = 1700000000.0
        for version in range(1, 6):
            conn.execute(
                "INSERT INTO schema_migrations (store, version, applied_at) "
                "VALUES (?, ?, ?)",
                ("MasterResumeStore", version, now),
            )
    store = MasterResumeStore(db_path=db_path)
    store.list_resume_directions("legacy-tenant")
    with sqlite3.connect(db_path) as conn:
        columns = {
            row[1]
            for row in conn.execute(
                "PRAGMA table_info(resume_variants)"
            ).fetchall()
        }
        applied = {
            row[0]
            for row in conn.execute(
                "SELECT version FROM schema_migrations WHERE store = ?",
                ("MasterResumeStore",),
            ).fetchall()
        }
    assert "strategy_presets_json" in columns
    assert 6 in applied


def test_disabling_max_three_projects_allows_four_selected():
    content = (
        "# Summary\nAlex\n\n## Projects\n\n"
        "### Alpha\n- Alpha fact\n\n"
        "### Beta\n- Beta fact\n\n"
        "### Gamma\n- Gamma fact\n\n"
        "### Delta\n- Delta fact\n\n"
        "## Skills\nPython\n"
    )
    source = _source(content)
    projects = _projects(source["resume_id"])
    assert len(projects) == 4
    direction = _direction("Four-project direction")
    response = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "name": "Four projects",
            "selected_projects": projects,
            "project_rules": [],
            "strategy_presets": {"max_three_projects": False},
            "sync_mode": "auto",
        },
        headers=_headers(),
    )
    assert response.status_code == 201, response.text
    saved = response.json()
    assert len(saved["selected_projects"]) == 4
    assert saved["strategy_presets"]["max_three_projects"] is False
    carrier = client.get(
        f"/api/master-resumes/{saved['resume_id']}", headers=_headers()
    ).json()
    assert carrier["content"].count("### ") == 4


def test_unclassified_projection_consistent_across_list_and_detail():
    source = _source()
    listed = client.get("/api/master-resumes", headers=_headers()).json()
    assert listed[0]["unclassified"] is True
    detail = client.get(
        f"/api/master-resumes/{source['resume_id']}", headers=_headers()
    ).json()
    assert detail["unclassified"] is True

    direction = _direction()
    projects = _projects(source["resume_id"])
    variant = _variant(
        source["resume_id"], direction["direction_id"], projects
    )
    listed = client.get("/api/master-resumes", headers=_headers()).json()
    master = next(
        item
        for item in listed
        if item["resume_id"] == source["resume_id"]
    )
    assert master["unclassified"] is False
    assert master["kind"] == "master"
    assert variant["direction_id"] == direction["direction_id"]

    second = _source("# Summary\nBob\n\n## Projects\n\n### Gamma\n- g")
    listed = client.get("/api/master-resumes", headers=_headers()).json()
    second_row = next(
        item for item in listed if item["resume_id"] == second["resume_id"]
    )
    assert second_row["unclassified"] is True


def test_import_match_preselection_is_tenant_scoped_with_reasons():
    _direction("测试开发")
    _direction("AI 应用开发版")
    content = (
        "# Summary\nSam\n\n## Projects\n\n### E2E 平台\n"
        "- 自动化测试与质量保障\n- Python 脚本\n"
    )
    matched = client.post(
        "/api/resume-directions/match",
        json={"content": content},
        headers=_headers(),
    )
    assert matched.status_code == 200
    candidates = matched.json()["candidates"]
    names = [item["name"] for item in candidates]
    assert "测试开发" in names
    dev = next(item for item in candidates if item["name"] == "测试开发")
    assert dev["reason"].startswith("命中关键词")
    assert "自动化测试" in dev["matched"] or "质量保障" in dev["matched"]

    other = _headers("match-other@example.com")
    empty = client.post(
        "/api/resume-directions/match",
        json={"content": content},
        headers=other,
    )
    assert empty.status_code == 200
    assert empty.json()["candidates"] == []
