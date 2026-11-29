"""跨平台子进程生命周期防护（Windows JobObject / Linux pdeathsig）与本地回环端口分配。"""

import ctypes
import signal
import socket
import sys


def allocate_loopback_port() -> int:
    """分配一个可用的本机 127.0.0.1 临时 TCP 端口。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        addr: tuple[str, int] = sock.getsockname()
        return int(addr[1])


class _WindowsJobGuard:
    """在 Windows 上将子进程纳入随父进程关闭自动终止的作业对象。"""

    def __init__(self) -> None:
        self._handle: int | None = None
        if sys.platform != "win32":
            return
        try:
            kernel32 = ctypes.windll.kernel32
            job = int(kernel32.CreateJobObjectW(None, None))
            if not job:
                return

            class _BasicLimit(ctypes.Structure):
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

            class _IoCounters(ctypes.Structure):
                _fields_ = [("ReadOperationCount", ctypes.c_uint64)] * 6

            class _ExtendedLimit(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _BasicLimit),
                    ("IoInfo", _IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            info = _ExtendedLimit()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            if ok:
                self._handle = job
            else:
                kernel32.CloseHandle(job)
        except Exception:
            self._handle = None

    def assign(self, pid: int) -> None:
        if sys.platform != "win32" or not self._handle:
            return
        try:
            kernel32 = ctypes.windll.kernel32
            proc = kernel32.OpenProcess(0x001F0FFF, False, pid)
            if proc:
                try:
                    kernel32.AssignProcessToJobObject(self._handle, proc)
                finally:
                    kernel32.CloseHandle(proc)
        except Exception:
            pass

    def close(self) -> None:
        if sys.platform == "win32" and self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


def linux_set_pdeathsig() -> None:
    """在 Linux 子进程 preexec_fn 中设置父进程退出时发送 SIGTERM。"""
    if sys.platform.startswith("linux"):
        try:
            libc = ctypes.CDLL("libc.so.6")
            libc.prctl(1, signal.SIGTERM)
        except Exception:
            pass
