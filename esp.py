#!/usr/bin/env python3
"""ESP 覆盖层（tkinter 透明窗口）—— 把玩家方框/骨骼/血量/名字画到游戏画面上。

用法（管理员终端、游戏进图后，游戏建议用**无边框窗口化**）：

    python esp.py                     # 附加 cs2.exe，覆盖在游戏客户端区域上
    python esp.py --offsets static    # 跳过特征码扫描（启动快）
    python esp.py --demo              # 不需要游戏：用假场景演示 ESP 效果
    python esp.py --debug             # 打印窗口/句柄/异常堆栈，排查用
    python esp.py --no-bones          # 只画方框

热键（全局轮询，不需要窗口焦点）：
    F2 骨骼    F3 名字    F4 血量条    F5 只看敌人    F10 退出
"""

from __future__ import annotations

import argparse
import ctypes
import math
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import tkinter as tk  # noqa: E402

from cs2py import offsets as off  # noqa: E402
from cs2py.esp import (  # noqa: E402
    BONE,
    Rect,
    box_from_head_feet,
    box_from_world,
    demo_matrix,
    distance_text,
    health_color,
    skeleton_segments,
)
from cs2py.math3d import Vec2, Vec3  # noqa: E402
from cs2py.view import CView  # noqa: E402

# ---------------------------------------------------------------- 外观
TRANSPARENT = "#010203"  # 这个颜色会被 Windows 抠成透明
TEAM_COLOR = {2: "#e8a33d", 3: "#4b9fe8"}
TEAMMATE_COLOR = "#8fbf6f"
DEAD_COLOR = "#6b7785"
TEXT = "#e6edf3"
SHADOW = "#000000"

VK = {"F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F10": 0x79}
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def game_client_rect(title: str = "Counter-Strike 2"):
    """游戏窗口客户区在屏幕上的位置和大小。"""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    hwnd = user32.FindWindowW(None, title) or user32.FindWindowW("SDL_app", None)
    if not hwnd:
        return None
    rect = RECT()
    if not user32.GetClientRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
        return None
    origin = POINT(0, 0)
    if not user32.ClientToScreen(ctypes.c_void_p(hwnd), ctypes.byref(origin)):
        return None
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None
    return origin.x, origin.y, width, height


class EspOverlay:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.show_bones = not args.no_bones
        self.show_names = not args.no_names
        self.show_health = not args.no_health
        self.team_only = args.team_only
        self.fps = 0.0
        self._frames = 0
        self._fps_t0 = time.perf_counter()
        self._key_state: dict[str, bool] = {name: False for name in VK}
        self.player_count = 0
        self.message = ""
        self.errors = 0
        self.view = CView()
        self.demo_t0 = time.perf_counter()
        self.window_rect = None
        self.stopping = False
        self._transparent_applied = False
        self._rebuild_times: list[float] = []
        self.game = None
        self.window_size = (1280, 720)
        self.offset_mode = "-"

        self._create_window()
        if self.args.debug:
            print(f"[debug] Tk {self.root.tk.call('info', 'patchlevel')}  "
                  f"screen={self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}")

        if not args.demo:
            if not self._setup_process():
                self._fatal()
                return
            self._apply_overlay_style()

        print("[+] ESP 已启动")
        print("    热键: F2 骨骼  F3 名字  F4 血量  F5 只看敌人  F10 退出")
        if not args.demo:
            print("    如果画面上看不到框：确认游戏是【无边框窗口化】，并用 --debug 看诊断")

    # ------------------------------------------------------------ 窗口

    def _create_window(self) -> None:
        self.root = tk.Tk()
        self.root.title("cs2py ESP" + (" · DEMO" if self.args.demo else ""))
        background = "#101014" if self.args.demo else TRANSPARENT
        self.root.configure(bg=background)
        self.canvas = tk.Canvas(self.root, bg=background, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        if self.args.demo:
            self.root.geometry(f"{self.window_size[0]}x{self.window_size[1]}+120+80")
        else:
            # 先让窗口真正创建出来，再做无边框/透明，避免某些 Tk 版本在这里抖动
            self.root.geometry("320x200+0+0")
        self.root.update_idletasks()

    def _apply_overlay_style(self) -> None:
        """无边框 + 置顶 + 颜色抠图透明 + 鼠标穿透。

        注意：每次改过 geometry / overrideredirect 之后都要重新调用（Tk 可能重建 HWND，
        之前的扩展样式会丢）。
        """
        if self.args.demo:
            return
        try:
            self.root.overrideredirect(True)
            self.root.attributes("-topmost", True)
            self.root.configure(bg=TRANSPARENT)
            self.canvas.configure(bg=TRANSPARENT)
            if not self._transparent_applied:
                try:
                    self.root.attributes("-transparentcolor", TRANSPARENT)
                    self._transparent_applied = True
                except tk.TclError as exc:
                    print(f"[!] -transparentcolor 不可用: {exc}")
            if not self.args.no_click_through:
                self._make_click_through()
        except tk.TclError as exc:
            print(f"[!] 设置覆盖层样式失败: {exc}")

    def _make_click_through(self) -> None:
        """鼠标穿透 / 不抢焦点 / 不进 alt-tab。"""
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetParent.restype = ctypes.c_void_p
            user32.GetParent.argtypes = [ctypes.c_void_p]
            user32.GetWindowLongW.restype = ctypes.c_long
            user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            user32.SetWindowLongW.restype = ctypes.c_long
            user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]

            win_id = self.root.winfo_id()
            parent = user32.GetParent(ctypes.c_void_p(win_id))
            hwnd = parent or win_id  # overrideredirect 时 GetParent 通常是 0，直接用自身
            style = user32.GetWindowLongW(ctypes.c_void_p(hwnd), GWL_EXSTYLE)
            new_style = style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
            user32.SetWindowLongW(ctypes.c_void_p(hwnd), GWL_EXSTYLE, new_style)
            if self.args.debug:
                applied = user32.GetWindowLongW(ctypes.c_void_p(hwnd), GWL_EXSTYLE)
                print(f"[debug] hwnd=0x{win_id:X} parent={'0x%X' % parent if parent else 0} "
                      f"exstyle 0x{style:X} -> 0x{applied:X}")
            # 不抢焦点
            try:
                user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1),
                                    0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # NOSIZE|NOMOVE|NOACTIVATE
            except Exception:  # noqa: BLE001
                pass
        except Exception as exc:  # noqa: BLE001
            print(f"[!] 设置鼠标穿透失败: {exc}")

    def _alive(self) -> bool:
        try:
            return bool(self.root.winfo_exists()) and bool(self.canvas.winfo_exists())
        except tk.TclError:
            return False

    def _rebuild(self) -> bool:
        """窗口被外部销毁时重建（例如被系统/其他程序关掉）。"""
        if self.args.demo:
            # demo 窗口（有标题栏）被用户关掉时，直接结束，不要复活
            return False
        if self.args.debug:
            print("[debug] 窗口已失效，尝试重建 ...")
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass
        now = time.perf_counter()
        self._rebuild_times = [t for t in self._rebuild_times if now - t < 5.0]
        self._rebuild_times.append(now)
        if len(self._rebuild_times) > 5:
            print("[ERROR] 5 秒内窗口被销毁超过 5 次，放弃重建。")
            print("        试试：1) 游戏切换成【无边框窗口化】 2) 加 --no-click-through 再跑一次")
            self.stopping = True
            return False

        self.window_rect = None
        self._transparent_applied = False
        try:
            self._create_window()
            if not self.args.demo:
                self._apply_overlay_style()
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"[!] 重建窗口失败: {exc}")
            return False

    def _fatal(self) -> None:
        message = self.message or "启动失败"
        print(f"[ERROR] {message}")
        try:
            self.canvas.delete("all")
            self.canvas.create_text(160, 60, text=message, fill="#ff6b6b",
                                    font=("Consolas", 10), width=300, justify="center")
            self.root.after(2500, self.root.destroy)
            self.root.mainloop()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------ 初始化

    def _setup_process(self) -> bool:
        from cs2py.game import gGame
        from cs2py.process import ProcessMgr

        if ProcessMgr.attach(self.args.process) != 0:
            self.message = f"附加 {self.args.process} 失败（进程没开？）"
            return False

        resolved = False
        if self.args.offsets == "auto" and off.update_offsets(ProcessMgr):
            self.offset_mode = "特征码扫描"
            resolved = True
        if not resolved:
            off.apply_static_offsets()
            if off.static_offsets_usable(ProcessMgr):
                self.offset_mode = "dump 静态偏移"
                resolved = True
        if not resolved:
            self.message = "偏移不可用，先跑 python tools\\diag.py"
            return False

        if not gGame.init_address():
            self.message = "InitAddress 失败（找不到 client.dll）"
            return False
        self.game = gGame
        return True

    # ------------------------------------------------------------ 热键

    def _poll_keys(self) -> None:
        user32 = ctypes.WinDLL("user32")
        for name, code in VK.items():
            pressed = bool(user32.GetAsyncKeyState(code) & 0x8000)
            if pressed and not self._key_state[name]:
                self._on_key(name)
            self._key_state[name] = pressed

    def _on_key(self, name: str) -> None:
        if name == "F2":
            self.show_bones = not self.show_bones
        elif name == "F3":
            self.show_names = not self.show_names
        elif name == "F4":
            self.show_health = not self.show_health
        elif name == "F5":
            self.team_only = not self.team_only
        elif name == "F10":
            print("[+] F10 退出")
            self.stopping = True

    # ------------------------------------------------------------ 循环

    def _frame(self) -> None:
        """画一帧。异常在这里兜住，不让它把循环打断。"""
        if self.args.demo:
            self._render_demo()
        else:
            self._render_real()

    def run(self) -> None:
        """自驱动循环：不用 mainloop，这样即使窗口被外部销毁也能重建后继续。

        （F10 或 Ctrl+C 退出；root.destroy() 不再会终止整个程序）
        """
        interval = 1.0 / max(1.0, self.args.hz)

        try:
            self._loop(interval)
        except KeyboardInterrupt:
            print("\n[+] Ctrl+C 退出")
        finally:
            try:
                self.root.destroy()
            except Exception:  # noqa: BLE001
                pass

    def _loop(self, interval: float) -> None:
        consecutive_errors = 0
        while not self.stopping:
            start = time.perf_counter()

            self._poll_keys()

            if not self._alive():
                print("[!] 窗口已失效（被外部销毁？），尝试重建 ...")
                if not self._rebuild():
                    print("[ERROR] 重建失败，退出")
                    break
                continue

            try:
                self._frame()
                consecutive_errors = 0
            except tk.TclError as exc:
                consecutive_errors += 1
                print(f"[!] 渲染 TclError: {exc}")
                if self.args.debug:
                    traceback.print_exc()
                if consecutive_errors >= 2:
                    self._rebuild()
                    consecutive_errors = 0
            except Exception as exc:  # noqa: BLE001
                consecutive_errors += 1
                self.message = str(exc)
                if consecutive_errors <= 3:
                    print(f"[!] 渲染异常: {exc}")
                    if self.args.debug:
                        traceback.print_exc()

            try:
                self.root.update()  # 处理窗口事件（移动/缩放/需要重绘）
            except tk.TclError:
                self._rebuild()

            self._frames += 1
            now = time.perf_counter()
            if now - self._fps_t0 >= 0.5:
                self.fps = self._frames / (now - self._fps_t0)
                self._frames = 0
                self._fps_t0 = now

            time.sleep(max(0.0, interval - (time.perf_counter() - start)))

    # ------------------------------------------------------------ 真实数据

    def _render_real(self) -> None:
        from cs2py.entity import iter_entities, read_local_player
        from cs2py.process import ProcessMgr

        rect = game_client_rect(self.args.window_title)
        if rect is None:
            rect = (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
            self.message = "没找到游戏窗口，临时覆盖主屏"
        else:
            self.message = ""

        x, y, width, height = rect
        if rect != self.window_rect:
            self.window_rect = rect
            self.window_size = (width, height)
            self.root.geometry(f"{width}x{height}+{x}+{y}")
            self.root.update_idletasks()
            # geometry/overrideredirect 变更后扩展样式可能丢失，重设一次
            self._apply_overlay_style()
            if self.args.debug:
                print(f"[debug] overlay rect -> {rect}")

        if not self.view.update(ProcessMgr, self.game.matrix):
            self.message = "读不到视图矩阵（还没进地图？）"
            self.canvas.delete("all")
            self._draw_hud()
            return
        self.view.resize(width, height)

        local = read_local_player()
        players = list(iter_entities(max_players=self.args.limit, profile="esp"))
        self.player_count = len(players)

        self.canvas.delete("all")
        local_team = local.controller.team_id if local else 0
        local_pos = local.pawn.pos if local else None
        local_pawn = local.pawn.address if local else 0

        for index, entity in players:
            if local_pawn and entity.pawn.address == local_pawn:
                continue
            if self.team_only and local_team and entity.controller.team_id == local_team:
                continue
            self._draw_player(entity, local_team, local_pos, index)

        self._draw_hud()

    def _draw_player(self, entity, local_team: int, local_pos, index: int) -> None:
        pawn = entity.pawn
        alive = pawn.health > 0
        same_team = bool(local_team) and entity.controller.team_id == local_team
        color = TEAMMATE_COLOR if same_team else TEAM_COLOR.get(entity.controller.team_id, "#9aa4b2")
        if not alive:
            color = DEAD_COLOR

        bone_screen: dict[int, Vec2 | None] = {}
        head_screen = feet_screen = None
        if self.show_bones and pawn.bones:
            indices = sorted({i for chain in _bone_chains() for i in chain})
            projected = self.view.world_to_screen_many([pawn.bones[i] for i in indices])
            for bone_index, screen in zip(indices, projected):
                bone_screen[bone_index] = screen
            head_screen = bone_screen.get(BONE["head"])
            ankle_l = bone_screen.get(BONE["ankle_L"])
            ankle_r = bone_screen.get(BONE["ankle_R"])
            if ankle_l and ankle_r:
                feet_screen = Vec2((ankle_l.x + ankle_r.x) / 2.0, max(ankle_l.y, ankle_r.y))
            elif head_screen is not None:
                feet_screen = head_screen

        if head_screen is None or feet_screen is None:
            feet_world = pawn.abs_origin if pawn.abs_origin.is_valid() else Vec3(pawn.pos.x, pawn.pos.y, pawn.pos.z)
            box = box_from_world(self.view.matrix, feet_world, self.view.width, self.view.height)
        else:
            box = box_from_head_feet(head_screen, feet_screen)

        if box is None or not box.is_valid():
            return
        if box.bottom < 0 or box.top > self.view.height or box.right < 0 or box.left > self.view.width:
            return

        distance = distance_text(local_pos.distance_to(pawn.pos)) if local_pos else ""
        self._draw_box(box, color, pawn.health, entity.controller.player_name, distance, alive)

        if self.show_bones and bone_screen:
            for start, end in skeleton_segments(bone_screen):
                self.canvas.create_line(start.x, start.y, end.x, end.y, fill=color, width=1)

    def _draw_box(self, box: Rect, color: str, health: int, name: str,
                  distance: str, alive: bool) -> None:
        canvas = self.canvas
        canvas.create_rectangle(box.left, box.top, box.right, box.bottom,
                                outline=color, width=1,
                                dash=None if alive else (3, 3))

        if self.show_health:
            bar_x = box.left - 5
            ratio = max(0.0, min(1.0, health / 100.0))
            canvas.create_rectangle(bar_x, box.top, bar_x + 3, box.bottom,
                                    outline="", fill="#20262e")
            if ratio > 0:
                filled_top = box.bottom - box.height * ratio
                canvas.create_rectangle(bar_x, filled_top, bar_x + 3, box.bottom,
                                        outline="", fill=health_color(ratio))

        if self.show_names:
            label = (name or "")[:18]
            if distance:
                label = f"{label} [{distance}]"
            text_id = canvas.create_text(box.center_x, box.top - 9, text=label,
                                         fill=TEXT, font=("Consolas", 9), anchor="s")
            bbox = canvas.bbox(text_id)
            if bbox:
                shadow = canvas.create_rectangle(bbox[0] - 2, bbox[1] - 1, bbox[2] + 2, bbox[3] + 1,
                                                 outline="", fill=SHADOW)
                canvas.tag_lower(shadow, text_id)

    def _draw_hud(self) -> None:
        flags = [name for name, enabled in
                 (("骨骼", self.show_bones), ("名字", self.show_names),
                  ("血量", self.show_health), ("仅敌人", self.team_only)) if enabled]
        mode = "DEMO" if self.args.demo else self.offset_mode
        self.canvas.create_text(
            8, 8, anchor="nw",
            text=f"cs2py ESP | {self.player_count} 人 | {self.fps:.0f} fps | {mode} | "
                 f"{' + '.join(flags) or '空'} | F2骨骼 F3名字 F4血量 F5敌人 F10退出"
                 + (f" | {self.message}" if self.message else ""),
            fill="#9aa4b2", font=("Consolas", 9),
        )

    # ------------------------------------------------------------ demo

    def _render_demo(self) -> None:
        width, height = self.window_size
        elapsed = time.perf_counter() - self.demo_t0
        yaw = (elapsed * 12.0) % 360.0

        self.canvas.delete("all")
        camera = Vec3(0.0, 0.0, 64.0)
        matrix = demo_matrix(camera, yaw, 0.0, 90.0, width, height)
        self.view.set_matrix(matrix)
        self.view.resize(width, height)

        demo_players = [
            ("Bot_Alpha", 2, 87, Vec3(400.0, 120.0, 0.0)),
            ("Bot_Bravo", 2, 34, Vec3(650.0, -260.0, 0.0)),
            ("Teammate", 3, 100, Vec3(260.0, -320.0, 0.0)),
            ("Bot_Dead", 2, 0, Vec3(900.0, 40.0, 0.0)),
        ]
        self.player_count = len(demo_players)
        for name, team, hp, pos in demo_players:
            self._draw_demo_player(name, team, hp, pos, camera)

        self._draw_hud()
        self.canvas.create_text(width - 8, 8, anchor="ne", text="DEMO（假数据）",
                                fill="#ffb86b", font=("Consolas", 10, "bold"))

    def _draw_demo_player(self, name: str, team: int, hp: int, feet: Vec3, camera: Vec3) -> None:
        bones = _demo_bones(feet)
        indices = sorted(bones)
        projected = self.view.world_to_screen_many([bones[i] for i in indices])
        bone_screen = dict(zip(indices, projected))
        head_screen = bone_screen[BONE["head"]]
        ankle_l, ankle_r = bone_screen[BONE["ankle_L"]], bone_screen[BONE["ankle_R"]]
        if head_screen is None or ankle_l is None or ankle_r is None:
            return
        feet_screen = Vec2((ankle_l.x + ankle_r.x) / 2.0, max(ankle_l.y, ankle_r.y))
        box = box_from_head_feet(head_screen, feet_screen)
        if not box.is_valid():
            return

        color = TEAMMATE_COLOR if team == 3 else TEAM_COLOR[team]
        if hp <= 0:
            color = DEAD_COLOR
        distance = camera.distance_to(feet) * 0.01905
        self._draw_box(box, color, hp, name, f"{distance:.1f}m", hp > 0)
        if self.show_bones:
            for start, end in skeleton_segments(bone_screen):
                self.canvas.create_line(start.x, start.y, end.x, end.y, fill=color, width=1)

# ---------------------------------------------------------------- 辅助


def _bone_chains():
    from cs2py.esp import BONE_CHAINS

    return BONE_CHAINS


def _demo_bones(feet: Vec3) -> dict[int, Vec3]:
    """按真人比例造一副骨骼（脚底在 feet）。"""
    def at(right: float, up: float) -> Vec3:
        return Vec3(feet.x + right, feet.y, feet.z + up)

    return {
        BONE["pelvis"]: at(0, 32), BONE["spine_2"]: at(0, 42), BONE["spine_1"]: at(0, 50),
        BONE["neck_0"]: at(0, 57), BONE["head"]: at(0, 66),
        BONE["arm_upper_L"]: at(-7, 54), BONE["arm_lower_L"]: at(-12, 45), BONE["hand_L"]: at(-15, 36),
        BONE["arm_upper_R"]: at(7, 54), BONE["arm_lower_R"]: at(12, 45), BONE["hand_R"]: at(15, 36),
        BONE["leg_upper_L"]: at(-4, 30), BONE["leg_lower_L"]: at(-5, 16), BONE["ankle_L"]: at(-5, 2),
        BONE["leg_upper_R"]: at(4, 30), BONE["leg_lower_R"]: at(5, 16), BONE["ankle_R"]: at(5, 2),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="CS2 ESP 覆盖层")
    parser.add_argument("--process", default="cs2.exe")
    parser.add_argument("--window-title", default="Counter-Strike 2", help="游戏窗口标题")
    parser.add_argument("--hz", type=float, default=60.0)
    parser.add_argument("--limit", type=int, default=128)
    parser.add_argument("--no-bones", action="store_true")
    parser.add_argument("--no-names", action="store_true")
    parser.add_argument("--no-health", action="store_true")
    parser.add_argument("--no-click-through", action="store_true", help="不设置鼠标穿透（排查用）")
    parser.add_argument("--team-only", action="store_true")
    parser.add_argument("--offsets", choices=("auto", "static"), default="auto")
    parser.add_argument("--demo", action="store_true", help="假数据演示（不读取游戏）")
    parser.add_argument("--debug", action="store_true", help="打印窗口/句柄/异常堆栈")
    args = parser.parse_args(argv)

    if os.name != "nt":
        print("ESP 只能在 Windows 上运行（tkinter 透明窗口 + 读内存）。")
        return 1

    app = EspOverlay(args)
    if args.demo or app.game is not None:
        app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
