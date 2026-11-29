#!/usr/bin/env python3
"""入口（对应 C++ 工程的 main.cpp）。

当前阶段只做一件事：附加 cs2.exe -> 准备偏移 -> 遍历实体列表 -> 打印每个人物的位置信息。

用法（必须在 Windows 上、以管理员身份运行）：
    python run.py                       # 抓一次快照（默认 --offsets auto）
    python run.py --watch 1.0           # 每秒刷新
    python run.py --json                # 输出 JSON
    python run.py --offsets static      # 跳过特征码扫描，直接用 dump 的静态 RVA
    python run.py --demo                # 不需要游戏，用假数据演示输出格式
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field

# Windows 控制台默认是 cp936，这里切成 UTF-8，避免中文输出乱码
if os.name == "nt":
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
    except Exception:
        pass
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


TEAM_NAMES = {0: "无", 1: "观战", 2: "T", 3: "CT"}


@dataclass
class PlayerRow:
    index: int
    name: str = ""
    team: int = 0
    health: int = 0
    max_health: int = 0
    alive: bool = False
    pos: tuple[float, float, float] = (0.0, 0.0, 0.0)
    camera: tuple[float, float, float] = (0.0, 0.0, 0.0)
    distance: float = 0.0
    scene_node: int = 0
    controller: int = 0
    pawn: int = 0
    is_local: bool = False
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "index": self.index,
            "name": self.name,
            "team": TEAM_NAMES.get(self.team, str(self.team)),
            "team_id": self.team,
            "health": self.health,
            "max_health": self.max_health,
            "alive": self.alive,
            "pos": {"x": round(self.pos[0], 2), "y": round(self.pos[1], 2), "z": round(self.pos[2], 2)},
            "camera": {"x": round(self.camera[0], 2), "y": round(self.camera[1], 2), "z": round(self.camera[2], 2)},
            "distance_to_local": round(self.distance, 1),
            "scene_node": hex(self.scene_node),
            "controller": hex(self.controller),
            "pawn": hex(self.pawn),
            "is_local": self.is_local,
        }


# --------------------------------------------------------------------------- 输出


def format_table(rows: list[PlayerRow]) -> str:
    header = (
        f"{'idx':>3}  {'name':<20} {'team':<4} {'hp':>4} {'alive':<5} "
        f"{'pos (x, y, z)':<30} {'dist':>7}  {'pawn':<14}"
    )
    lines = [header, "-" * len(header)]
    for row in rows:
        name = row.name if len(row.name) <= 20 else row.name[:19] + "…"
        team = TEAM_NAMES.get(row.team, str(row.team))
        pos = f"{row.pos[0]:8.1f},{row.pos[1]:8.1f},{row.pos[2]:7.1f}"
        mark = "*" if row.is_local else " "
        lines.append(
            f"{row.index:>3}{mark} {name:<20} {team:<4} {row.health:>4} "
            f"{'yes' if row.alive else 'no':<5} {pos:<30} {row.distance:>7.1f}  "
            f"0x{row.pawn:X}"
        )
    lines.append("-" * len(header))
    lines.append(f"共 {len(rows)} 个实体（* = 本机玩家）")
    return "\n".join(lines)


def print_header(pid: int, client_dll: int, offsets: dict[str, int],
                 process_name: str = "cs2.exe", mode: str = "scan") -> None:
    label = {"scan": "特征码扫描", "static": "dump 静态偏移(兜底)"}.get(mode, mode)
    print(f"[+] 已附加 {process_name}  pid={pid}  client.dll=0x{client_dll:X}  偏移来源: {label}")
    for key, value in offsets.items():
        if value:
            print(f"    --{key:<22} 0x{value:X}")


def _report_attach_failure(process_name: str, status, manager) -> None:
    reasons = {
        1: f"找不到进程 {process_name}（游戏没开？）",
        2: f"OpenProcess 失败 (GetLastError={manager.last_error}) —— 请用管理员身份运行",
        3: "枚举模块失败（进程已退出或权限不足）",
    }
    print(f"[ERROR] 附加 {process_name} 失败：{reasons.get(int(status), status)}", file=sys.stderr)


# --------------------------------------------------------------------------- 偏移解析


def resolve_offsets(mode: str) -> str | None:
    """准备 Offset.*：返回实际使用的模式（"scan" / "static"），都失败返回 None。"""
    from cs2py import offsets as off
    from cs2py.process import ProcessMgr

    failed: list[str] = []

    if mode in ("auto", "scan"):
        print("[*] 特征码扫描中（范围 = client.dll 整个模块）...")

        def report(name: str, _hit: int, address: int, _rva: int) -> None:
            if not address:
                failed.append(name)

        started = time.perf_counter()
        ok = off.update_offsets(ProcessMgr, report=report)
        elapsed = time.perf_counter() - started
        if ok:
            print(f"[+] 特征码扫描成功，用时 {elapsed:.2f}s")
            return "scan"
        print(f"[!] 特征码扫描失败，用时 {elapsed:.2f}s；未命中: {', '.join(failed) or '未知'}")

    if mode in ("auto", "static"):
        print("[*] 尝试 dump 内置的静态偏移（build 14201）...")
        off.apply_static_offsets()
        checks = off.check_static_offsets(ProcessMgr)
        for name in ("EntityList", "LocalPlayerController", "LocalPlayerPawn", "GlobalVars"):
            value, ok = checks[name]
            flag = "OK" if ok else "无效"
            print(f"    client.dll+0x{off.STATIC_OFFSETS[name]:X} -> 0x{value:X}  [{flag}]")
        if off.static_offsets_usable(ProcessMgr):
            print("[+] 静态偏移可用，已改用它")
            return "static"
        print("[!] 静态偏移同样无效：你的客户端版本和 dump(build 14201) 不一致")

    return None


# --------------------------------------------------------------------------- 抓取


def collect_rows(max_players: int = 64) -> list[PlayerRow]:
    from cs2py.entity import iter_entities, read_local_player

    rows: list[PlayerRow] = []

    local = read_local_player()
    local_pos = None
    if local is not None and local.pawn.address and local.pawn.pos.is_valid():
        local_pos = local.pawn.pos
    local_controller = local.controller.address if local else 0

    for index, entity in iter_entities(max_players=max_players):
        pawn = entity.pawn
        distance = pawn.pos.distance_to(local_pos) if local_pos is not None else 0.0
        rows.append(
            PlayerRow(
                index=index,
                name=entity.controller.player_name,
                team=pawn.team_id or entity.controller.team_id,
                health=pawn.health,
                max_health=pawn.max_health,
                alive=entity.is_alive(),
                pos=(pawn.pos.x, pawn.pos.y, pawn.pos.z),
                camera=(pawn.camera_pos.x, pawn.camera_pos.y, pawn.camera_pos.z),
                distance=distance,
                scene_node=pawn.game_scene_node,
                controller=entity.controller.address,
                pawn=pawn.address,
                is_local=(entity.controller.address == local_controller),
            )
        )
    return rows


def demo_rows() -> list[PlayerRow]:
    """假数据，用于在没有 cs2.exe 的机器上检查输出格式。"""
    return [
        PlayerRow(1, "LocalPlayer", 3, 100, 100, True, (1234.5, -890.2, 128.0), (1234.5, -890.2, 192.0),
                  0.0, 0x7FF6_1111_2222, 0x7FF6_AAAA_0001, 0x7FF6_BBBB_0001, True),
        PlayerRow(2, "Bot_Alpha", 2, 87, 100, True, (-450.0, 1620.0, -96.0), (-450.0, 1620.0, -32.0),
                  2143.6, 0x7FF6_1111_3333, 0x7FF6_AAAA_0BC1, 0x7FF6_BBBB_0BC1, False),
        PlayerRow(3, "Bot_Bravo", 2, 0, 100, False, (60.0, 60.0, 64.0), (60.0, 60.0, 128.0),
                  1832.9, 0x7FF6_1111_4443, 0x7FF6_AAAA_1781, 0x7FF6_BBBB_1781, False),
    ]


def snapshot(args, mode: str) -> int:
    from cs2py import offsets as off
    from cs2py.game import gGame
    from cs2py.process import ProcessMgr

    if not gGame.update_entity_list_entry():
        print("[ERROR] 读取实体列表失败（还没进地图？）", file=sys.stderr)
        return 4

    if not args.json:
        print_header(ProcessMgr.pid, gGame.client_dll, off.Offset.as_dict(), args.process, mode)

    rows = collect_rows(args.limit)
    if args.json:
        print(json.dumps([row.as_dict() for row in rows], ensure_ascii=False, indent=2))
    else:
        print()
        print(format_table(rows))
        if not rows:
            print("    实体列表里没找到人。先确认：")
            print("      1) 已经【进入地图】而不是停在主菜单/观战列表")
            print("      2) 跑 `python tools\\diag.py` 看第 4、5 块（GlobalVars 是否合理、64 个槽位非空几个）")
    return 0


# --------------------------------------------------------------------------- main


def run_once(args) -> int:
    from cs2py.game import gGame
    from cs2py.process import ProcessMgr

    status = ProcessMgr.attach(args.process)
    if status != 0:
        _report_attach_failure(args.process, status, ProcessMgr)
        return 1

    try:
        mode = resolve_offsets(args.offsets)
        if mode is None:
            print("[ERROR] 无法确定任何可用偏移。请运行诊断：", file=sys.stderr)
            print("        python tools\\diag.py", file=sys.stderr)
            return 2
        if not gGame.init_address():
            print("[ERROR] InitAddress() 失败：找不到 client.dll", file=sys.stderr)
            return 3
        return snapshot(args, mode)
    finally:
        ProcessMgr.detach()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="CS2 外部读取器（Python 版）— 阶段一：读取人物位置信息"
    )
    parser.add_argument("--process", default="cs2.exe", help="目标进程名（默认 cs2.exe）")
    parser.add_argument("--limit", type=int, default=64, help="最多遍历多少个实体（默认 64）")
    parser.add_argument("--watch", type=float, metavar="秒", help="循环刷新间隔")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    parser.add_argument(
        "--offsets",
        choices=("auto", "scan", "static"),
        default="auto",
        help="偏移来源：auto=先扫特征码再兜底静态(默认) / scan=只扫描 / static=只用 dump 静态值",
    )
    parser.add_argument("--demo", action="store_true", help="不附加进程，用假数据演示输出")
    args = parser.parse_args(argv)

    if args.demo:
        rows = demo_rows()
        print(format_table(rows) if not args.json else json.dumps([r.as_dict() for r in rows], indent=2, ensure_ascii=False))
        return 0

    if os.name != "nt":
        print("[ERROR] 只能在 Windows 上运行（WSL/Linux 无法 ReadProcessMemory）。", file=sys.stderr)
        print("        WSL 里可以先用 --demo 看输出格式。", file=sys.stderr)
        return 1

    if not args.watch:
        return run_once(args)

    # 循环刷新：只在开始附加/解析偏移一次，之后只重复读实体列表
    from cs2py.game import gGame
    from cs2py.process import ProcessMgr

    status = ProcessMgr.attach(args.process)
    if status != 0:
        _report_attach_failure(args.process, status, ProcessMgr)
        return 1
    try:
        mode = resolve_offsets(args.offsets)
        if mode is None:
            print("[ERROR] 无法确定任何可用偏移。请运行：python tools\\diag.py", file=sys.stderr)
            return 2
        if not gGame.init_address():
            print("[ERROR] InitAddress() 失败", file=sys.stderr)
            return 3
        try:
            while True:
                os.system("cls")
                if snapshot(args, mode) != 0:
                    return 4
                time.sleep(args.watch)
        except KeyboardInterrupt:
            print("\n[+] 已退出")
            return 0
    finally:
        ProcessMgr.detach()


if __name__ == "__main__":
    sys.exit(main())
