"""One-click cross-platform Player launcher for AI Arcade.

Starts Midnight Mansion, Fridge Wars, Quiz Showdown, and the FastAPI Gateway
(serving static Nuxt 4 pages) on 127.0.0.1, stores accounts/settings only in the
player's local app-data folder, opens the browser, and cleans up all child
processes when closed.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path


def _resolve_root_dir() -> Path:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "gateway").is_dir():
            return exe_dir
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)).resolve()


ROOT_DIR = _resolve_root_dir()
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
_gw_pkgs = ROOT_DIR / "pkgs" / "gateway"
if _gw_pkgs.is_dir() and str(_gw_pkgs) not in sys.path:
    sys.path.insert(0, str(_gw_pkgs))

# Third-party imports come after the path setup: in the Player build, httpx and the gateway's
# dependencies live in the bundled pkgs/gateway folder, not in the launcher's own Python.
import httpx  # noqa: E402

from gateway import player_settings

SERVICES = ("mystery", "kitchen", "quiz", "gateway")


def _pick_port(host: str, preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if probe.connect_ex((host, preferred)) != 0:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as bind_sock:
                    bind_sock.bind((host, preferred))
                    return preferred
            except OSError:
                pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _service_python(service: str) -> tuple[Path, Path | None]:
    """Return (python_executable, optional_isolated_site_packages_dir) for a service."""
    bundled_py = (
        ROOT_DIR / "python" / "python.exe"
        if os.name == "nt"
        else ROOT_DIR / "python" / "bin" / "python3"
    )
    pkgs_dir = ROOT_DIR / "pkgs" / service
    if bundled_py.exists() and pkgs_dir.is_dir():
        return bundled_py, pkgs_dir

    sub = Path("Scripts") / "python.exe" if os.name == "nt" else Path("bin") / "python"
    candidates = [
        ROOT_DIR / "runtimes" / service / sub,
        ROOT_DIR / service / ".venv" / sub,
        ROOT_DIR / ".venv" / sub,
    ]
    for path in candidates:
        if path.exists():
            return path, None
    return Path(sys.executable), None


def _package_path(pkg_dir: Path) -> str:
    """PYTHONPATH for a bundled service: its packages folder plus the folders its .pth files list.

    Packages are installed with ``pip --target``, and Python does not read .pth files in folders
    that come from PYTHONPATH. pywin32 (needed by Quiz's MCP library on Windows) lists its own
    folders (win32, win32/lib, pythonwin) only in pywin32.pth, so without this it cannot load.
    """
    entries = [str(ROOT_DIR), str(pkg_dir)]
    for pth in sorted(pkg_dir.glob("*.pth")):
        try:
            lines = pth.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or line.split(None, 1)[0] == "import":
                continue
            folder = (pkg_dir / line).resolve()
            if folder.is_dir() and str(folder) not in entries:
                entries.append(str(folder))
    return os.pathsep.join(entries)


def _resolve_static_dir() -> Path | None:
    env_override = os.environ.get("PLAYER_STATIC_DIR", "").strip()
    if env_override:
        p = Path(env_override)
        if p.is_dir():
            return p.resolve()
    for candidate in (ROOT_DIR / "static", ROOT_DIR / "app" / ".output" / "public"):
        if candidate.is_dir():
            return candidate.resolve()
    return None


def _setup_windows_job_object():
    """Create a Windows Job Object configured with KILL_ON_JOB_CLOSE so child exit is guaranteed."""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint32),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", ctypes.c_uint32),
                ("SchedulingClass", ctypes.c_uint32),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000, JobObjectExtendedLimitInformation = 9
        info.BasicLimitInformation.LimitFlags = 0x2000
        ok = kernel32.SetInformationJobObject(
            job,
            9,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            kernel32.CloseHandle(job)
            return None
        return job
    except Exception:
        return None


def _assign_to_windows_job(job, pid: int) -> None:
    if os.name != "nt" or not job:
        return
    try:
        kernel32 = ctypes.windll.kernel32
        # PROCESS_SET_QUOTA (0x0100) | PROCESS_TERMINATE (0x0001)
        handle = kernel32.OpenProcess(0x0101, False, int(pid))
        if handle:
            try:
                kernel32.AssignProcessToJobObject(job, handle)
            finally:
                kernel32.CloseHandle(handle)
    except Exception:
        pass


def _wait_ready(urls: list[str], timeout_s: float = 35.0) -> None:
    deadline = time.monotonic() + timeout_s
    pending = list(urls)
    while pending and time.monotonic() < deadline:
        for url in list(pending):
            try:
                resp = httpx.get(url, timeout=1.5)
                if resp.status_code == 200:
                    pending.remove(url)
            except httpx.RequestError:
                pass
        if pending:
            time.sleep(0.15)
    if pending:
        raise RuntimeError(f"Services did not become ready in time: {pending}")


def _open_browser_async(url: str) -> None:
    def _worker() -> None:
        try:
            _wait_ready([f"{url}/api/health"], timeout_s=60.0)
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser(description="Launch AI Arcade (Player build).")
    parser.add_argument("--port", type=int, default=3100)
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if args.data_dir:
        os.environ["ARCADE_DATA_DIR"] = str(Path(args.data_dir).resolve())

    data_dir = player_settings.get_data_dir()
    secrets_map = player_settings.ensure_runtime_secrets(data_dir)
    settings_file = player_settings.settings_path(data_dir)
    saved = player_settings.load_settings(settings_file)
    static_dir = _resolve_static_dir()

    if static_dir is None:
        print(
            "Warning: Static Nuxt directory was not found (run 'npm run generate' in app/). "
            "Starting API endpoints only.",
            file=sys.stderr,
        )

    host = "127.0.0.1"
    web_port = _pick_port(host, args.port)
    mystery_port = _pick_port(host, 8301)
    kitchen_port = _pick_port(host, 8302)
    quiz_port = _pick_port(host, 8303)

    site_url = f"http://{host}:{web_port}"
    db_path = (data_dir / "arcade.sqlite3").resolve()
    db_url = f"sqlite:///{db_path.as_posix()}"

    base_env = os.environ.copy()
    base_env["PYTHONPATH"] = str(ROOT_DIR)
    base_env["PLAYER_MODE"] = "true"
    base_env["ARCADE_DATA_DIR"] = str(data_dir)
    base_env["ARCADE_SETTINGS_PATH"] = str(settings_file)
    base_env["JWT_SECRET"] = secrets_map["JWT_SECRET"]
    base_env["INTERNAL_SECRET"] = secrets_map["INTERNAL_SECRET"]
    base_env["DATABASE_URL"] = db_url
    base_env["REDIS_URL"] = ""
    base_env["SITE_URL"] = site_url
    base_env["ALLOWED_ORIGIN"] = site_url
    base_env["COOKIE_SECURE"] = "false"
    base_env["MYSTERY_URL"] = f"http://{host}:{mystery_port}"
    base_env["KITCHEN_URL"] = f"http://{host}:{kitchen_port}"
    base_env["QUIZ_URL"] = f"http://{host}:{quiz_port}"
    # Game services reserve each model call against the gateway's daily token budget.
    base_env["GATEWAY_INTERNAL_URL"] = site_url
    base_env["MYSTERY_DATA_DIR"] = str((data_dir / "mystery_data").resolve())
    base_env["CALL_LOG_PATH"] = str((data_dir / "calls.sqlite3").resolve())
    base_env["CREWAI_TRACING_ENABLED"] = "false"
    base_env["OTEL_SDK_DISABLED"] = "true"
    base_env["CREWAI_TESTING"] = "true"
    if static_dir is not None:
        base_env["PLAYER_STATIC_DIR"] = str(static_dir)

    # Keep first-run Player settings separate from the developer .env.
    for k in (
        "LLM_PROVIDER",
        "LLM_MODEL",
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USER",
        "SMTP_PASS",
        "SMTP_FROM",
        "RESET_EMAIL_ENABLED",
    ):
        base_env[k] = saved.get(k, "false" if k == "RESET_EMAIL_ENABLED" else "")

    ports = {
        "mystery": mystery_port,
        "kitchen": kitchen_port,
        "quiz": quiz_port,
        "gateway": web_port,
    }

    job_handle = _setup_windows_job_object()
    procs: list[subprocess.Popen] = []
    stop_event = threading.Event()

    def _shutdown(*_args) -> None:
        stop_event.set()
        for proc in procs:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass

    signal.signal(signal.SIGINT, _shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _shutdown)

    try:
        # Start game services first so all upstreams are ready before gateway accepts traffic
        game_services = ("mystery", "kitchen", "quiz")
        for service in game_services:
            py, pkg_dir = _service_python(service)
            svc_env = dict(base_env)
            svc_env["SERVICE_NAME"] = service
            if pkg_dir is not None:
                svc_env["PYTHONPATH"] = _package_path(pkg_dir)
            proc = subprocess.Popen(
                [
                    str(py),
                    "-m",
                    "uvicorn",
                    f"{service}.main:app",
                    "--host",
                    host,
                    "--port",
                    str(ports[service]),
                    "--log-level",
                    os.environ.get("UVICORN_LOG_LEVEL", "warning"),
                ],
                cwd=ROOT_DIR,
                env=svc_env,
            )
            _assign_to_windows_job(job_handle, proc.pid)
            procs.append(proc)

        _wait_ready(
            [
                f"http://{host}:{mystery_port}/health",
                f"http://{host}:{kitchen_port}/health",
                f"http://{host}:{quiz_port}/health",
            ],
            # The first start after install is the slowest (CrewAI and ADK import thousands of
            # files, and antivirus scans each one), so allow two minutes.
            timeout_s=120.0,
        )

        # Now start gateway + static UI once all upstreams are ready
        gw_py, gw_pkg = _service_python("gateway")
        gw_env = dict(base_env)
        gw_env["SERVICE_NAME"] = "gateway"
        if gw_pkg is not None:
            gw_env["PYTHONPATH"] = _package_path(gw_pkg)
        gw_proc = subprocess.Popen(
            [
                str(gw_py),
                "-m",
                "uvicorn",
                "gateway.main:app",
                "--host",
                host,
                "--port",
                str(ports["gateway"]),
                "--log-level",
                os.environ.get("UVICORN_LOG_LEVEL", "warning"),
            ],
            cwd=ROOT_DIR,
            env=gw_env,
        )
        _assign_to_windows_job(job_handle, gw_proc.pid)
        procs.append(gw_proc)

        _wait_ready([f"http://{host}:{web_port}/api/health"], timeout_s=60.0)

        print(f"AI Arcade Player is running at {site_url}")
        print(f"Player data directory: {data_dir}")
        print("Close this window or press Ctrl+C to stop all arcade services.")

        if not args.no_browser:
            _open_browser_async(site_url)

        while not stop_event.is_set():
            if any(p.poll() is not None for p in procs):
                print("One of the AI Arcade services stopped unexpectedly.", file=sys.stderr)
                return 1
            time.sleep(0.3)
        return 0
    finally:
        for proc in procs:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except OSError:
                    pass
        if os.name == "nt" and job_handle:
            try:
                ctypes.windll.kernel32.CloseHandle(job_handle)
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
