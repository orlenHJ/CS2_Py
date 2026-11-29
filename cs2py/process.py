"""进程管理器：附加进程、读/写内存、遍历模块、特征码扫描。

对应 C++ 工程：Utils/ProcessManager.hpp + Utils/MemorySearch.cpp
所有"读失败返回 False"的语义在这里换成"返回 None / False"，方便 Python 里判断。
"""

from __future__ import annotations

import enum
import struct

from . import pattern as pattern_mod
from . import winapi as w

# 与 C++ 里的 BLOCKMAXSIZE 一致：每次 ReadProcessMemory 的大小
BLOCKMAX_SIZE = 409600


class StatusCode(enum.IntEnum):
    SUCCEED = 0
    FAILED_PROCESS_ID = 1
    FAILED_HANDLE = 2
    FAILED_MODULE = 3


class ProcessManager:
    def __init__(self) -> None:
        self.handle: int = 0
        self.pid: int = 0
        self.process_name: str = ""
        self.last_error: int = 0
        self._modules: dict[str, tuple[int, int]] = {}  # 小写模块名 -> (基址, 大小)
        self._module_paths: dict[str, str] = {}  # 小写模块名 -> 磁盘路径

    # ------------------------------------------------------------ 附加 / 分离

    def attach(self, process_name: str) -> StatusCode:
        self.process_name = process_name
        self.pid = self.get_process_id(process_name)
        if not self.pid:
            return StatusCode.FAILED_PROCESS_ID

        # C++ 用 PROCESS_ALL_ACCESS；这里先用最小权限，失败再退回全权限
        handle = w.kernel32.OpenProcess(
            w.PROCESS_VM_READ | w.PROCESS_QUERY_INFORMATION, False, self.pid
        )
        if not handle:
            handle = w.kernel32.OpenProcess(w.PROCESS_ALL_ACCESS, False, self.pid)
        if not handle:
            self.last_error = w.last_error()
            return StatusCode.FAILED_HANDLE
        self.handle = handle

        if not self.load_modules():
            return StatusCode.FAILED_MODULE
        return StatusCode.SUCCEED

    def detach(self) -> None:
        if self.handle:
            w.close_handle(self.handle)
        self.handle = 0
        self.pid = 0
        self.process_name = ""
        self._modules.clear()
        self._module_paths.clear()

    def is_active(self) -> bool:
        if not self.handle:
            return False
        code = w.wt.DWORD(0)
        if not w.kernel32.GetExitCodeProcess(w.wt.HANDLE(self.handle), w.ctypes.byref(code)):
            return False
        return code.value == w.STILL_ACTIVE

    # ------------------------------------------------------------ 进程 / 模块

    @staticmethod
    def get_process_id(process_name: str) -> int:
        snapshot = w.kernel32.CreateToolhelp32Snapshot(w.TH32CS_SNAPPROCESS, 0)
        if snapshot == w.INVALID_HANDLE_VALUE:
            return 0
        try:
            entry = w.PROCESSENTRY32W()
            entry.dwSize = w.ctypes.sizeof(entry)
            if not w.kernel32.Process32FirstW(w.wt.HANDLE(snapshot), w.ctypes.byref(entry)):
                return 0
            target = process_name.lower()
            while True:
                if entry.szExeFile.lower() == target:
                    return int(entry.th32ProcessID)
                if not w.kernel32.Process32NextW(w.wt.HANDLE(snapshot), w.ctypes.byref(entry)):
                    return 0
        finally:
            w.close_handle(snapshot)

    def load_modules(self) -> bool:
        """一次枚举全部模块，等价于 C++ 的 GetProcessModuleHandle（只是缓存起来）。"""
        self._modules.clear()
        self._module_paths.clear()
        snapshot = w.kernel32.CreateToolhelp32Snapshot(
            w.TH32CS_SNAPMODULE | w.TH32CS_SNAPMODULE32, self.pid
        )
        if snapshot == w.INVALID_HANDLE_VALUE:
            return False
        try:
            entry = w.MODULEENTRY32W()
            entry.dwSize = w.ctypes.sizeof(entry)
            if not w.kernel32.Module32FirstW(w.wt.HANDLE(snapshot), w.ctypes.byref(entry)):
                return False
            while True:
                base = w.ctypes.cast(entry.modBaseAddr, w.ctypes.c_void_p).value or 0
                name = entry.szModule.lower()
                self._modules[name] = (int(base), int(entry.modBaseSize))
                self._module_paths[name] = entry.szExePath
                if not w.kernel32.Module32NextW(w.wt.HANDLE(snapshot), w.ctypes.byref(entry)):
                    break
        finally:
            w.close_handle(snapshot)
        return bool(self._modules)

    def get_module_path(self, module_name: str) -> str:
        """模块在磁盘上的路径（读文件版本号时会用到）。"""
        return self._module_paths.get(module_name.lower(), "")

    def get_module(self, module_name: str) -> tuple[int, int]:
        """返回 (模块基址, 模块大小)；找不到返回 (0, 0)。"""
        return self._modules.get(module_name.lower(), (0, 0))

    def get_module_handle(self, module_name: str) -> int:
        return self.get_module(module_name)[0]

    # ------------------------------------------------------------ 读内存

    def read_bytes(self, address: int, size: int) -> bytes | None:
        return w.read_process_memory(self.handle, address, size)

    def _read(self, address: int, fmt: str):
        size = struct.calcsize(fmt)
        data = self.read_bytes(address, size)
        if data is None:
            return None
        return struct.unpack(fmt, data)[0]

    def read_i8(self, address: int) -> int | None:
        return self._read(address, "<b")

    def read_u8(self, address: int) -> int | None:
        return self._read(address, "<B")

    def read_i16(self, address: int) -> int | None:
        return self._read(address, "<h")

    def read_u16(self, address: int) -> int | None:
        return self._read(address, "<H")

    def read_i32(self, address: int) -> int | None:
        return self._read(address, "<i")

    def read_u32(self, address: int) -> int | None:
        return self._read(address, "<I")

    def read_u64(self, address: int) -> int | None:
        return self._read(address, "<Q")

    def read_f32(self, address: int) -> int | None:
        return self._read(address, "<f")

    def read_vec3(self, address: int) -> tuple[float, float, float] | None:
        data = self.read_bytes(address, 12)
        if data is None:
            return None
        return struct.unpack("<3f", data)

    def read_vec2(self, address: int) -> tuple[float, float] | None:
        data = self.read_bytes(address, 8)
        if data is None:
            return None
        return struct.unpack("<2f", data)

    def read_string(self, address: int, size: int = 260) -> str | None:
        data = self.read_bytes(address, size)
        if data is None:
            return None
        return data.split(b"\x00", 1)[0].decode("utf-8", errors="ignore")

    # ------------------------------------------------------------ 写内存（后续 aimbot/bhop 用）

    def write_bytes(self, address: int, data: bytes) -> bool:
        return w.write_process_memory(self.handle, address, data)

    def write_i32(self, address: int, value: int) -> bool:
        return self.write_bytes(address, struct.pack("<i", value))

    def write_vec2(self, address: int, x: float, y: float) -> bool:
        return self.write_bytes(address, struct.pack("<2f", x, y))

    # ------------------------------------------------------------ 指针链

    def trace_address(self, base_address: int, offsets: list[int]) -> int:
        """等价 C++ ProcessManager::TraceAddress(base, {0x10, 0x20, 0x0})。"""
        if not offsets:
            return base_address
        address = self.read_u64(base_address)
        if not address:
            return 0
        for offset in offsets[:-1]:
            address = self.read_u64(address + offset)
            if not address:
                return 0
        return 0 if address == 0 else address + offsets[-1]

    # ------------------------------------------------------------ 特征码扫描

    def query(self, address: int):
        return w.virtual_query_ex(self.handle, address)

    def search_memory(
        self, signature: str, start_address: int, end_address: int, limit: int = 1
    ) -> list[int]:
        """在 [start, end) 里搜特征码，返回命中地址列表（最多 limit 个）。

        与 C++ 版本一致：按 VirtualQueryEx 的区域逐块扫描；
        改进点：块之间保留 overlap，避免命中刚好跨块时漏掉。
        """
        compiled = pattern_mod.parse(signature)
        signature_len = len(compiled)
        overlap = signature_len - 1

        results: list[int] = []
        seen: set[int] = set()
        cursor = start_address

        while cursor < end_address:
            info = self.query(cursor)
            if info is None:
                break
            base, region_size, state, protect = info
            if region_size <= 0:
                break

            readable = (
                state == w.MEM_COMMIT
                and not (protect & w.PAGE_GUARD)
                and (protect & 0xFF) != w.PAGE_NOACCESS
            )
            region_end = min(base + region_size, end_address)

            if readable:
                position = max(base, cursor, start_address)
                while position < region_end:
                    size = min(BLOCKMAX_SIZE, region_end - position)
                    buffer = self.read_bytes(position, size)
                    if buffer is None or len(buffer) != size:
                        # 整块读失败（区域里有不可读页），退化成按页读，避免整段漏扫
                        buffer = self._read_pagewise(position, size)
                    if buffer:
                        for offset in pattern_mod.find_all(buffer, compiled):
                            hit = position + offset
                            if hit not in seen and start_address <= hit < end_address:
                                seen.add(hit)
                                results.append(hit)
                                if len(results) >= limit:
                                    return results
                    position += max(1, size - overlap)

            next_cursor = base + region_size
            cursor = next_cursor if next_cursor > cursor else cursor + 0x1000

        return results

    def _read_pagewise(self, address: int, size: int) -> bytes | None:
        """按 4KB 页读，跳过读不到的页（用 0 填充，保证偏移不乱）。"""
        page = 0x1000
        parts = []
        got_any = False
        for offset in range(0, size, page):
            chunk_size = min(page, size - offset)
            data = self.read_bytes(address + offset, chunk_size)
            if data is None or len(data) != chunk_size:
                parts.append(b"\x00" * chunk_size)
            else:
                parts.append(data)
                got_any = True
        return b"".join(parts) if got_any else None


# 与 C++ 一样提供全局单例：ProcessMgr
ProcessMgr = ProcessManager()
