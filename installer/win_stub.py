"""AIArcade.exe: a tiny Windows starter that hands over to the bundled Python.

PyInstaller freezes this file, not launcher.py. A frozen launcher would run on PyInstaller's
trimmed copy of the standard library, which lacks modules the gateway packages need at runtime
(urllib.request, for one). So this stub only finds the full bundled runtime in python\\ next to
it and runs launcher.py with it, the same way the Linux AppImage does. It uses the standard
library alone, so nothing it needs can be missing.

The launcher runs inside a Windows job object that kills it when this process ends, however it
ends (window closed, Task Manager, crash). The launcher keeps its own job for the four game
services, so they stop with it and no game is left running in the background.
"""

from __future__ import annotations

import ctypes
import signal
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _kill_with_me(proc: subprocess.Popen) -> object | None:
    """Put proc in a job that Windows kills when this process exits. Returns the job handle."""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _ExtendedLimits()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        kernel32.SetInformationJobObject(
            wintypes.HANDLE(job), _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
            ctypes.byref(info), ctypes.sizeof(info),
        )
        kernel32.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(int(proc._handle)))
        return job  # kept open until this process exits; Windows then closes it and kills the job
    except Exception:
        return None


def main() -> int:
    app_dir = Path(sys.executable).resolve().parent
    python = app_dir / "python" / "python.exe"
    launcher = app_dir / "launcher.py"
    for required in (python, launcher):
        if not required.exists():
            print(f"AI Arcade is incomplete: {required} is missing. Please reinstall.")
            input("Press Enter to close...")
            return 1
    # Ctrl+C and closing the window reach the launcher directly (it shares this console)
    # and the launcher stops the games; this stub just waits for it to finish.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    proc = subprocess.Popen([str(python), str(launcher), *sys.argv[1:]], cwd=str(app_dir))
    _job = _kill_with_me(proc)  # noqa: F841 - the handle must stay open while we wait
    return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
