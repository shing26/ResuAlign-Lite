#!/usr/bin/env python3
"""One-command local bootstrap for ResuAlign-Lite (pure Python standard library).

Usage:
    Windows:    py -3 bootstrap.py --init --start
    macOS/Linux: python3 bootstrap.py --init --start

Flags:
    --init             Prepare only: venv, dependencies, .env, data dir.
    --start            Prepare (idempotent) then start the server on
                       127.0.0.1 and wait for /health before reporting ready.
    --check            Read-only environment report; makes no changes.
    --port <n>         Port to use (default: 8000).
    --no-open          Do not open the browser after startup.

Safety invariants: an existing .env is never overwritten; secrets are never
printed or written anywhere but .env; the server binds loopback only; the
single-process constraint (workers=1) is enforced at the command line; the
repo data directory is never replaced, only created when missing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"

MIN_PYTHON = (3, 10)
HOST = "127.0.0.1"
DEFAULT_PORT = 8000
HEALTH_TIMEOUT_S = 120.0
STATE_FILENAME = ".resualign-bootstrap-state.json"
VENV_DIR_NAME = ".venv"


def launcher() -> str:
    """Human-facing interpreter command for the current platform."""
    return "py -3" if WINDOWS else "python3"


def python_version_ok(version_info: tuple | None = None) -> bool:
    """True when the running (or given) Python is >= 3.10."""
    version = version_info if version_info is not None else sys.version_info
    return version[:2] >= MIN_PYTHON


def print_version_failure() -> None:
    """Print install guidance when Python is too old and exit non-zero."""
    print(
        f"Error: Python {sys.version_info.major}.{sys.version_info.minor} "
        f"is too old; ResuAlign requires Python >= 3.10.",
        file=sys.stderr,
    )
    if WINDOWS:
        print(
            "Install Python 3.10+ from https://www.python.org/downloads/ "
            "(or: winget install Python.Python.3.12), then re-run: "
            "py -3 bootstrap.py --init --start",
            file=sys.stderr,
        )
    else:
        print(
            "Install Python 3.10+ (e.g. `brew install python@3.12` on macOS, "
            "or your distribution's package), then re-run: "
            "python3 bootstrap.py --init --start",
            file=sys.stderr,
        )


def requirements_sha256(root: Path) -> str:
    """SHA-256 of requirements.txt; the dependency-change fingerprint."""
    return hashlib.sha256((root / "requirements.txt").read_bytes()).hexdigest()


def state_path(venv_dir: Path) -> Path:
    return venv_dir / STATE_FILENAME


def read_state(venv_dir: Path) -> dict:
    try:
        return json.loads(state_path(venv_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(venv_dir: Path, digest: str) -> None:
    """Persist the dependency fingerprint after a successful install."""
    payload = {"requirements_sha256": digest, "python": sys.version.split()[0]}
    state_path(venv_dir).write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )


def venv_python(venv_dir: Path) -> Path:
    if WINDOWS:
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def deps_need_install(root: Path, venv_dir: Path) -> bool:
    """True when the venv is missing, unrecorded, or requirements changed."""
    if not venv_python(venv_dir).exists():
        return True
    state = read_state(venv_dir)
    return state.get("requirements_sha256") != requirements_sha256(root)


def ensure_env_file(root: Path) -> bool:
    """Create .env from .env.example only when absent; never touch an
    existing .env. Returns True when a file was created."""
    env = root / ".env"
    if env.exists():
        return False
    example = root / ".env.example"
    if not example.exists():
        print(
            "Warning: .env.example not found; skipping .env creation.",
            file=sys.stderr,
        )
        return False
    env.write_bytes(example.read_bytes())
    print("Created .env from .env.example (add your API key there or later on the settings page).")
    return True


def env_file_present(root: Path) -> bool:
    return (root / ".env").is_file()


def resolve_data_dir(root: Path) -> Path:
    """Match store_base.resolve_data_dir() for the app process.

    Priority: process ``RESUALIGN_DATA_DIR`` > parent of process
    ``RESUALIGN_JOB_DB`` > repo-root ``data/``. ``EnvSettings`` reads
    ``.env`` fields, but it does not populate ``os.environ``, and
    ``store_base.resolve_data_dir()`` only reads the process environment.
    """
    override = os.environ.get("RESUALIGN_DATA_DIR")
    if override:
        candidate = Path(override).expanduser()
        return candidate if candidate.is_absolute() else root / candidate
    job_db = os.environ.get("RESUALIGN_JOB_DB")
    if job_db:
        candidate = Path(job_db).expanduser().parent
        return candidate if candidate.is_absolute() else root / candidate
    return root / "data"


def ensure_data_dir(root: Path) -> Path:
    data_dir = resolve_data_dir(root)
    if not data_dir.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        print(f"Created data directory: {data_dir}")
    return data_dir


def _can_write_directory(directory: Path) -> bool:
    """Read-only capability check; never creates or removes a probe file."""
    if not directory.is_dir():
        return False
    mode = os.W_OK if WINDOWS else os.W_OK | os.X_OK
    return os.access(directory, mode)


def _nearest_existing_parent(directory: Path) -> Path:
    parent = directory.parent
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    return parent


def data_dir_writable(data_dir: Path) -> tuple[bool, str]:
    if not data_dir.exists():
        parent = data_dir.parent
        existing = _nearest_existing_parent(data_dir)
        if _can_write_directory(existing):
            if existing == parent:
                return True, f"absent; parent writable ({parent})"
            return True, f"absent; ancestor writable ({existing})"
        return False, f"absent; parent not writable ({existing})"
    if not data_dir.is_dir():
        return False, "not a directory"
    if _can_write_directory(data_dir):
        return True, "writable"
    return False, "not writable"


def port_in_use(port: int, timeout: float = 1.0) -> bool:
    """True when something else is already listening on 127.0.0.1:port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        return sock.connect_ex((HOST, port)) == 0
    finally:
        sock.close()


def port_conflict_message(port: int) -> str:
    lines = [
        f"Error: port {port} on {HOST} is already in use by another process.",
        "Remediation: re-run with a different port, for example:",
    ]
    if WINDOWS:
        lines.append("    py -3 bootstrap.py --init --start --port <n>")
    else:
        lines.append("    python3 bootstrap.py --init --start --port <n>")
    return "\n".join(lines) + "\n"


def ensure_venv(root: Path) -> Path:
    venv_dir = root / VENV_DIR_NAME
    if not venv_python(venv_dir).exists():
        print(f"Creating virtual environment: {venv_dir}")
        subprocess.run(
            [sys.executable, "-m", "venv", str(venv_dir)], check=True
        )
    return venv_dir


def install_dependencies(root: Path, venv_dir: Path) -> None:
    print("Installing / updating dependencies from requirements.txt ...")
    subprocess.run(
        [
            str(venv_python(venv_dir)),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "-r",
            str(root / "requirements.txt"),
        ],
        check=True,
    )
    write_state(venv_dir, requirements_sha256(root))
    print("Dependencies are up to date.")


def api_key_missing(root: Path) -> bool:
    """True when .env carries no usable provider API key (informational)."""
    env = root / ".env"
    if not env.exists():
        return True
    for raw in env.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        if not sep:
            continue
        key_name = name.strip().upper()
        value = value.strip().strip('"').strip("'")
        if key_name.endswith("API_KEY") and value and "your-key" not in value.lower():
            return False
    return True


def start_server(root: Path, venv_dir: Path, port: int) -> subprocess.Popen:
    """Start uvicorn on 127.0.0.1 with the single-process constraint."""
    src_dir = root / "src"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src_dir)
    env["RESUALIGN_HOST"] = HOST
    env["RESUALIGN_PORT"] = str(port)
    command = [
        str(venv_python(venv_dir)),
        "-m",
        "uvicorn",
        "resualign.api:app",
        "--host",
        HOST,
        "--port",
        str(port),
        "--workers",
        "1",
        "--app-dir",
        str(src_dir),
    ]
    # Single process only: the analysis job queue and session state live in
    # process memory; --workers must never exceed 1 (deployment-security.md).
    print(f"Starting ResuAlign on http://{HOST}:{port} (loopback only, workers=1) ...")
    return subprocess.Popen(command, cwd=str(root), env=env)


def wait_for_health(port: int, timeout_s: float = HEALTH_TIMEOUT_S) -> bool:
    url = f"http://{HOST}:{port}/health"
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return True
        except urllib.error.HTTPError as exc:
            if exc.code == 200:
                return True
        except OSError:
            pass
        time.sleep(0.5)
    return False


def open_browser(port: int) -> None:
    url = f"http://{HOST}:{port}/"
    print(f"Opening {url}")
    try:
        if WINDOWS:
            os.startfile(url)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", url])
        else:
            subprocess.Popen(["xdg-open", url])
    except OSError:
        print("Could not auto-open a browser; open this URL manually:")
        print(url)


def stop_child(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def prepare(root: Path) -> tuple[Path | None, int]:
    """Idempotent venv/deps/.env/data setup. Returns (venv_dir, exit_code)."""
    ensure_env_file(root)
    ensure_data_dir(root)
    try:
        venv_dir = ensure_venv(root)
        if deps_need_install(root, venv_dir):
            install_dependencies(root, venv_dir)
        else:
            print("Virtual environment and dependencies are already up to date.")
        return venv_dir, 0
    except subprocess.CalledProcessError as exc:
        print(
            f"Error: dependency setup failed (exit {exc.returncode}); "
            "see output above.",
            file=sys.stderr,
        )
        return None, 1


def run_init(root: Path) -> int:
    if not python_version_ok():
        print_version_failure()
        return 1
    _, code = prepare(root)
    return code


def run_start(root: Path, port: int, no_open: bool) -> int:
    if not python_version_ok():
        print_version_failure()
        return 1
    venv_dir, code = prepare(root)
    if venv_dir is None:
        return code
    if port_in_use(port):
        print(port_conflict_message(port), file=sys.stderr)
        return 1
    if api_key_missing(root):
        settings_url = f"http://{HOST}:{port}/#/settings"
        print(
            "Note: no API key configured yet - LLM features are unavailable "
            f"until you add a key on the settings page ({settings_url})."
        )
    proc = start_server(root, venv_dir, port)
    try:
        print(f"Waiting for {HOST}:{port}/health ...")
        if not wait_for_health(port):
            if proc.poll() is not None:
                print(
                    f"Error: the server exited early with code {proc.returncode}; "
                    "see its output above.",
                    file=sys.stderr,
                )
            else:
                print(
                    f"Error: the server did not become healthy within "
                    f"{HEALTH_TIMEOUT_S:.0f}s.",
                    file=sys.stderr,
                )
            stop_child(proc)
            return 1
        print(f"ResuAlign is ready: http://{HOST}:{port}/")
        if not no_open:
            open_browser(port)
        print("Press Ctrl+C to stop.")
        proc.wait()
        return 0
    except KeyboardInterrupt:
        print("\nStopping ResuAlign ...")
        stop_child(proc)
        print("Stopped.")
        return 0


def run_check(root: Path, port: int) -> int:
    version = sys.version_info
    ok_version = python_version_ok(version)
    print("ResuAlign bootstrap --check (read-only, nothing was changed)")
    print(
        f"Python version: {version.major}.{version.minor}.{version.micro} "
        f"(requires >= 3.10) [{ok_version and 'ok' or 'fail'}]"
    )
    venv_dir = root / VENV_DIR_NAME
    venv_exists = venv_python(venv_dir).exists()
    if venv_exists:
        print(f"Virtual environment: present [{venv_dir}] [ok]")
    else:
        print("Virtual environment: absent (created by --init/--start) [warn]")
    if venv_exists:
        recorded = read_state(venv_dir).get("requirements_sha256")
        if recorded == requirements_sha256(root):
            print("Dependencies: up to date (requirements unchanged) [ok]")
        elif not recorded:
            print("Dependencies: no install record; will install on --init/--start [warn]")
        else:
            print("Dependencies: requirements changed since last install; will reinstall on --init/--start [warn]")
    else:
        print("Dependencies: not installed (no venv) [warn]")
    if env_file_present(root):
        print(".env: present (never overwritten) [ok]")
    else:
        print(".env: absent (created from .env.example by --init/--start) [warn]")
    if port_in_use(port):
        print(f"Port occupancy: {HOST}:{port} is in use [fail]")
    else:
        print(f"Port occupancy: {HOST}:{port} is free [ok]")
    data_dir = resolve_data_dir(root)
    writable, detail = data_dir_writable(data_dir)
    print(f"Data directory: {data_dir} ({detail}) [{writable and 'ok' or 'fail'}]")
    return 0 if (ok_version and not port_in_use(port) and writable) else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="bootstrap.py",
        description="One-command local deployment for ResuAlign-Lite.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--init",
        action="store_true",
        help="prepare only: venv, dependencies, .env, data dir (no server).",
    )
    parser.add_argument(
        "--start",
        action="store_true",
        help="prepare (idempotent) and start the server on 127.0.0.1.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="read-only environment report; makes no changes.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"port to listen on (default: {DEFAULT_PORT}).",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="do not open the browser after startup.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not 1 <= args.port <= 65535:
        print(
            f"Error: invalid port {args.port}; use a port between 1 and 65535.",
            file=sys.stderr,
        )
        return 2
    if args.check:
        return run_check(ROOT, args.port)
    if args.start:
        return run_start(ROOT, args.port, args.no_open)
    if args.init:
        return run_init(ROOT)
    print(
        "Nothing to do: pass --init, --start (or --init --start), or --check.",
        file=sys.stderr,
    )
    print(
        f"Examples: {launcher()} bootstrap.py --init --start   |   "
        f"{launcher()} bootstrap.py --check --port 8080",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
