"""Bootstrap tests (RA-ONECLICK-1).

Every test loads a *copy* of the repo-root ``bootstrap.py`` (plus
``.env.example`` and ``requirements.txt``) from a temporary directory, so no
scenario touches the repository or any existing instance data/.env. The
path-with-spaces coverage comes from running the real CLI from a spaced
temporary directory. ``--init``'s network install is only ever stubbed: the
dependency-change detection is asserted at the hash/state level.
"""

import hashlib
import importlib.util
import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from resualign import store_base
from resualign.config import EnvSettings

ROOT = Path(__file__).resolve().parents[1]


def _load_bootstrap(directory: Path):
    """Copy bootstrap.py + .env.example + requirements.txt into ``directory``
    and return the imported module (rooted at that directory)."""
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("bootstrap.py", ".env.example", "requirements.txt"):
        shutil.copy2(ROOT / name, directory / name)
    spec = importlib.util.spec_from_file_location(
        "bootstrap_under_test", directory / "bootstrap.py"
    )
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _filesystem_snapshot(root: Path) -> tuple[dict, dict]:
    """Directory mtimes/entries plus file metadata/content under ``root``."""
    directories = [root] if root.is_dir() else []
    directories.extend(path for path in root.rglob("*") if path.is_dir())
    directory_state = {
        directory.relative_to(root).as_posix(): (
            directory.stat().st_mtime_ns,
            tuple(sorted(entry.name for entry in directory.iterdir())),
        )
        for directory in directories
    }
    file_state = {
        path.relative_to(root).as_posix(): (
            path.stat().st_mtime_ns,
            path.stat().st_size,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in root.rglob("*")
        if path.is_file()
    }
    return directory_state, file_state


def _clear_data_dir_env(monkeypatch):
    monkeypatch.delenv("RESUALIGN_DATA_DIR", raising=False)
    monkeypatch.delenv("RESUALIGN_JOB_DB", raising=False)


def _assert_resolver_parity(mod, root, monkeypatch, expected):
    monkeypatch.setattr(
        store_base,
        "__file__",
        str(root / "src" / "resualign" / "store_base.py"),
    )
    app_data_dir = store_base.resolve_data_dir()
    bootstrap_data_dir = mod.resolve_data_dir(root)
    assert app_data_dir == expected
    assert bootstrap_data_dir == app_data_dir


@pytest.mark.parametrize(
    "version,expected",
    [
        ((2, 7, 18), False),
        ((3, 9, 17), False),
        ((3, 10, 0), True),
        ((3, 11, 9), True),
        ((3, 13, 1), True),
    ],
)
def test_python_version_check(tmp_path, version, expected):
    mod = _load_bootstrap(tmp_path)
    assert mod.python_version_ok(version) is expected


def test_env_created_from_example_and_never_overwritten(tmp_path):
    mod = _load_bootstrap(tmp_path)
    assert mod.env_file_present(tmp_path) is False
    assert mod.ensure_env_file(tmp_path) is True
    created = (tmp_path / ".env").read_bytes()
    assert created == (tmp_path / ".env.example").read_bytes()
    edited = b"# user edit kept\n" + created
    (tmp_path / ".env").write_bytes(edited)
    assert mod.ensure_env_file(tmp_path) is False
    assert (tmp_path / ".env").read_bytes() == edited


def test_init_is_idempotent_and_preserves_env_and_state(tmp_path, monkeypatch):
    mod = _load_bootstrap(tmp_path)

    def fake_install(root, venv_dir):
        mod.write_state(venv_dir, mod.requirements_sha256(root))

    monkeypatch.setattr(mod, "install_dependencies", fake_install)
    assert mod.main(["--init"]) == 0
    assert (tmp_path / ".env").is_file()
    assert (tmp_path / "data").is_dir()
    state_file = tmp_path / ".venv" / mod.STATE_FILENAME
    assert state_file.is_file()
    payload = json.loads(state_file.read_text(encoding="utf-8"))
    assert payload["requirements_sha256"] == mod.requirements_sha256(tmp_path)

    edited = (tmp_path / ".env").read_text(encoding="utf-8") + "# user edit\n"
    (tmp_path / ".env").write_text(edited, encoding="utf-8")
    before_env = (tmp_path / ".env").read_bytes()
    before_state = state_file.read_bytes()
    assert mod.main(["--init"]) == 0
    assert (tmp_path / ".env").read_bytes() == before_env
    assert state_file.read_bytes() == before_state


def test_dependency_change_detection(tmp_path, monkeypatch):
    mod = _load_bootstrap(tmp_path)
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    fake_py = tmp_path / "fake-python"
    fake_py.write_bytes(b"")
    monkeypatch.setattr(mod, "venv_python", lambda _v: fake_py)

    assert mod.deps_need_install(tmp_path, venv_dir) is True  # no record
    mod.write_state(venv_dir, mod.requirements_sha256(tmp_path))
    assert mod.deps_need_install(tmp_path, venv_dir) is False

    requirements = tmp_path / "requirements.txt"
    requirements.write_text(
        requirements.read_text(encoding="utf-8") + "# changed\n",
        encoding="utf-8",
    )
    assert mod.deps_need_install(tmp_path, venv_dir) is True

    monkeypatch.setattr(mod, "venv_python", lambda _v: tmp_path / "missing-python")
    assert mod.deps_need_install(tmp_path, venv_dir) is True


def test_port_in_use_and_conflict_message(tmp_path):
    mod = _load_bootstrap(tmp_path)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((mod.HOST, 0))
    port = sock.getsockname()[1]
    sock.listen(1)
    try:
        assert mod.port_in_use(port) is True
        message = mod.port_conflict_message(port)
        assert str(port) in message
        assert "--port <n>" in message
        assert mod.HOST in message
    finally:
        sock.close()
    assert mod.port_in_use(port) is False


def test_occupied_port_cli_fails_with_remediation(tmp_path, monkeypatch, capsys):
    mod = _load_bootstrap(tmp_path)
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    fake_py = tmp_path / "fake-python"
    fake_py.write_bytes(b"")
    monkeypatch.setattr(mod, "venv_python", lambda _v: fake_py)
    monkeypatch.setattr(mod, "deps_need_install", lambda _r, _v: False)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((mod.HOST, 0))
    port = sock.getsockname()[1]
    sock.listen(1)
    try:
        code = mod.main(["--init", "--start", "--port", str(port), "--no-open"])
        assert code == 1
        captured = capsys.readouterr()
        combined = captured.out + captured.err
        assert "--port <n>" in combined
        assert str(port) in combined
    finally:
        sock.close()


def test_same_command_succeeds_with_free_port(tmp_path, monkeypatch, capsys):
    mod = _load_bootstrap(tmp_path)
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    fake_py = tmp_path / "fake-python"
    fake_py.write_bytes(b"")
    monkeypatch.setattr(mod, "venv_python", lambda _v: fake_py)
    monkeypatch.setattr(mod, "deps_need_install", lambda _r, _v: False)
    monkeypatch.setattr(mod, "port_in_use", lambda _p: False)

    class FakeProc:
        returncode = 0

        def poll(self):
            return None

        def terminate(self):
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(mod, "start_server", lambda _r, _v, port: FakeProc())
    monkeypatch.setattr(mod, "wait_for_health", lambda _port: True)
    code = mod.main(["--init", "--start", "--port", "8123", "--no-open"])
    assert code == 0
    out = capsys.readouterr().out
    assert "ResuAlign is ready: http://127.0.0.1:8123/" in out
    assert "settings page" in out  # no API key configured yet
    assert (tmp_path / ".env").is_file()
    assert (tmp_path / "data").is_dir()


def test_check_before_and_after_init(tmp_path, monkeypatch, capsys):
    mod = _load_bootstrap(tmp_path)
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    fake_py = tmp_path / "fake-python"
    fake_py.write_bytes(b"")
    monkeypatch.setattr(mod, "venv_python", lambda _v: fake_py)

    def fake_install(root, venv_dir):
        mod.write_state(venv_dir, mod.requirements_sha256(root))

    monkeypatch.setattr(mod, "install_dependencies", fake_install)

    assert mod.main(["--check"]) == 0
    before = capsys.readouterr().out
    assert "Python version:" in before
    assert ".env: absent" in before
    assert "no install record" in before
    assert "Port occupancy" in before

    assert mod.main(["--init"]) == 0
    assert mod.main(["--check"]) == 0
    after = capsys.readouterr().out
    assert ".env: present" in after
    assert "Dependencies: up to date" in after
    assert "Data directory:" in after
    assert "writable" in after


def test_check_before_init_is_strictly_read_only_with_absent_data_dir(
    tmp_path, monkeypatch, capsys
):
    mod = _load_bootstrap(tmp_path)
    monkeypatch.setattr(mod, "port_in_use", lambda _port: False)
    assert not (tmp_path / "data").exists()

    before = _filesystem_snapshot(tmp_path)
    assert mod.main(["--check", "--port", "8123"]) == 0
    after = _filesystem_snapshot(tmp_path)

    assert after == before
    assert not (tmp_path / "data").exists()
    out = capsys.readouterr().out
    assert f"Data directory: {tmp_path / 'data'} (absent; parent writable" in out


def test_check_after_init_is_strictly_read_only_with_existing_data_dir(
    tmp_path, monkeypatch, capsys
):
    mod = _load_bootstrap(tmp_path)
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    fake_py = tmp_path / "fake-python"
    fake_py.write_bytes(b"")
    monkeypatch.setattr(mod, "venv_python", lambda _v: fake_py)

    def fake_install(root, venv_dir):
        mod.write_state(venv_dir, mod.requirements_sha256(root))

    monkeypatch.setattr(mod, "install_dependencies", fake_install)
    monkeypatch.setattr(mod, "port_in_use", lambda _port: False)
    assert mod.main(["--init"]) == 0
    data_dir = tmp_path / "data"
    assert data_dir.is_dir()
    (data_dir / "sentinel.txt").write_text("keep", encoding="utf-8")
    capsys.readouterr()

    before = _filesystem_snapshot(tmp_path)
    assert mod.main(["--check", "--port", "8123"]) == 0
    after = _filesystem_snapshot(tmp_path)

    assert after == before
    assert not list(tmp_path.rglob(".bootstrap-probe-*"))
    out = capsys.readouterr().out
    assert f"Data directory: {data_dir} (writable) [ok]" in out


def test_cli_check_from_path_with_spaces(tmp_path):
    spaced = tmp_path / "ResuAlign 副本 with spaces"
    mod = _load_bootstrap(spaced)
    assert mod.main(["--check"]) == 0
    result = subprocess.run(
        [sys.executable, str(spaced / "bootstrap.py"), "--check"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Python version:" in result.stdout
    assert "Data directory:" in result.stdout
    assert "[fail]" not in result.stdout


def test_argument_defaults_and_overrides(tmp_path):
    mod = _load_bootstrap(tmp_path)
    args = mod.parse_args(["--init", "--start"])
    assert args.port == 8000
    assert args.init and args.start and not args.no_open and not args.check
    args = mod.parse_args(["--start", "--port", "8123", "--no-open"])
    assert args.port == 8123 and args.no_open
    args = mod.parse_args(["--check"])
    assert args.check


def test_invalid_port_rejected(tmp_path):
    mod = _load_bootstrap(tmp_path)
    assert mod.main(["--check", "--port", "0"]) == 2
    assert mod.main(["--check", "--port", "65536"]) == 2


def test_resolve_data_dir_matches_app_default(tmp_path, monkeypatch):
    _clear_data_dir_env(monkeypatch)
    mod = _load_bootstrap(tmp_path)
    _assert_resolver_parity(mod, tmp_path, monkeypatch, tmp_path / "data")


def test_resolve_data_dir_matches_app_for_spaced_job_db(tmp_path, monkeypatch):
    _clear_data_dir_env(monkeypatch)
    job_db = tmp_path / "control" / "custom job data" / "jobs.db"
    monkeypatch.setenv("RESUALIGN_JOB_DB", str(job_db))
    mod = _load_bootstrap(tmp_path)
    _assert_resolver_parity(mod, tmp_path, monkeypatch, job_db.parent)


def test_resolve_data_dir_ignores_dotenv_like_app(tmp_path, monkeypatch):
    _clear_data_dir_env(monkeypatch)
    (tmp_path / ".env").write_text(
        "RESUALIGN_DATA_DIR=from-dotenv-data-dir\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    assert EnvSettings().resualign_data_dir == "from-dotenv-data-dir"

    mod = _load_bootstrap(tmp_path)
    _assert_resolver_parity(mod, tmp_path, monkeypatch, tmp_path / "data")


def test_resolve_data_dir_process_env_wins_over_dotenv(tmp_path, monkeypatch):
    _clear_data_dir_env(monkeypatch)
    dotenv_dir = tmp_path / "dotenv data"
    process_dir = tmp_path / "process env data"
    (tmp_path / ".env").write_text(
        f"RESUALIGN_DATA_DIR={dotenv_dir}\n", encoding="utf-8"
    )
    monkeypatch.setenv("RESUALIGN_DATA_DIR", str(process_dir))
    monkeypatch.setenv(
        "RESUALIGN_JOB_DB", str(tmp_path / "job data" / "jobs.db")
    )
    mod = _load_bootstrap(tmp_path)
    _assert_resolver_parity(mod, tmp_path, monkeypatch, process_dir)


def test_init_and_check_use_env_resolved_data_dir(tmp_path, monkeypatch, capsys):
    _clear_data_dir_env(monkeypatch)
    data_dir = tmp_path / "env resolved data"
    monkeypatch.setenv("RESUALIGN_JOB_DB", str(data_dir / "jobs.db"))
    mod = _load_bootstrap(tmp_path)
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    fake_py = tmp_path / "fake-python"
    fake_py.write_bytes(b"")
    monkeypatch.setattr(mod, "venv_python", lambda _v: fake_py)

    def fake_install(root, venv_dir):
        mod.write_state(venv_dir, mod.requirements_sha256(root))

    monkeypatch.setattr(mod, "install_dependencies", fake_install)
    monkeypatch.setattr(mod, "port_in_use", lambda _port: False)
    assert mod.main(["--check", "--port", "8123"]) == 0
    check_before = capsys.readouterr().out
    assert f"Data directory: {data_dir} (absent;" in check_before

    assert mod.main(["--init"]) == 0
    assert data_dir.is_dir()
    assert not (tmp_path / "data").exists()
    capsys.readouterr()

    assert mod.main(["--check", "--port", "8123"]) == 0
    check_after = capsys.readouterr().out
    assert f"Data directory: {data_dir} (writable) [ok]" in check_after
