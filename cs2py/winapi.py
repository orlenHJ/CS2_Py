"""Windows API 声明（ctypes 版）。

对应 C++ 工程：Utils/ProcessManager.hpp 用到的
OpenProcess / ReadProcessMemory / VirtualQueryEx / Toolhelp32 等，全部在这里做声明。
只依赖标准库 ctypes，不需要 pip 安装任何东西。
"""

from __future__ import annotations

import ctypes
import os
import struct
from ctypes import wintypes as wt

IS_WINDOWS = os.name == "nt"

if not IS_WINDOWS:  # 让 import 阶段就给出清晰提示，而不是后面莫名其妙的 AttributeError
    raise RuntimeError(
        "cs2py.winapi 只能在 Windows 上使用（WSL / Linux 读不到 cs2.exe 的内存）。\n"
        "请用 Windows 的 python.exe 运行，例如：C:\\...\\Python312\\python.exe run.py"
    )

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ---------------------------------------------------------------- 常量
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010

PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_ALL_ACCESS = 0x1F0FFF

MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_FREE = 0x10000

PAGE_NOACCESS = 0x01
PAGE_GUARD = 0x100

MAX_PATH = 260
MAX_MODULE_NAME32 = 255

STILL_ACTIVE = 259

# ---------------------------------------------------------------- 结构体


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wt.DWORD),
        ("szExeFile", wt.WCHAR * MAX_PATH),
    ]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("th32ModuleID", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("GlblcntUsage", wt.DWORD),
        ("ProccntUsage", wt.DWORD),
        ("modBaseAddr", ctypes.POINTER(ctypes.c_byte)),
        ("modBaseSize", wt.DWORD),
        ("hModule", wt.HMODULE),
        ("szModule", wt.WCHAR * (MAX_MODULE_NAME32 + 1)),
        ("szExePath", wt.WCHAR * MAX_PATH),
    ]


class MEMORY_BASIC_INFORMATION64(ctypes.Structure):
    """x64 版 MEMORY_BASIC_INFORMATION（含 PartitionId 字段）。"""

    _fields_ = [
        ("BaseAddress", ctypes.c_ulonglong),
        ("AllocationBase", ctypes.c_ulonglong),
        ("AllocationProtect", wt.DWORD),
        ("PartitionId", wt.WORD),
        ("RegionSize", ctypes.c_ulonglong),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
    ]


# ---------------------------------------------------------------- 函数签名

kernel32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE

kernel32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = wt.BOOL
kernel32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wt.BOOL

kernel32.Module32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32FirstW.restype = wt.BOOL
kernel32.Module32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32NextW.restype = wt.BOOL

kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE

kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL

kernel32.ReadProcessMemory.argtypes = [
    wt.HANDLE,
    wt.LPCVOID,
    wt.LPVOID,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.ReadProcessMemory.restype = wt.BOOL

kernel32.WriteProcessMemory.argtypes = [
    wt.HANDLE,
    wt.LPVOID,
    wt.LPCVOID,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.WriteProcessMemory.restype = wt.BOOL

kernel32.VirtualQueryEx.argtypes = [
    wt.HANDLE,
    wt.LPCVOID,
    ctypes.POINTER(MEMORY_BASIC_INFORMATION64),
    ctypes.c_size_t,
]
kernel32.VirtualQueryEx.restype = ctypes.c_size_t

kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.GetExitCodeProcess.restype = wt.BOOL

kernel32.GetLastError.restype = wt.DWORD


# ---------------------------------------------------------------- 薄封装


def last_error() -> int:
    return ctypes.get_last_error()


def read_process_memory(handle: int, address: int, size: int) -> bytes | None:
    """ReadProcessMemory 的薄封装，失败返回 None（对应 C++ 里 ReadMemory 返回 false）。"""
    if not handle or not address or size <= 0:
        return None
    buf = ctypes.create_string_buffer(size)
    read = ctypes.c_size_t(0)
    ok = kernel32.ReadProcessMemory(
        wt.HANDLE(handle), wt.LPCVOID(address), buf, size, ctypes.byref(read)
    )
    if not ok or read.value != size:
        return None
    return buf.raw[: size]


def write_process_memory(handle: int, address: int, data: bytes) -> bool:
    if not handle or not address or not data:
        return False
    written = ctypes.c_size_t(0)
    ok = kernel32.WriteProcessMemory(
        wt.HANDLE(handle), wt.LPVOID(address), data, len(data), ctypes.byref(written)
    )
    return bool(ok) and written.value == len(data)


def virtual_query_ex(handle: int, address: int):
    """返回 (BaseAddress, RegionSize, State, Protect)；查询失败返回 None。"""
    mbi = MEMORY_BASIC_INFORMATION64()
    ret = kernel32.VirtualQueryEx(
        wt.HANDLE(handle), wt.LPCVOID(address), ctypes.byref(mbi), ctypes.sizeof(mbi)
    )
    if not ret:
        return None
    return (int(mbi.BaseAddress), int(mbi.RegionSize), int(mbi.State), int(mbi.Protect))


def close_handle(handle: int) -> None:
    if handle:
        kernel32.CloseHandle(wt.HANDLE(handle))


def pack(fmt: str, value) -> bytes:
    return struct.pack(fmt, value)
