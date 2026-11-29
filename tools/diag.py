#!/usr/bin/env python3
"""诊断脚本：搞清楚"为什么偏移扫描/读取失败"。

用法（管理员终端，游戏进图后）：
    python tools\\diag.py
    python tools\\diag.py --process cs2.exe --limit 8

输出分五块：
    1. 进程 / 模块 / 游戏版本
    2. 7 个特征码逐个扫描结果（含"放宽成前 6 字节"的复扫）
    3. dump 静态偏移（build 14201）里 4 个指针是否有效
    4. GlobalVars 内容（maxclients / curtime / interval / mapname）—— 判断版本 & 是否在对局
    5. 实体列表粗测（64 个槽位的原始内容、本机 controller/pawn、pawn 坐标）
"""

from __future__ import annotations

import argparse
import ctypes
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if os.name == "nt":
    try:
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
    except Exception:
        pass
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# --------------------------------------------------------------------------- 版本信息


def get_file_version(path: str) -> str:
    """读 exe 的文件版本号（e.g. 1.40.8.7）。"""
    if not path or not os.path.isfile(path):
        return "(找不到文件)"
    try:
        version = ctypes.WinDLL("version", use_last_error=True)
        version.GetFileVersionInfoSizeW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint)]
        version.GetFileVersionInfoSizeW.restype = ctypes.c_uint
        version.GetFileVersionInfoW.argtypes = [
            ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p
        ]
        version.GetFileVersionInfoW.restype = ctypes.c_bool
        version.VerQueryValueW.argtypes = [
            ctypes.c_void_p, ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint),
        ]
        version.VerQueryValueW.restype = ctypes.c_bool

        handle = ctypes.c_uint(0)
        size = version.GetFileVersionInfoSizeW(path, ctypes.byref(handle))
        if not size:
            return "(无版本信息)"
        buffer = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(path, 0, size, buffer):
            return "(读取失败)"

        pointer = ctypes.c_void_p()
        length = ctypes.c_uint()
        if not version.VerQueryValueW(
            buffer, "\\VarFileInfo\\Translation",
            ctypes.byref(pointer), ctypes.byref(length),
        ):
            return "(无翻译表)"
        translations = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_ushort * 2)).contents
        for key in ("FileVersion", "ProductVersion"):
            sub = f"\\StringFileInfo\\{translations[0]:04x}{translations[1]:04x}\\{key}"
            if version.VerQueryValueW(buffer, sub, ctypes.byref(pointer), ctypes.byref(length)):
                text = ctypes.wstring_at(pointer.value).strip("\x00").strip()
                if text:
                    return text
        return "(空)"
    except Exception as exc:  # noqa: BLE001
        return f"(异常: {exc})"


def get_steam_buildid(exe_path: str) -> str:
    """从 Steam 的 appmanifest_730.acf 里读 buildid。"""
    if not exe_path:
        return "(未知)"
    parts = exe_path.replace("/", "\\").split("\\")
    for index in range(len(parts) - 1, -1, -1):
        if parts[index].lower() == "steamapps":
            manifest = os.path.join(*parts[: index + 1], "appmanifest_730.acf")
            try:
                with open(manifest, "r", encoding="utf-8", errors="ignore") as handle:
                    match = re.search(r'"buildid"\s+"(\d+)"', handle.read())
                if match:
                    return match.group(1)
            except OSError:
                return f"(读不到 {manifest})"
            return f"(没有 {manifest})"
    return "(不是 Steam 库路径)"


# --------------------------------------------------------------------------- 小工具


def fmt(value, spec="{}") -> str:
    if value is None:
        return "读失败"
    try:
        return spec.format(value)
    except Exception:  # noqa: BLE001
        return str(value)


def section(title: str) -> None:
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


# --------------------------------------------------------------------------- 主流程


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="cs2py 诊断")
    parser.add_argument("--process", default="cs2.exe")
    parser.add_argument("--module", default="client.dll", help="要扫描的模块（默认 client.dll）")
    parser.add_argument("--limit", type=int, default=8, help="实体粗测时打印几个槽位")
    args = parser.parse_args(argv)

    if os.name != "nt":
        print("这个诊断需要在 Windows 上运行。")
        return 1

    from cs2py import offsets as off
    from cs2py.process import ProcessMgr

    section("1. 进程 / 模块 / 版本")
    status = ProcessMgr.attach(args.process)
    if status != 0:
        print(f"[ERROR] 附加 {args.process} 失败，StatusCode={int(status)}，"
              f"GetLastError={ProcessMgr.last_error}")
        print("        - 1: 进程不存在    - 2: OpenProcess 失败(多半没提权)    - 3: 拿不到模块列表")
        return 1

    try:
        exe_path = ProcessMgr.get_module_path(args.process)
        base, size = ProcessMgr.get_module(args.module)
        print(f"  pid            : {ProcessMgr.pid}")
        print(f"  进程路径       : {exe_path}")
        print(f"  exe 文件版本   : {get_file_version(exe_path)}")
        print(f"  Steam buildid  : {get_steam_buildid(exe_path)}")
        print(f"  目标模块       : {args.module} base=0x{base:X} size=0x{size:X} ({size / 1048576:.1f} MB)")
        if base == 0:
            print(f"[ERROR] 进程里没有 {args.module}（还在启动中？）")
            return 2

        # ---------------------------------------------------------------- 2
        section("2. 特征码逐个扫描（范围 = 目标模块整个大小）")
        failures = []
        scan_end = base + (size or off.Offset.SCAN_LIMIT)
        for name, (signature, adjust) in off.SIGNATURE_TABLE.items():
            hits = ProcessMgr.search_memory(signature, base, scan_end, limit=5)
            note = f" (额外处理: {adjust})" if adjust else ""
            if not hits:
                print(f"  [MISS] {name:<22} 命中 0 个{note}")
                print(f"         签名: {signature}")
                prefix = " ".join(signature.split()[:6])
                relaxed = ProcessMgr.search_memory(prefix, base, scan_end, limit=5)
                if relaxed:
                    rvas = ", ".join(f"0x{h - base:X}" for h in relaxed[:3])
                    print(f"         放宽为前 6 字节 {prefix!r} -> 命中 {len(relaxed)} 个，RVA: {rvas}")
                else:
                    print(f"         放宽为前 6 字节 {prefix!r} -> 仍然 0 个命中")
                failures.append(name)
                continue
            address, hit = off.resolve_signature(
                ProcessMgr, name, base, size or off.Offset.SCAN_LIMIT
            )
            rva = address - base if address else 0
            state = "OK" if address else "命中但解析失败"
            print(f"  [{state:<4}] {name:<22} 命中 {len(hits)} 个  首个=0x{hit:X}  RVA=0x{rva:X}{note}")

        if args.module.lower() != "client.dll":
            print()
            print(f"[i] 目标模块是 {args.module}，跳过 3/4/5 块（那些只对 client.dll 有意义）")
            return 0

        scan_ok = not failures

        # ---------------------------------------------------------------- 3
        section("3. dump 静态偏移验证（cs2-dumper build 14201）")
        checks = off.check_static_offsets(ProcessMgr)
        for name, rva in off.STATIC_OFFSETS.items():
            if rva == 0:
                print(f"  [SKIP] {name:<22} dump 里没有")
                continue
            value, ok = checks[name]
            kind = "指针" if name in off.POINTER_OFFSETS else "数据"
            print(f"  [{'OK' if ok else 'BAD':<4}] {name:<22} client.dll+0x{rva:X} ({kind}) -> 0x{value:X}")
        static_ok = off.static_offsets_usable(ProcessMgr)

        # 选一套可用偏移
        mode = None
        if scan_ok:
            off.update_offsets(ProcessMgr)
            mode = "scan"
        elif static_ok:
            off.apply_static_offsets()
            mode = "static"
        print(f"  -> 使用模式: {mode or '无可用偏移'}")

        if mode is None:
            section("结论")
            print("  特征码和静态偏移都不可用：客户端版本与工程内置的 build 14201 不一致。")
            print("  需要：1) 用 cs2-dumper 对当前客户端重新 dump；")
            print("        2) 更新 cs2py/offsets.py 的 STATIC_OFFSETS / Entity / Pawn；")
            print("        3) 签名失效的话一并更新 Signatures。")
            return 3

        # ---------------------------------------------------------------- 4
        section("4. GlobalVars 内容（判断版本是否匹配 + 是否在对局中）")
        globals_pointer = ProcessMgr.read_u64(base + off.Offset.GLOBAL_VARS)
        print(f"  dwGlobalVars 指针 = 0x{(globals_pointer or 0):X}")
        if not off.plausible_pointer(globals_pointer):
            print("  [BAD] 指针不可用，GlobalVars 偏移可能已过期")
        else:
            real_time = ProcessMgr.read_f32(globals_pointer + off.GlobalVar.REAL_TIME)
            frame_count = ProcessMgr.read_i32(globals_pointer + off.GlobalVar.FRAME_COUNT)
            max_clients = ProcessMgr.read_i32(globals_pointer + off.GlobalVar.MAX_CLIENTS)
            interval = ProcessMgr.read_f32(globals_pointer + off.GlobalVar.INTERVAL_PER_TICK)
            current_time = ProcessMgr.read_f32(globals_pointer + off.GlobalVar.CURRENT_TIME)
            tick_count = ProcessMgr.read_i32(globals_pointer + off.GlobalVar.TICK_COUNT)
            map_name = ProcessMgr.read_string(globals_pointer + off.GlobalVar.CURRENT_MAP_NAME, 64)
            print(f"  m_fRealTime       = {fmt(real_time, '{:.3f}')}")
            print(f"  m_nFrameCount     = {fmt(frame_count)}")
            print(f"  m_nMaxClients     = {fmt(max_clients)}")
            print(f"  m_flIntervalPerTick = {fmt(interval, '{:.6f}')}")
            print(f"  m_flCurTime       = {fmt(current_time, '{:.3f}')}")
            print(f"  m_nTickCount      = {fmt(tick_count)}")
            print(f"  current map name  = {map_name!r}")

            sane = (
                max_clients is not None and 1 <= max_clients <= 64
                and interval is not None and 0.0 < interval < 0.05
                and current_time is not None and 0 < current_time < 100000
            )
            print(f"  -> 数值{'合理（版本基本匹配）' if sane else '不合理（GlobalVars 布局不匹配）'}")
            if sane and (current_time or 0) <= 0.0:
                print("  -> 还没进地图（curtime = 0）")

        # ---------------------------------------------------------------- 5
        section("5. 实体列表粗测")
        from cs2py.game import gGame

        if not gGame.init_address():
            print("  [ERROR] InitAddress 失败")
            return 4
        print(f"  client.dll + dwEntityList = 0x{gGame.entity_list:X}")
        entity_list_pointer = ProcessMgr.read_u64(gGame.entity_list)
        print(f"  *dwEntityList             = 0x{(entity_list_pointer or 0):X}"
              f"  {'(像指针)' if off.plausible_pointer(entity_list_pointer) else '(不可用)'}")

        if not gGame.update_entity_list_entry():
            print("  [ERROR] 实体列表链读取失败（*dwEntityList -> +0x10）")
            print("  -> 多半是还没进地图，或 dwEntityList 偏移已过期")
            return 5
        entity_list_entry = gGame.entity_list_entry
        print(f"  entityListEntry           = 0x{entity_list_entry:X}")

        local_controller = ProcessMgr.read_u64(gGame.local_controller) or 0
        local_pawn = ProcessMgr.read_u64(gGame.local_pawn) or 0
        print(f"  本机 controller           = 0x{local_controller:X}"
              f"  {'(像指针)' if off.plausible_pointer(local_controller) else '(不可用)'}")
        print(f"  本机 pawn                 = 0x{local_pawn:X}"
              f"  {'(像指针)' if off.plausible_pointer(local_pawn) else '(不可用)'}")

        if off.plausible_pointer(local_pawn):
            pos = ProcessMgr.read_vec3(local_pawn + off.Pawn.POS)
            hp = ProcessMgr.read_i32(local_pawn + off.Pawn.CURRENT_HEALTH)
            team = ProcessMgr.read_i32(local_pawn + off.Pawn.I_TEAM_NUM)
            print(f"  本机 pawn 坐标            = {pos}")
            print(f"  本机 pawn 血量/阵营       = {fmt(hp)} / {fmt(team)}")
            if pos is not None:
                from cs2py.math3d import Vec3

                valid = Vec3(*pos).is_valid()
                print(f"  -> 坐标{'看起来正常' if valid else '明显异常（Pawn 偏移可能不匹配）'}")

        slots = []
        for index in range(1, 65):
            controller = ProcessMgr.read_u64(gGame.entity_list_entry + index * 0x78)
            if controller:
                slots.append((index, controller))
        print(f"  64 个槽位里非空: {len(slots)} 个")

        ok_entities = 0
        for index, controller in slots[: args.limit]:
            handle = ProcessMgr.read_u32(controller + off.Entity.PLAYER_PAWN)
            name = ProcessMgr.read_string(controller + off.Entity.ISZ_PLAYER_NAME, 64)
            hp = ProcessMgr.read_i32(controller + off.Entity.HEALTH)
            team = ProcessMgr.read_i32(controller + off.Entity.TEAM_ID)
            alive = ProcessMgr.read_i32(controller + off.Entity.IS_ALIVE)
            print(f"  #{index:<3} controller=0x{controller:X}")
            print(f"        name={name!r:<22} hp={fmt(hp):<5} team={fmt(team):<4} "
                  f"alive={fmt(alive):<3} pawnHandle=0x{(handle or 0):X}")

            if not handle:
                continue
            chunk = ProcessMgr.read_u64(entity_list_pointer + 0x10 + 8 * ((handle & 0x7FFF) >> 9))
            if not chunk:
                print(f"        -> chunk 读取失败")
                continue
            pawn = ProcessMgr.read_u64(chunk + 0x78 * (handle & 0x1FF))
            if not pawn:
                print(f"        -> pawn 读取失败 (chunk=0x{chunk:X})")
                continue
            pos = ProcessMgr.read_vec3(pawn + off.Pawn.POS)
            php = ProcessMgr.read_i32(pawn + off.Pawn.CURRENT_HEALTH)
            print(f"        pawn=0x{pawn:X} pos={pos} hp={fmt(php)}")
            ok_entities += 1

        for index, controller in slots[args.limit:]:
            handle = ProcessMgr.read_u32(controller + off.Entity.PLAYER_PAWN)
            if handle:
                chunk = ProcessMgr.read_u64(entity_list_pointer + 0x10 + 8 * ((handle & 0x7FFF) >> 9))
                pawn = chunk and ProcessMgr.read_u64(chunk + 0x78 * (handle & 0x1FF))
                if pawn:
                    ok_entities += 1

        print(f"  -> 能解析到 pawn 的实体: {ok_entities} / {len(slots)}")

        # ---------------------------------------------------------------- 6
        section("6. 结构体探针：用\"本机 controller\"反推实体列表结构")
        if not off.plausible_pointer(local_controller):
            print("  本机 controller 指针不可用，跳过探针")
            return 0

        # 6.1 先验证 Entity 偏移在已知的 controller 上是否成立
        print("  6.1 本机 controller 上的 Entity 偏移检查：")
        name = ProcessMgr.read_string(local_controller + off.Entity.ISZ_PLAYER_NAME, 64)
        hp = ProcessMgr.read_i32(local_controller + off.Entity.PAWN_HEALTH)
        team = ProcessMgr.read_i32(local_controller + off.Entity.TEAM_ID)
        alive = ProcessMgr.read_i32(local_controller + off.Entity.IS_ALIVE)
        handle = ProcessMgr.read_u32(local_controller + off.Entity.PLAYER_PAWN)
        print(f"        m_iszPlayerName(0x{off.Entity.ISZ_PLAYER_NAME:X}) = {name!r}")
        print(f"        m_iPawnHealth (0x{off.Entity.PAWN_HEALTH:X}) = {fmt(hp)}"
              f"   (m_iHealth 0x{off.Entity.HEALTH:X} = "
              f"{fmt(ProcessMgr.read_i32(local_controller + off.Entity.HEALTH))})")
        print(f"        m_iTeamNum    (0x{off.Entity.TEAM_ID:X}) = {fmt(team)}")
        print(f"        m_bPawnIsAlive(0x{off.Entity.IS_ALIVE:X}) = {fmt(alive)}")
        print(f"        m_hPlayerPawn (0x{off.Entity.PLAYER_PAWN:X}) = 0x{(handle or 0):X}")

        entity_offsets_ok = (
            hp is not None and 0 <= hp <= 200
            and team in (2, 3)
            and handle is not None and 0 < handle < 0x10000
        )
        print(f"        -> Entity 偏移{'看起来是对的' if entity_offsets_ok else '也不对（先修这个）'}")

        # 6.2 用 handle 走当前公式，和 dwLocalPlayerPawn 的权威值对比
        if handle:
            chunk_guess = ProcessMgr.read_u64(
                entity_list_pointer + 0x10 + 8 * ((handle & 0x7FFF) >> 9)
            )
            pawn_guess = 0
            if chunk_guess:
                pawn_guess = ProcessMgr.read_u64(chunk_guess + 0x78 * (handle & 0x1FF)) or 0
            print(f"\n  6.2 handle 解析测试：handle=0x{handle:X}")
            print(f"        当前公式算出 pawn = 0x{pawn_guess:X}")
            print(f"        dwLocalPlayerPawn 权威值 = 0x{local_pawn:X}")
            print(f"        -> {'一致' if pawn_guess == local_pawn else '不一致（chunk/stride 公式变了）'}")

        # 6.3 自动探针：候选基址 × 候选步长，打分
        stride_candidates = (0x78, 0x70, 0x80, 0x60, 0x68, 0x88, 0x50)
        candidates: list[tuple[str, int]] = []
        seen_bases: set[int] = set()

        def add_candidate(desc: str, value) -> None:
            if not off.plausible_pointer(value) or value in seen_bases:
                return
            seen_bases.add(value)
            candidates.append((desc, value))

        add_candidate("entityListEntry", entity_list_entry)
        add_candidate("*dwEntityList (system)", entity_list_pointer)
        add_candidate("**dwEntityList", ProcessMgr.read_u64(entity_list_pointer))
        for delta in range(0, 0x120, 8):
            add_candidate(f"*(system+0x{delta:X})", ProcessMgr.read_u64(entity_list_pointer + delta))
        for delta in range(0, 0x100, 8):
            add_candidate(f"*(entityListEntry+0x{delta:X})",
                          ProcessMgr.read_u64(entity_list_entry + delta))

        def printable_name(value: int) -> bool:
            data = ProcessMgr.read_bytes(value + off.Entity.ISZ_PLAYER_NAME, 32)
            if not data:
                return False
            text = data.split(b"\x00", 1)[0]
            if len(text) < 2:
                return False
            good = sum(1 for byte in text if 0x20 <= byte < 0x7F or byte >= 0x80)
            return good >= max(2, int(len(text) * 0.8))

        def score_candidate(base: int, stride: int, count: int = 24):
            total = 0
            hits = []
            for index in range(0, count + 1):
                pointer = ProcessMgr.read_u64(base + stride * index)
                if not off.plausible_pointer(pointer):
                    continue
                score = 0
                if pointer == local_controller:
                    score += 10
                hp_value = ProcessMgr.read_i32(pointer + off.Entity.PAWN_HEALTH)
                if hp_value is None or not (0 <= hp_value <= 200):
                    hp_value = ProcessMgr.read_i32(pointer + off.Entity.HEALTH)
                if hp_value is not None and 0 <= hp_value <= 200:
                    score += 2
                team_value = ProcessMgr.read_i32(pointer + off.Entity.TEAM_ID)
                if team_value in (2, 3):
                    score += 2
                handle_value = ProcessMgr.read_u32(pointer + off.Entity.PLAYER_PAWN)
                if handle_value is not None and (handle_value & 0x7FFF) not in (0, 0x7FFF):
                    score += 1
                if printable_name(pointer):
                    score += 1
                if score >= 4:
                    total += score
                    hits.append((index, pointer, hp_value, team_value, handle_value, score))
            return total, hits

        print(f"\n  6.3 自动探针（{len(candidates)} 个候选基址 × {len(stride_candidates)} 种步长）...")
        scored = []
        for desc, base_value in candidates:
            for stride in stride_candidates:
                total, hits = score_candidate(base_value, stride)
                if total > 0:
                    scored.append((total, desc, base_value, stride, hits))
        scored.sort(key=lambda item: item[0], reverse=True)

        if not scored:
            print("        没有任何候选成立：实体列表容器很可能不再是\"指针数组 + 0x78 步长\"")
        else:
            for total, desc, base_value, stride, hits in scored[:5]:
                print(f"        score={total:<3} base=0x{base_value:X} [{desc}]  stride=0x{stride:X}  "
                      f"命中 {len(hits)} 个槽位")
                for index, pointer, hp_value, team_value, handle_value, item_score in hits[:4]:
                    mark = " <== 本机" if pointer == local_controller else ""
                    print(f"            i={index:<3} 0x{pointer:X}  hp={fmt(hp_value):<5} "
                          f"team={fmt(team_value):<4} handle=0x{(handle_value or 0):X} "
                          f"score={item_score}{mark}")

            best_total, best_desc, best_base, best_stride, best_hits = scored[0]
            local_index = next((h[0] for h in best_hits if h[1] == local_controller), None)
            print(f"\n  最佳: base = {best_desc} (0x{best_base:X}), stride = 0x{best_stride:X}"
                  f"{', 本机在 i=' + str(local_index) if local_index is not None else ''}")
            if local_index is not None:
                print(f"  -> 这把{{base + 0x{best_stride:X} * i}}就能拿到 controller，i 从 0 到 24")

        # 6.4 / 6.5：用最佳 layout 反推 pawn 链路 + 直接试读玩家
        probe_local_index = None
        probe_base_desc = ""
        probe_stride = 0
        probe_printed = 0
        probe_pawn_formula = None
        if scored:
            _total, _desc, probe_base, probe_stride, probe_hits = scored[0]
            local_index = next((h[0] for h in probe_hits if h[1] == local_controller), None)
            probe_local_index = local_index
            probe_base_desc = _desc
            if local_index is None:
                print("\n  本机 controller 不在命中集里，跳过 6.4/6.5")
            elif handle:
                chunk_index = (handle & 0x7FFF) >> 9
                sub_index = handle & 0x1FF
                print(f"\n  6.4 pawn 解析探针：handle=0x{handle:X} -> chunk={chunk_index}, sub={sub_index}")
                found_pawn_formula = None
                for base_desc, base_value in (
                    ("system", entity_list_pointer),
                    ("entityListEntry", entity_list_entry),
                    ("probe_base", probe_base),
                ):
                    for delta in range(0, 0x60, 8):
                        chunk_value = ProcessMgr.read_u64(base_value + delta + 8 * chunk_index)
                        if not off.plausible_pointer(chunk_value):
                            continue
                        for stride in stride_candidates:
                            pawn_value = ProcessMgr.read_u64(chunk_value + stride * sub_index)
                            if pawn_value == local_pawn:
                                print(f"        命中！pawn = *( *({base_desc}+0x{delta:X}+8*{chunk_index}) "
                                      f"+ 0x{stride:X}*{sub_index} ) = 0x{pawn_value:X}")
                                found_pawn_formula = (base_desc, delta, stride)
                                probe_pawn_formula = found_pawn_formula
                                break
                        if found_pawn_formula:
                            break
                    if found_pawn_formula:
                        break
                if not found_pawn_formula:
                    print("        没找到能解析出本机 pawn 的公式（handle 分块方式也变了）")

                print("\n  6.5 用探到的 controller layout 试读玩家（前 20 个）：")
                printed = 0
                for index in range(0, 1024):
                    controller_value = ProcessMgr.read_u64(probe_base + probe_stride * index)
                    if not off.plausible_pointer(controller_value):
                        continue
                    hp_value = ProcessMgr.read_i32(controller_value + off.Entity.PAWN_HEALTH)
                    if hp_value is None or not (0 <= hp_value <= 200):
                        hp_value = ProcessMgr.read_i32(controller_value + off.Entity.HEALTH)
                    team_value = ProcessMgr.read_i32(controller_value + off.Entity.TEAM_ID)
                    handle_value = ProcessMgr.read_u32(controller_value + off.Entity.PLAYER_PAWN)
                    if hp_value is None or not (0 <= hp_value <= 200):
                        continue
                    if team_value not in (2, 3):
                        continue
                    if handle_value is None or (handle_value & 0x7FFF) in (0, 0x7FFF):
                        continue
                    name_value = ProcessMgr.read_string(
                        controller_value + off.Entity.ISZ_PLAYER_NAME, 64
                    )
                    pos_text = ""
                    if found_pawn_formula:
                        base_desc, delta, stride = found_pawn_formula
                        base_value = {
                            "system": entity_list_pointer,
                            "entityListEntry": entity_list_entry,
                            "probe_base": probe_base,
                        }[base_desc]
                        chunk_value = ProcessMgr.read_u64(
                            base_value + delta
                            + 8 * ((handle_value & off.EntityList.HANDLE_MASK)
                                   >> off.EntityList.HANDLE_CHUNK_SHIFT)
                        )
                        if off.plausible_pointer(chunk_value):
                            pawn_value = ProcessMgr.read_u64(
                                chunk_value + stride
                                * (handle_value & off.EntityList.HANDLE_INDEX_MASK)
                            )
                            if off.plausible_pointer(pawn_value):
                                pos_text = f" pos={ProcessMgr.read_vec3(pawn_value + off.Pawn.POS)}"
                    print(f"        i={index:<4} controller=0x{controller_value:X} name={name_value!r:<20} "
                          f"hp={hp_value:<4} team={team_value}{pos_text}")
                    printed += 1
                    if printed >= 20:
                        break
                probe_printed = printed
                print(f"        -> 总共打印 {printed} 个候选玩家")

        # ---------------------------------------------------------------- 结论
        section("结论")
        if mode == "scan":
            print("  特征码扫描全部成功 -> `python run.py` 即可")
        else:
            print("  特征码已过期，静态偏移可用 -> `python run.py --offsets static`")
        if probe_local_index is not None:
            print("  旧链条（*dwEntityList -> +0x10 -> +0x78*i）不通，但探针找到了能用的取法：")
            print(f"      controller = *( {probe_base_desc} + 0x{probe_stride:X} * i )   i 从 0 开始扫")
            if probe_pawn_formula:
                base_desc, delta, stride = probe_pawn_formula
                print(f"      pawn       = *( *( {base_desc}+0x{delta:X}+8*((h&0x7FFF)>>9) ) "
                      f"+ 0x{stride:X}*(h&0x1FF) )")
            print(f"  探针直接读到了 {probe_printed} 个玩家（见 6.5），把这段输出发我，我照着改 entity.py。")
        elif not slots:
            print("  实体列表是空的，且探针也没找到本机 controller：")
            print("  确认游戏已经【进入地图】（不是主菜单/演示回放），并检查第 6.1 块 Entity 偏移是否成立。")
        elif ok_entities == 0:
            print("  实体列表有内容，但去 pawn 的链路失败 -> Entity/Pawn 偏移与当前版本不匹配。")
        else:
            print(f"  位置读取链路可用（{ok_entities} 个实体），如果表格仍是空的，是过滤条件过滤掉了。")
        return 0
    finally:
        ProcessMgr.detach()


if __name__ == "__main__":
    sys.exit(main())
