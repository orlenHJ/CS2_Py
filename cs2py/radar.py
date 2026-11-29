"""雷达几何（纯逻辑，可单测）。

对应 C++ 工程：Radar/Radar.cpp 里的 AddPoint / RevolveCoordinatesSystem

坐标约定（CS2 / Source）：
    +X = 东，+Y = 北，+Z = 上；yaw 逆时针增加（0 = 朝东，90 = 朝北）
屏幕约定：+x 向右，+y 向下

所以把世界坐标转成"相对本机玩家"的分量：
    forward =  dx*cos(yaw) + dy*sin(yaw)
    right   =  dx*sin(yaw) - dy*cos(yaw)
雷达屏幕上（本机始终在中心、上方 = 本机前方）：
    sx = cx + right   * scale
    sy = cy - forward * scale
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .math3d import Vec2, Vec3

# 1 CS 单位 ≈ 0.01905 米
UNIT_TO_METER = 0.01905


@dataclass
class RadarConfig:
    radius_px: float = 250.0  # 雷达半径（像素）
    range_units: float = 3000.0  # 雷达覆盖半径（CS 单位，约 57 米）
    rotate: bool = True  # True: 跟着本机朝向转；False: 北朝上
    fov: float = 90.0  # 用来画视锥的角度

    @property
    def scale(self) -> float:
        """像素 / 单位。"""
        return self.radius_px / self.range_units

    def to_meters(self, units: float) -> float:
        return units * UNIT_TO_METER


def relative_components(local_pos: Vec3, local_yaw: float, target_pos: Vec3) -> tuple[float, float, float]:
    """返回 (forward, right, distance)，单位仍是 CS 单位。"""
    dx = target_pos.x - local_pos.x
    dy = target_pos.y - local_pos.y
    yaw = math.radians(local_yaw)
    forward = dx * math.cos(yaw) + dy * math.sin(yaw)
    right = dx * math.sin(yaw) - dy * math.cos(yaw)
    distance = math.hypot(dx, dy)
    return forward, right, distance


def world_to_radar(
    local_pos: Vec3,
    local_yaw: float,
    target_pos: Vec3,
    config: RadarConfig,
    center: Vec2 | None = None,
) -> Vec2:
    """把目标的世界坐标映射到雷达画布的像素坐标。"""
    forward, right, _ = relative_components(local_pos, local_yaw, target_pos)
    if not config.rotate:
        # 北朝上：直接用世界 x/y
        forward, right = target_pos.y - local_pos.y, target_pos.x - local_pos.x

    cx = center.x if center else config.radius_px
    cy = center.y if center else config.radius_px
    scale = config.scale
    return Vec2(cx + right * scale, cy - forward * scale)


def is_inside(pos: Vec2, center: Vec2, radius: float) -> bool:
    return math.hypot(pos.x - center.x, pos.y - center.y) <= radius


def facing_angle_screen(local_yaw: float, target_yaw: float, rotate: bool = True) -> float:
    """目标朝向在屏幕上相对"正上方"的角度（度，顺时针为正，供 canvas 三角用）。"""
    if rotate:
        return target_yaw - local_yaw
    return target_yaw


def fov_cone(local_pos: Vec3, local_yaw: float, config: RadarConfig,
             center: Vec2 | None = None) -> list[Vec2]:
    """雷达视锥的三个顶点（中心 + 两条边），供 canvas 画多边形。"""
    cx = center.x if center else config.radius_px
    cy = center.y if center else config.radius_px
    radius = config.radius_px * 0.98
    yaw = 0.0 if config.rotate else local_yaw
    half = config.fov / 2.0
    points = [Vec2(cx, cy)]
    for delta in (-half, half):
        rad = math.radians(yaw + delta)
        # 屏幕上：yaw=0 对应正上方
        points.append(Vec2(cx + math.sin(rad) * radius, cy - math.cos(rad) * radius))
    return points
