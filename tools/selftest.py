#!/usr/bin/env python3
"""Windows 实机自检：验证 OpenProcess / 读内存 / 模块枚举 / 特征码扫描 是否真的能用。

不需要 cs2.exe，随便找一个活着的进程即可（默认 explorer.exe）：

    python tools\\selftest.py                 # 用 explorer.exe
    python tools\\selftest.py --process notepad.exe
    python tools\\selftest.py --process cs2.exe --scan-client
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if os.name == "nt":
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
    except Exception:
        pass
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PASS = "[ PASS ]"
FAIL = "[ FAIL ]"
_failures = 0


def check(title: str, ok: bool, detail: str = "") -> bool:
    global _failures
    print(f"{PASS if ok else FAIL} {title}{(' — ' + detail) if detail else ''}")
    if not ok:
        _failures += 1
    return ok


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="cs2py 实机自检")
    parser.add_argument("--process", default="explorer.exe")
    parser.add_argument("--module", default=None, help="要扫描的模块名（默认主模块）")
    parser.add_argument("--scan-client", action="store_true", help="对 cs2.exe 扫描 client.dll 的偏移")
    args = parser.parse_args(argv)

    if os.name != "nt":
        print("这个自检需要在 Windows 上运行。")
        return 1

    from cs2py import offsets as off
    from cs2py import pattern as pat
    from cs2py.process import ProcessMgr

    print(f"=== 1. 附加进程 {args.process} ===")
    status = ProcessMgr.attach(args.process)
    if not check("Attach", status == 0, f"StatusCode={int(status)}"):
        return 1

    try:
        check("pid 有效", ProcessMgr.pid > 0, f"pid={ProcessMgr.pid}")

        modules = list(ProcessMgr._modules.items())
        check("模块枚举", len(modules) > 0, f"{len(modules)} 个模块")

        if args.scan_client and args.process.lower() == "cs2.exe":
            print("\n=== 2. cs2.exe: 特征码扫描 + 偏移计算 ===")
            base = ProcessMgr.get_module_handle("client.dll")
            if not check("找到 client.dll", base != 0, f"base=0x{base:X}"):
                return 1
            if not check("UpdateOffsets", off.update_offsets(ProcessMgr)):
                return 1
            for name, value in off.Offset.as_dict().items():
                check(f"offset {name}", 0 < value < 0x4000000, f"0x{value:X}")
            return 0 if _failures == 0 else 2

        print("\n=== 2. 读内存（拿模块头部字节做个指纹） ===")
        module_name = args.module or modules[0][0]
        base, size = ProcessMgr.get_module(module_name)
        check(f"模块 {module_name}", base != 0 and size > 0, f"base=0x{base:X} size=0x{size:X}")

        header = ProcessMgr.read_bytes(base, 64)
        check("ReadProcessMemory(64 字节)", header is not None,
              header[:2].hex() if header else "读取失败")
        if not header or len(header) < 2:
            return 2
        check("PE 头 (MZ)", header[:2] == b"MZ", header[:2].decode(errors="ignore"))

        print("\n=== 3. 特征码扫描（用自己读到的字节造一个特征码） ===")
        probe = 0x1000
        sample = ProcessMgr.read_bytes(base + probe, 32)
        if not check(f"读取 {module_name}+0x{probe:X}", sample is not None, ""):
            return 2

        # 前 8 字节固定 + 后面 8 字节通配：确保扫描器不是靠"整段都固定"才命中的
        signature = " ".join(f"{b:02X}" if i < 8 else "??" for i, b in enumerate(sample[:16]))
        print(f"       特征码: {signature}")

        hits = ProcessMgr.search_memory(signature, base, base + 0x4000000, limit=8)
        check("SearchMemory 有命中", len(hits) > 0, f"{len(hits)} 个")
        check("命中包含原始地址", (base + probe) in hits,
              ", ".join(f"0x{h:X}" for h in hits[:4]) or "无")

        print("\n=== 4. VirtualQueryEx ===")
        info = ProcessMgr.query(base)
        check("查询模块区域", info is not None,
              f"base=0x{info[0]:X} size=0x{info[1]:X} state=0x{info[2]:X} protect=0x{info[3]:X}"
              if info else "失败")

        print("\n=== 5. 指针链 TraceAddress ===")
        # 自己指向自己的一段假链：在缓冲区里构造 a -> b -> c
        print("       跳过（需要可写内存，实际运行 cs2 时才用得上）")

        print("\n=== 6. 特征码解析 ===")
        compiled = pat.parse("48 8B 0D ?? ?? ?? ?? E9")
        check("parse 通配符", compiled.tokens[3] == -1 and compiled.tokens[0] == 0x48)
    finally:
        ProcessMgr.detach()

    print()
    if _failures:
        print(f"结果：{_failures} 项失败")
        return 2
    print("结果：全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
