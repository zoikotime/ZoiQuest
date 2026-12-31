"""Memory, with the standard library only: what this process and its child processes hold, what is free
on the computer, and giving memory back.

rss_bytes() is the memory the process holds in RAM now (the working set on Windows), and
peak_rss_bytes() the most it has held. available_bytes() is what programs can still have. All return
None where they cannot be read.

lend() gives the memory a process holds back to the computer (Windows). Nothing is lost: the pages stay
where they are until another program needs the room, and come back one by one as they are used. A worker
that waits, rests or only checks links lends its memory this way, so others can work. What a resting
program uses again and again stays with it (RESTING_BYTES): bringing that back each time would only cost
processor time.
"""

import ctypes
import os
import sys
from collections.abc import Iterable
from ctypes import wintypes
from dataclasses import dataclass


class _Counters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_char * 260),
    ]


RESTING_BYTES = 23_000_000

_PROCESSES = 0x2  # TH32CS_SNAPPROCESS
_LOOK_AND_LEND = 0x1000 | 0x0100  # PROCESS_QUERY_LIMITED_INFORMATION and PROCESS_SET_QUOTA
_INVALID = ctypes.c_void_p(-1).value
_RUNNING = 259  # the exit code of a process that has not ended


def _kernel32():
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    library.GetCurrentProcess.restype = wintypes.HANDLE
    library.OpenProcess.restype = wintypes.HANDLE
    library.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    library.CloseHandle.argtypes = [wintypes.HANDLE]
    library.K32EmptyWorkingSet.argtypes = [wintypes.HANDLE]
    library.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
    library.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    library.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    for name in ("Process32First", "Process32Next"):
        getattr(library, name).argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    library.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    library.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    return library


def _windows(handle=None) -> _Counters | None:
    kernel32 = _kernel32()
    counters = _Counters()
    counters.cb = ctypes.sizeof(_Counters)
    handle = handle or kernel32.GetCurrentProcess()
    if not kernel32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        return None
    return counters


def _proc(path: str, field: str) -> int | None:
    try:
        with open(path, encoding="ascii") as status:
            for line in status:
                if line.startswith(field + ":"):
                    return int(line.split()[1]) * 1024
    except OSError:
        return None
    return None


def _proc_status(field: str) -> int | None:
    return _proc(f"/proc/{os.getpid()}/status", field)


def rss_bytes() -> int | None:
    if sys.platform == "win32":
        counters = _windows()
        return counters.WorkingSetSize if counters else None
    return _proc_status("VmRSS")


def peak_rss_bytes() -> int | None:
    if sys.platform == "win32":
        counters = _windows()
        return counters.PeakWorkingSetSize if counters else None
    return _proc_status("VmHWM")


def available_bytes() -> int | None:
    if sys.platform == "win32":
        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(_MemoryStatus)
        return status.ullAvailPhys if _kernel32().GlobalMemoryStatusEx(ctypes.byref(status)) else None
    return _proc("/proc/meminfo", "MemAvailable")


# Child processes (Windows only; elsewhere there are none to see) -----------------------------------


@dataclass(frozen=True)
class Process:
    pid: int
    rss: int
    cpu_seconds: float
    began: float  # on Windows' own clock, to tell apart two processes that had the same number


def _seconds(time: wintypes.FILETIME) -> float:
    return ((time.dwHighDateTime << 32) + time.dwLowDateTime) / 10_000_000


def _times(kernel32, handle) -> tuple[float, float] | None:
    """When the process began, and the processor time it has used."""
    began, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
    parts = [ctypes.byref(t) for t in (began, ended, kernel, user)]
    if not kernel32.GetProcessTimes(handle, *parts):
        return None
    return _seconds(began), _seconds(kernel) + _seconds(user)


def _look(kernel32, pid: int) -> Process | None:
    handle = kernel32.OpenProcess(_LOOK_AND_LEND, False, pid)
    if not handle:
        return None
    try:
        code = wintypes.DWORD()
        times, counters = _times(kernel32, handle), _windows(handle)
        ended = not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != _RUNNING
    finally:
        kernel32.CloseHandle(handle)
    if ended or times is None or counters is None:
        return None
    return Process(pid, counters.WorkingSetSize, times[1], times[0])


def running(pid: int) -> Process | None:
    """The process with this number, while it runs (Windows only)."""
    return _look(_kernel32(), pid) if sys.platform == "win32" else None


def child_processes() -> list[Process]:
    """The processes this one started, and those they started, such as the browser that renders pages."""
    if sys.platform != "win32":
        return []
    kernel32 = _kernel32()
    snapshot = kernel32.CreateToolhelp32Snapshot(_PROCESSES, 0)
    if snapshot in (None, _INVALID):
        return []
    children: dict[int, list[int]] = {}
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(_ProcessEntry)
        more = kernel32.Process32First(snapshot, ctypes.byref(entry))
        while more:
            children.setdefault(entry.th32ParentProcessID, []).append(entry.th32ProcessID)
            more = kernel32.Process32Next(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    mine = _times(kernel32, kernel32.GetCurrentProcess())
    found: list[Process] = []
    looked = {os.getpid()}
    waiting = [os.getpid()]
    while waiting:
        for pid in children.get(waiting.pop(), []):
            if pid in looked:
                continue
            looked.add(pid)
            process = _look(kernel32, pid)
            # An older process only has the number of one that this process started: Windows uses
            # numbers again.
            if process is None or mine is None or process.began < mine[0]:
                continue
            found.append(process)
            waiting.append(pid)
    return found


def held_mb() -> float:
    """What this process and its child processes hold in RAM now, in MB."""
    return ((rss_bytes() or 0) + sum(p.rss for p in child_processes())) / 1_000_000


def lend(processes: Iterable[Process] | None = None) -> bool:
    """Gives back the memory of the given child processes, or without any, this process's own. One that
    holds little keeps it. Returns whether it could."""
    if sys.platform != "win32":
        return False
    kernel32 = _kernel32()
    if processes is None:
        return _empty(kernel32, kernel32.GetCurrentProcess())
    lent = True
    for process in processes:
        handle = kernel32.OpenProcess(_LOOK_AND_LEND, False, process.pid)
        if not handle:
            lent = False  # it has ended meanwhile
            continue
        try:
            lent = _empty(kernel32, handle) and lent
        finally:
            kernel32.CloseHandle(handle)
    return lent


def _empty(kernel32, handle) -> bool:
    counters = _windows(handle)
    if counters is not None and counters.WorkingSetSize <= RESTING_BYTES:
        return True
    return bool(kernel32.K32EmptyWorkingSet(handle))
