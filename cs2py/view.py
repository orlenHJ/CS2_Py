"""视图矩阵与世界坐标转屏幕（对应 C++ 工程的 View.hpp）。

矩阵来自 client.dll + dwViewMatrix（矩阵数据本身就在那个地址，64 字节 = 4x4 float，
行主序）。C++ 版本的公式是：

    view = m30*x + m31*y + m32*z + m33          # 深度
    sx   = W/2 + (m00*x + m01*y + m02*z + m03) / view * W/2
    sy   = H/2 - (m10*x + m11*y + m12*z + m13) / view * H/2

这里把"读矩阵"和"算坐标"拆开，纯函数部分可以在 Linux 上单测。
"""

from __future__ import annotations

import math
import struct

from .math3d import Vec2, Vec3

MATRIX_SIZE = 64  # 16 * float32


def parse_matrix(data: bytes) -> tuple[float, ...] | None:
    if data is None or len(data) != MATRIX_SIZE:
        return None
    values = struct.unpack("<16f", data)
    if not all(math.isfinite(value) for value in values):
        return None
    return values


def is_matrix_sane(matrix: tuple[float, ...] | None) -> bool:
    """粗检查：全 0 / 全 NaN 的矩阵直接 reject（还没进地图时常见）。"""
    if not matrix:
        return False
    if all(abs(value) < 1e-9 for value in matrix):
        return False
    return True


def world_to_screen(matrix: tuple[float, ...], pos: Vec3,
                    width: float, height: float) -> Vec2 | None:
    """世界坐标 -> 屏幕像素；在相机后面返回 None。"""
    view = (matrix[12] * pos.x + matrix[13] * pos.y
            + matrix[14] * pos.z + matrix[15])
    if view <= 0.01:
        return None

    half_w = width / 2.0
    half_h = height / 2.0
    sx = half_w + (matrix[0] * pos.x + matrix[1] * pos.y
                   + matrix[2] * pos.z + matrix[3]) / view * half_w
    sy = half_h - (matrix[4] * pos.x + matrix[5] * pos.y
                   + matrix[6] * pos.z + matrix[7]) / view * half_h
    if not (math.isfinite(sx) and math.isfinite(sy)):
        return None
    return Vec2(sx, sy)


def world_to_screen_many(matrix: tuple[float, ...], points: list[Vec3],
                         width: float, height: float) -> list[Vec2 | None]:
    return [world_to_screen(matrix, point, width, height) for point in points]


class CView:
    """等价 C++ CView：缓存矩阵 + WorldToScreen。"""

    def __init__(self) -> None:
        self.matrix: tuple[float, ...] | None = None
        self.width = 0.0
        self.height = 0.0

    def set_matrix(self, values: tuple[float, ...] | None) -> bool:
        self.matrix = values if is_matrix_sane(values) else None
        return self.matrix is not None

    def update(self, manager, matrix_address: int) -> bool:
        data = manager.read_bytes(matrix_address, MATRIX_SIZE)
        return self.set_matrix(parse_matrix(data))

    def resize(self, width: float, height: float) -> None:
        self.width = float(width)
        self.height = float(height)

    def world_to_screen(self, pos: Vec3) -> Vec2 | None:
        if self.matrix is None or self.width <= 0 or self.height <= 0:
            return None
        return world_to_screen(self.matrix, pos, self.width, self.height)

    def world_to_screen_many(self, points: list[Vec3]) -> list[Vec2 | None]:
        if self.matrix is None:
            return [None] * len(points)
        return world_to_screen_many(self.matrix, points, self.width, self.height)
