"""Stdlib-only test orchestrator across root and service virtual environments."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SERVICES = ("gateway", "mystery", "kitchen", "quiz")


def venv_python(venv_dir: Path) -> Path:
    """Return the Python interpreter path inside a virtual environment."""
    win = venv_dir / "Scripts" / "python.exe"
    if win.exists():
        return win
    return venv_dir / "bin" / "python"


def has_test_files(tests_dir: Path) -> bool:
    """Return True if tests_dir contains at least one pytest test file."""
    if not tests_dir.is_dir():
        return False
    return any(tests_dir.rglob("test_*.py")) or any(tests_dir.rglob("*_test.py"))


def run_step(label: str, cmd: list[str]) -> bool:
    """Run a command, streaming its output, and return True on zero exit."""
    print(f"\n=== {label} ===")
    print("+", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=ROOT_DIR)
    ok = proc.returncode == 0
    print(f"--- {label}: {'PASS' if ok else 'FAIL'} (exit {proc.returncode}) ---")
    return ok


def main() -> int:
    results: list[tuple[str, bool, str]] = []

    root_py = venv_python(ROOT_DIR / ".venv")
    if not root_py.exists():
        print(f"Missing root venv interpreter at {root_py}", file=sys.stderr)
        return 1

    ok_root = run_step("root (tests/)", [str(root_py), "-m", "pytest", "-v"])
    results.append(("root", ok_root, "pytest"))

    for service in SERVICES:
        py = venv_python(ROOT_DIR / service / ".venv")
        if not py.exists():
            print(f"Missing {service} venv interpreter at {py}", file=sys.stderr)
            results.append((service, False, "missing venv"))
            continue

        ok_ver = run_step(
            f"{service} (venv check)",
            [str(py), "-c", "import sys; print(sys.version)"],
        )
        if not ok_ver:
            results.append((service, False, "venv check"))
            continue

        svc_tests = ROOT_DIR / service / "tests"
        if has_test_files(svc_tests):
            ok_svc = run_step(
                f"{service} ({service}/tests)",
                [str(py), "-m", "pytest", "-v", str(svc_tests)],
            )
            results.append((service, ok_svc, "pytest"))
        else:
            results.append((service, True, "venv ready (no service tests yet)"))

    print("\n=== Summary ===")
    all_passed = True
    for name, ok, detail in results:
        status = "PASS" if ok else "FAIL"
        print(f"  {name:10s} {status:4s}  [{detail}]")
        if not ok:
            all_passed = False

    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
