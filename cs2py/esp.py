"""ESP 的纯几何部分（不碰窗口、不碰内存，可单测）。

对应 C++ 工程的 Render.hpp：2D 方框、血量条、骨骼连线。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .math3d import Vec2, Vec3
from .view import world_to_screen

# 骨骼下标（与 C++ 的 BONEINDEX 一致）
BONE = {
    "pelvis": 0,
    "spine_2": 2,
    "spine_1": 4,
    "neck_0": 5,
    "head": 6,
    "arm_upper_L": 8,
    "arm_lower_L": 9,
    "hand_L": 10,
    "arm_upper_R": 13,
    "arm_lower_R": 14,
    "hand_R": 15,
    "leg_upper_L": 22,
    "leg_lower_L": 23,
    "ankle_L": 24,
    "leg_upper_R": 25,
    "leg_lower_R": 26,
    "ankle_R": 27,
}

BONE_COUNT = 30
BONE_STRIDE = 0x20  # Vec3 Pos(12) + pad(20)

# 骨骼连线（与 C++ BoneJointList 的 Trunk/LeftArm/RightArm/LeftLeg/RightLeg 一致）
BONE_CHAINS: tuple[tuple[int, ...], ...] = (
    (BONE["head"], BONE["neck_0"], BONE["spine_2"], BONE["pelvis"]),
    (BONE["neck_0"], BONE["arm_upper_L"], BONE["arm_lower_L"], BONE["hand_L"]),
    (BONE["neck_0"], BONE["arm_upper_R"], BONE["arm_lower_R"], BONE["hand_R"]),
    (BONE["pelvis"], BONE["leg_upper_L"], BONE["leg_lower_L"], BONE["ankle_L"]),
    (BONE["pelvis"], BONE["leg_upper_R"], BONE["leg_lower_R"], BONE["ankle_R"]),
)

PLAYER_HEIGHT_UNITS = 72.0  # 站立时脚到头顶大约 72 CS 单位


@dataclass(frozen=True)
class Rect:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def center_x(self) -> float:
        return (self.left + self.right) / 2.0

    def is_valid(self, min_height: float = 3.0) -> bool:
        return self.height >= min_height and self.width >= 2.0


def box_from_head_feet(head: Vec2, feet: Vec2,
                       width_scale: float = 0.45, head_pad: float = 2.0) -> Rect:
    """用头顶 + 脚底的屏幕坐标拼出 2D 方框。"""
    top = min(head.y, feet.y) - head_pad
    bottom = max(head.y, feet.y)
    height = max(1.0, bottom - top)
    width = height * width_scale
    center = (head.x + feet.x) / 2.0
    return Rect(center - width / 2.0, top, center + width / 2.0, bottom)


def box_from_world(matrix, feet_pos: Vec3, width: float, height: float,
                   height_units: float = PLAYER_HEIGHT_UNITS) -> Rect | None:
    """没有骨骼时的兜底：投影"脚底"和"脚底 + 72 单位"两点。"""
    feet = world_to_screen(matrix, feet_pos, width, height)
    head = world_to_screen(
        matrix, Vec3(feet_pos.x, feet_pos.y, feet_pos.z + height_units), width, height
    )
    if feet is None or head is None:
        return None
    return box_from_head_feet(head, feet)


def skeleton_segments(bone_screen: dict[int, Vec2 | None]) -> list[tuple[Vec2, Vec2]]:
    """把骨骼点连成线段；缺点的骨骼自动断开。"""
    segments: list[tuple[Vec2, Vec2]] = []
    for chain in BONE_CHAINS:
        for start, end in zip(chain, chain[1:]):
            a, b = bone_screen.get(start), bone_screen.get(end)
            if a is not None and b is not None:
                segments.append((a, b))
    return segments


def health_color(ratio: float) -> str:
    """血量比例 -> 颜色（绿 -> 黄 -> 红）。"""
    ratio = max(0.0, min(1.0, ratio))
    if ratio > 0.5:
        # 绿(90,214,90) -> 黄(230,190,80)
        t = (1.0 - ratio) * 2.0
        red = int(90 + (230 - 90) * t)
        green = int(214 + (190 - 214) * t)
        return f"#{red:02x}{green:02x}5a"
    # 黄 -> 红(224,82,82)
    t = 1.0 - ratio * 2.0
    red = int(230 + (224 - 230) * t)
    green = int(190 + (82 - 190) * t)
    return f"#{red:02x}{green:02x}52"


def distance_text(distance_units: float) -> str:
    from .radar import UNIT_TO_METER

    return f"{distance_units * UNIT_TO_METER:.1f}m"


def demo_matrix(camera_pos: Vec3, yaw_deg: float, pitch_deg: float,
                hfov_deg: float, screen_w: float, screen_h: float) -> tuple[float, ...]:
    """给 --demo 用：按相机朝向造一个和 CS 同格式的 4x4 视图投影矩阵。"""
    yaw = math.radians(yaw_deg)
    pitch = math.radians(pitch_deg)

    forward = Vec3(math.cos(pitch) * math.cos(yaw),
                   math.cos(pitch) * math.sin(yaw),
                   -math.sin(pitch))
    # 右方向 = forward × up(0,0,1) = (Fy, -Fx, 0)，归一化
    length = math.hypot(forward.y, forward.x)
    right = Vec3(forward.y / length, -forward.x / length, 0.0)
    up = Vec3(
        right.y * forward.z - right.z * forward.y,
        right.z * forward.x - right.x * forward.z,
        right.x * forward.y - right.y * forward.x,
    )

    tan_x = math.tan(math.radians(hfov_deg) / 2.0)
    tan_y = tan_x * (screen_h / screen_w)

    def row(axis: Vec3, scale: float) -> tuple[float, float, float, float]:
        sx, sy, sz = axis.x / scale, axis.y / scale, axis.z / scale
        return (sx, sy, sz,
                -(sx * camera_pos.x + sy * camera_pos.y + sz * camera_pos.z))

    return (
        *row(right, tan_x),
        *row(up, tan_y),
        *(0.0, 0.0, 0.0, 1.0),
        *(forward.x, forward.y, forward.z,
          -(forward.x * camera_pos.x + forward.y * camera_pos.y
            + forward.z * camera_pos.z)),
    )
