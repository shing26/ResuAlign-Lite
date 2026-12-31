import pytest

from resualign.workspace import MasterResumeStore, ResumeLibraryError


def _store(tmp_path):
    return MasterResumeStore(db_path=tmp_path / "resume-library.db")


def test_directions_are_tenant_scoped_ordered_and_archivable(tmp_path):
    store = _store(tmp_path)
    one = store.create_resume_direction("tenant-a", "One", "first")
    two = store.create_resume_direction("tenant-a", "Two")
    other = store.create_resume_direction("tenant-b", "One")

    assert one["sort_order"] == 0
    assert two["sort_order"] == 1
    assert [item["name"] for item in store.list_resume_directions("tenant-a")] == [
        "One",
        "Two",
    ]
    assert store.get_resume_direction("tenant-a", other["direction_id"]) is None
    with pytest.raises(ResumeLibraryError) as conflict:
        store.create_resume_direction("tenant-a", "  one  ")
    assert conflict.value.code == "direction_name_conflict"

    reordered = store.reorder_resume_directions(
        "tenant-a", [two["direction_id"], one["direction_id"]]
    )
    assert [item["direction_id"] for item in reordered] == [
        two["direction_id"],
        one["direction_id"],
    ]
    with pytest.raises(ResumeLibraryError) as invalid:
        store.reorder_resume_directions("tenant-a", [two["direction_id"]])
    assert invalid.value.code == "invalid_direction_order"

    archived = store.update_resume_direction(
        "tenant-a", one["direction_id"], {"archived": True}
    )
    assert archived["archived"] is True
    assert [
        item["direction_id"]
        for item in store.list_resume_directions("tenant-a")
    ] == [two["direction_id"]]
    assert len(
        store.list_resume_directions("tenant-a", include_archived=True)
    ) == 2


def test_variant_is_hidden_from_canonical_list_and_sync_is_idempotent(tmp_path):
    store = _store(tmp_path)
    source = store.create_master_resume(
        "tenant-a", "Source", "## Projects\n\n### Alpha\n- A\n"
    )
    direction = store.create_resume_direction("tenant-a", "Custom")
    variant = store.create_resume_variant(
        "tenant-a",
        direction_id=direction["direction_id"],
        source_resume_id=source["resume_id"],
        title="Custom Variant",
        content=source["content"],
        selected_projects=[],
        project_rules=[{"rule_id": "r1", "text": "keep", "project_key": ""}],
        sync_mode="auto",
        source_version=1,
        source_sha256="sha-1",
    )

    assert store.get_master_resume("tenant-a", variant["resume_id"])["kind"] == "variant"
    assert [
        item["resume_id"]
        for item in store.list_master_resumes("tenant-a")
    ] == [source["resume_id"]]
    assert len(
        store.list_master_resumes("tenant-a", include_variants=True)
    ) == 2

    same = store.apply_variant_sync(
        "tenant-a",
        variant["resume_id"],
        source_version=1,
        source_sha256="sha-1",
        content=source["content"],
    )
    assert same["current_version"] == 1
    assert same["project_rules"] == [
        {"rule_id": "r1", "text": "keep", "project_key": ""}
    ]

    changed = store.apply_variant_sync(
        "tenant-a",
        variant["resume_id"],
        source_version=2,
        source_sha256="sha-2",
        content=source["content"] + "changed\n",
    )
    assert changed["current_version"] == 2
    assert changed["source_version"] == 2
    assert changed["sync_state"] == "current"


def test_variant_detach_keeps_content_and_marks_source_missing(tmp_path):
    store = _store(tmp_path)
    source = store.create_master_resume(
        "tenant-a", "Source", "## Projects\n\n### Alpha\n- A\n"
    )
    direction = store.create_resume_direction("tenant-a", "Custom")
    variant = store.create_resume_variant(
        "tenant-a",
        direction_id=direction["direction_id"],
        source_resume_id=source["resume_id"],
        title="Custom Variant",
        content=source["content"],
        selected_projects=[],
        project_rules=[],
        sync_mode="manual",
        source_version=1,
        source_sha256="sha-1",
    )

    detached = store.detach_resume_variant(
        "tenant-a", variant["resume_id"]
    )
    assert detached["source_resume_id"] is None
    assert detached["sync_state"] == "source_missing"
    carrier = store.get_master_resume("tenant-a", variant["resume_id"])
    assert carrier["content"] == source["content"]
    assert carrier["current_version"] == 1


def test_direction_names_normalize_and_restore_conflicts(tmp_path):
    store = _store(tmp_path)
    first = store.create_resume_direction("tenant-a", "ＡＩ 应用")
    with pytest.raises(ResumeLibraryError) as conflict:
        store.create_resume_direction("tenant-a", " ai 应用 ")
    assert conflict.value.code == "direction_name_conflict"

    other = store.create_resume_direction("tenant-a", "Backend")
    store.update_resume_direction(
        "tenant-a", other["direction_id"], {"archived": True}
    )
    replacement = store.create_resume_direction("tenant-a", "backend")
    assert replacement["name"] == "backend"
    with pytest.raises(ResumeLibraryError) as restore_conflict:
        store.update_resume_direction(
            "tenant-a", other["direction_id"], {"archived": False}
        )
    assert restore_conflict.value.code == "direction_name_conflict"
    assert store.get_resume_direction(
        "tenant-a", first["direction_id"]
    )["archived"] is False


def test_archived_variant_is_hidden_from_workbench_lists(tmp_path):
    store = _store(tmp_path)
    source = store.create_master_resume(
        "tenant-a", "Source", "## Projects\n\n### Alpha\n- A\n"
    )
    direction = store.create_resume_direction("tenant-a", "Custom")
    variant = store.create_resume_variant(
        "tenant-a",
        direction_id=direction["direction_id"],
        source_resume_id=source["resume_id"],
        title="Custom Variant",
        content=source["content"],
        selected_projects=[],
        project_rules=[],
        sync_mode="auto",
        source_version=1,
        source_sha256="sha-1",
    )
    assert store.archive_resume_variant(
        "tenant-a", variant["resume_id"]
    ) is True
    assert [
        item["resume_id"]
        for item in store.list_master_resumes("tenant-a")
    ] == [source["resume_id"]]
    assert [
        item["resume_id"]
        for item in store.list_master_resumes(
            "tenant-a", include_variants=True
        )
    ] == [source["resume_id"]]
    assert store.list_resume_variants("tenant-a") == []
    archived = store.get_resume_variant("tenant-a", variant["resume_id"])
    assert archived["archived"] is True
    assert store.get_master_resume(
        "tenant-a", variant["resume_id"]
    )["content"] == source["content"]


def test_source_rollback_marks_dependent_variant_stale(tmp_path):
    store = _store(tmp_path)
    source = store.create_master_resume(
        "tenant-a", "Source", "# Summary\nAlex\n\n## Projects\n\n### Alpha\n- A\n"
    )
    direction = store.create_resume_direction("tenant-a", "Custom")
    variant = store.create_resume_variant(
        "tenant-a",
        direction_id=direction["direction_id"],
        source_resume_id=source["resume_id"],
        title="Custom Variant",
        content=source["content"],
        selected_projects=[],
        project_rules=[{"rule_id": "r1", "text": "keep", "project_key": ""}],
        sync_mode="manual",
        source_version=1,
        source_sha256="sha-1",
    )
    store.update_master_resume(
        "tenant-a",
        source["resume_id"],
        "# Summary\nAlex v2\n\n## Projects\n\n### Alpha\n- A\n",
    )
    store.apply_variant_sync(
        "tenant-a",
        variant["resume_id"],
        source_version=2,
        source_sha256="sha-2",
        content="# Summary\nAlex v2\n\n## Projects\n\n### Alpha\n- A\n",
    )
    rolled = store.rollback_master_resume(
        "tenant-a", source["resume_id"], 1
    )
    assert rolled["current_version"] == 1
    after = store.get_resume_variant("tenant-a", variant["resume_id"])
    assert after["sync_state"] == "stale"
    assert after["project_rules"] == [
        {"rule_id": "r1", "text": "keep", "project_key": ""}
    ]
