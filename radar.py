#!/usr/bin/env python3
"""雷达窗口（tkinter，标准库）—— 把所有玩家的位置画成 2D 俯视图。

用法（管理员终端、游戏进图后）：

    python radar.py                      # 默认：跟着本机朝向旋转，范围 3000 单位(≈57m)
    python radar.py --no-rotate          # 北朝上（固定坐标系）
    python radar.py --team-only          # 只显示敌人
    python radar.py --range 5000 --hz 30
    python radar.py --topmost            # 窗口置顶（游戏用无边框窗口化时能看见）

窗口内快捷键：
    Esc   退出
    R     切换"跟随朝向 / 北朝上"
    T     切换"只看敌人"
    +/-   缩放（鼠标滚轮也行）
    L     切换名字/距离标签
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import tkinter as tk  # noqa: E402

from cs2py import offsets as off  # noqa: E402
from cs2py.math3d import Vec2, Vec3  # noqa: E402
from cs2py.radar import (  # noqa: E402
    UNIT_TO_METER,
    RadarConfig,
    facing_angle_screen,
    fov_cone,
    relative_components,
    world_to_radar,
)

# ---------------------------------------------------------------- 外观
BG = "#0b0f14"
GRID = "#182028"
RING = "#243040"
CROSS = "#2f3d4d"
CONE = "#142a1e"
TEXT = "#c9d1d9"
DIM = "#7d8b99"
LOCAL = "#7cfc00"
TEAM_COLOR = {2: "#e8a33d", 3: "#4b9fe8"}  # 2=T(橙) 3=CT(蓝)
DEAD = "#3f4a56"
TEAM_NAME = {0: "无", 1: "观战", 2: "T", 3: "CT"}

DOT_R = 5


class RadarApp:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.config = RadarConfig(
            radius_px=args.size / 2 - 18,
            range_units=args.range,
            rotate=not args.no_rotate,
            fov=90.0,
        )
        self.show_labels = True
        self.last_state = None
        self.fps = 0.0
        self._frames = 0
        self._fps_t0 = time.perf_counter()
        self.player_count = 0
        self.message = "初始化中 ..."

        self.root = tk.Tk()
        self.root.title("CS2 雷达 · cs2py")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        if args.topmost:
            self.root.wm_attributes("-topmost", True)

        self.size = args.size
        self.canvas = tk.Canvas(
            self.root, width=self.size, height=self.size + 34,
            bg=BG, highlightthickness=0,
        )
        self.canvas.pack()

        self.root.bind("<Escape>", lambda _event: self.root.destroy())
        self.root.bind("<KeyPress-r>", lambda _event: self._toggle_rotate())
        self.root.bind("<KeyPress-t>", lambda _event: self._toggle_team())
        self.root.bind("<KeyPress-l>", lambda _event: self._toggle_labels())
        self.root.bind("<KeyPress-plus>", lambda _event: self._zoom(0.8))
        self.root.bind("<KeyPress-equal>", lambda _event: self._zoom(0.8))
        self.root.bind("<KeyPress-minus>", lambda _event: self._zoom(1.25))
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.root.bind("<Escape>", lambda _event: self.root.destroy())

        from cs2py.game import gGame
        from cs2py.process import ProcessMgr

        status = ProcessMgr.attach(args.process)
        if status != 0:
            self.message = f"附加 {args.process} 失败 (StatusCode={int(status)})"
            self._draw_empty()
            self.root.after(1200, self.root.destroy)
            return

        self.gGame = gGame
        if not self._resolve_offsets():
            self.message = "偏移不可用，请先跑 python tools/diag.py"
            self._draw_empty()
            self.root.after(1500, self.root.destroy)
            return

        if not gGame.init_address():
            self.message = "InitAddress 失败（找不到 client.dll）"
            self._draw_empty()
            self.root.after(1500, self.root.destroy)
            return

        self.message = ""
        self.tick()

    # ------------------------------------------------------------ 偏移

    def _resolve_offsets(self) -> bool:
        from cs2py.process import ProcessMgr

        if self.args.offsets == "auto" and off.update_offsets(ProcessMgr):
            self.mode = "特征码扫描"
            return True
        off.apply_static_offsets()
        if off.static_offsets_usable(ProcessMgr):
            self.mode = "dump 静态偏移"
            return True
        self.mode = "无"
        return False

    # ------------------------------------------------------------ 读数据

    def _read_state(self):
        from cs2py.entity import iter_entities, read_local_player

        local = read_local_player()
        players = []
        for index, entity in iter_entities(max_players=self.args.limit, profile="radar"):
            players.append((index, entity))
        return local, players

    # ------------------------------------------------------------ 循环

    def tick(self) -> None:
        try:
            local, players = self._read_state()
            self.last_state = (local, players)
            self.player_count = len(players)
            self._render(local, players)
        except Exception as exc:  # noqa: BLE001
            self.message = f"读取异常: {exc}"
            self._render(None, [])

        self._frames += 1
        now = time.perf_counter()
        if now - self._fps_t0 >= 0.5:
            self.fps = self._frames / (now - self._fps_t0)
            self._frames = 0
            self._fps_t0 = now

        self.root.after(max(8, int(1000 / self.args.hz)), self.tick)

    # ------------------------------------------------------------ 交互

    def _toggle_rotate(self) -> None:
        self.config.rotate = not self.config.rotate

    def _toggle_team(self) -> None:
        self.args.team_only = not self.args.team_only

    def _toggle_labels(self) -> None:
        self.show_labels = not self.show_labels

    def _zoom(self, factor: float) -> None:
        self.config.range_units = max(400.0, min(20000.0, self.config.range_units * factor))

    def _on_wheel(self, event) -> None:
        self._zoom(0.85 if event.delta > 0 else 1.18)

    # ------------------------------------------------------------ 绘制

    def _draw_empty(self) -> None:
        self.canvas.delete("all")
        self.canvas.create_text(
            self.size / 2, self.size / 2, text=self.message,
            fill="#ff6b6b", font=("Consolas", 11), width=self.size - 40, justify="center",
        )

    def _render(self, local, players) -> None:
        canvas = self.canvas
        canvas.delete("all")
        center = Vec2(self.size / 2, self.size / 2)
        radius = self.config.radius_px

        # 视锥
        cone = fov_cone(
            local.pawn.pos if local else Vec3(), 0.0 if self.config.rotate else self._local_yaw(local),
            self.config, center,
        )
        canvas.create_polygon(
            [coord for point in cone for coord in (point.x, point.y)],
            fill=CONE, outline="",
        )

        # 范围圈 + 网格
        for factor in (1.0, 2 / 3, 1 / 3):
            r = radius * factor
            canvas.create_oval(center.x - r, center.y - r, center.x + r, center.y + r,
                               outline=RING)
        canvas.create_line(center.x - radius, center.y, center.x + radius, center.y, fill=GRID)
        canvas.create_line(center.x, center.y - radius, center.x, center.y + radius, fill=GRID)
        for degrees in (45, 135, 225, 315):
            rad = math.radians(degrees)
            canvas.create_line(
                center.x - math.sin(rad) * radius, center.y + math.cos(rad) * radius,
                center.x + math.sin(rad) * radius, center.y - math.cos(rad) * radius,
                fill=GRID, dash=(1, 6),
            )

        # 距离标注
        if self.config.range_units > 0:
            meters = self.config.range_units * UNIT_TO_METER
            canvas.create_text(center.x + radius * 0.72, center.y - 8,
                               text=f"{meters:.0f}m", fill=DIM, font=("Consolas", 8))
            canvas.create_text(center.x + radius * 0.38, center.y - 8,
                               text=f"{meters / 3:.0f}m", fill=DIM, font=("Consolas", 8))

        # 固定坐标系时标出北
        if not self.config.rotate:
            canvas.create_text(center.x, center.y - radius - 12, text="N", fill=DIM,
                               font=("Consolas", 10, "bold"))

        if local is None:
            canvas.create_text(center.x, center.y + radius + 8,
                               text="未找到本机玩家（在菜单/观战/已死亡？）",
                               fill="#ffb86b", font=("Consolas", 10))
        else:
            local_yaw = self._local_yaw(local)
            self._draw_local(center, local, local_yaw)
            self._draw_players(center, local, local_yaw, players)

        self._draw_hud()

    @staticmethod
    def _local_yaw(local) -> float:
        return local.pawn.eye_angles.y if local else 0.0

    def _draw_local(self, center: Vec2, local, local_yaw: float) -> None:
        canvas = self.canvas
        canvas.create_oval(center.x - DOT_R, center.y - DOT_R, center.x + DOT_R, center.y + DOT_R,
                           outline="#000", fill=LOCAL)
        # 本机朝向：旋转模式下永远朝上，否则按实际 yaw 画
        angle = 0.0 if self.config.rotate else local_yaw
        rad = math.radians(angle)
        canvas.create_line(
            center.x, center.y - 2,
            center.x + math.sin(rad) * 22, center.y - math.cos(rad) * 22,
            fill=LOCAL, width=2,
        )

    def _draw_players(self, center: Vec2, local, local_yaw: float, players) -> None:
        canvas = self.canvas
        radius = self.config.radius_px
        local_team = local.controller.team_id if local else 0

        for index, entity in players:
            if self.args.team_only and local_team and entity.controller.team_id == local_team:
                continue
            if entity.pawn.address == local.pawn.address:
                continue

            point = world_to_radar(local.pawn.pos, local_yaw, entity.pawn.pos, self.config, center)
            _, _, distance_units = relative_components(local.pawn.pos, local_yaw, entity.pawn.pos)
            if math.hypot(point.x - center.x, point.y - center.y) > radius:
                continue  # 超出雷达范围

            alive = entity.pawn.health > 0
            color = TEAM_COLOR.get(entity.controller.team_id, "#9aa4b2") if alive else DEAD
            if entity.controller.team_id == local_team and local_team:
                color = "#8fbf6f" if alive else DEAD  # 队友用淡绿区分

            # 点
            if alive:
                canvas.create_oval(point.x - DOT_R, point.y - DOT_R, point.x + DOT_R, point.y + DOT_R,
                                   outline="#000", fill=color)
            else:
                canvas.create_oval(point.x - DOT_R, point.y - DOT_R, point.x + DOT_R, point.y + DOT_R,
                                   outline=color, fill="", dash=(2, 2))

            # 朝向小箭头
            facing = facing_angle_screen(local_yaw, entity.pawn.eye_angles.y, self.config.rotate)
            rad = math.radians(facing)
            canvas.create_line(
                point.x, point.y,
                point.x + math.sin(rad) * 12, point.y - math.cos(rad) * 12,
                fill=color, width=1,
            )

            # 血量条
            if alive:
                ratio = max(0.0, min(1.0, entity.pawn.health / 100.0))
                bar_w = 18.0
                y = point.y + DOT_R + 3
                canvas.create_rectangle(point.x - bar_w / 2, y, point.x + bar_w / 2, y + 2,
                                        outline="", fill="#2b3440")
                canvas.create_rectangle(point.x - bar_w / 2, y,
                                        point.x - bar_w / 2 + bar_w * ratio, y + 2,
                                        outline="", fill="#5ad45a" if ratio > 0.35 else "#e05252")

            if self.show_labels:
                name = entity.controller.player_name or f"#{index}"
                canvas.create_text(point.x, point.y - DOT_R - 8, text=name[:14],
                                   fill=TEXT, font=("Consolas", 8), anchor="s")
                canvas.create_text(point.x, point.y + DOT_R + 16,
                                   text=f"{distance_units * UNIT_TO_METER:.1f}m",
                                   fill=DIM, font=("Consolas", 8), anchor="n")

    def _draw_hud(self) -> None:
        canvas = self.canvas
        y = self.size + 6
        mode = "跟随朝向" if self.config.rotate else "北朝上"
        canvas.create_line(0, y - 4, self.size, y - 4, fill=RING)
        canvas.create_text(8, y + 8, anchor="w",
                           text=f"{self.player_count} 人  |  {mode}  |  范围 "
                                f"{self.config.range_units * UNIT_TO_METER:.0f}m  |  "
                                f"{self.fps:.0f} fps  |  {self.mode}",
                           fill=DIM, font=("Consolas", 8))
        canvas.create_text(self.size - 8, y + 8, anchor="e",
                           text="Esc 退出  R 旋转  T 敌人  +/- 缩放  L 标签",
                           fill=DIM, font=("Consolas", 8))
        if self.message:
            canvas.create_text(self.size / 2, y + 8, text=self.message,
                               fill="#ffb86b", font=("Consolas", 8))

    def run(self) -> None:
        self.root.mainloop()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="CS2 雷达（tkinter）")
    parser.add_argument("--process", default="cs2.exe")
    parser.add_argument("--range", type=float, default=3000.0, help="雷达覆盖半径（CS 单位，约 0.019m/单位）")
    parser.add_argument("--hz", type=float, default=30.0, help="刷新频率")
    parser.add_argument("--size", type=int, default=560, help="窗口边长")
    parser.add_argument("--limit", type=int, default=128, help="最多遍历多少个实体槽位")
    parser.add_argument("--team-only", action="store_true", help="只显示敌人")
    parser.add_argument("--no-rotate", action="store_true", help="北朝上（不跟随本机朝向）")
    parser.add_argument("--topmost", action="store_true", help="窗口置顶")
    parser.add_argument("--offsets", choices=("auto", "static"), default="auto",
                        help="auto=先扫特征码再兜底静态(默认) / static=直接用 dump 静态偏移（启动更快）")
    args = parser.parse_args(argv)

    if os.name != "nt":
        print("雷达只能在 Windows 上运行（需要读取 cs2.exe 内存）。")
        return 1

    RadarApp(args).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
