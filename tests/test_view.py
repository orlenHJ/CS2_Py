"""视图矩阵 / ESP 几何单测（纯 Python，可在 WSL 上跑）。"""

from __future__ import annotations

import math
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cs2py.esp import (  # noqa: E402
    BONE,
    BONE_CHAINS,
    Rect,
    box_from_head_feet,
    box_from_world,
    demo_matrix,
    health_color,
    skeleton_segments,
)
from cs2py.math3d import Vec2, Vec3  # noqa: E402
from cs2py.view import (  # noqa: E402
    CView,
    is_matrix_sane,
    parse_matrix,
    world_to_screen,
    world_to_screen_many,
)

W, H = 1920.0, 1080.0


def matrix_from_rows(rows: list[list[float]]) -> tuple[float, ...]:
    return tuple(value for row in rows for value in row)


# 简化投影：第 3 行(w) = (0,0,1,0) -> view = z；x/y 行直接把 x/z、y/z 映射到 [-1,1]
PERSPECTIVE = matrix_from_rows([
    [1, 0, 0, 0],
    [0, 1, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 1, 0],
])


class ViewTests(unittest.TestCase):
    def test_parse_matrix(self):
        data = struct.pack("<16f", *PERSPECTIVE)
        self.assertEqual(parse_matrix(data), PERSPECTIVE)
        self.assertIsNone(parse_matrix(b"\x00" * 63))
        self.assertIsNone(parse_matrix(struct.pack("<16f", *([float("nan")] * 16))))

    def test_matrix_sane(self):
        self.assertTrue(is_matrix_sane(PERSPECTIVE))
        self.assertFalse(is_matrix_sane(None))
        self.assertFalse(is_matrix_sane((0.0,) * 16))

    def test_center_projection(self):
        # 恒等矩阵：view = z，所以正前方 (0,0,100) 投影到屏幕中心
        point = world_to_screen(PERSPECTIVE, Vec3(0, 0, 100), W, H)
        self.assertAlmostEqual(point.x, W / 2)
        self.assertAlmostEqual(point.y, H / 2)

    def test_right_projection(self):
        point = world_to_screen(PERSPECTIVE, Vec3(100, 0, 100), W, H)
        self.assertAlmostEqual(point.x, W)  # 1.0 * W/2 + W/2
        self.assertAlmostEqual(point.y, H / 2)

    def test_above_projection_screen_y_goes_up(self):
        point = world_to_screen(PERSPECTIVE, Vec3(0, 100, 100), W, H)
        # m1 行是 +y -> sy 变小（屏幕上方）：540 - 100/100*540 = 0
        self.assertAlmostEqual(point.y, 0.0)

    def test_behind_camera(self):
        self.assertIsNone(world_to_screen(PERSPECTIVE, Vec3(0, 0, -5), W, H))
        self.assertIsNone(world_to_screen(PERSPECTIVE, Vec3(0, 0, 0.005), W, H))

    def test_many(self):
        points = world_to_screen_many(PERSPECTIVE, [Vec3(0, 0, 100), Vec3(0, 0, -100)], W, H)
        self.assertIsNotNone(points[0])
        self.assertIsNone(points[1])

    def test_cview(self):
        view = CView()
        self.assertIsNone(view.world_to_screen(Vec3(0, 0, 100)))
        self.assertTrue(view.set_matrix(PERSPECTIVE))
        view.resize(W, H)
        self.assertIsNotNone(view.world_to_screen(Vec3(0, 0, 100)))
        self.assertFalse(view.set_matrix((0.0,) * 16))
        self.assertIsNone(view.world_to_screen(Vec3(0, 0, 100)))

    def test_demo_matrix_ahead_is_center(self):
        camera = Vec3(0, 0, 64)
        matrix = demo_matrix(camera, 0.0, 0.0, 90.0, W, H)
        point = world_to_screen(matrix, Vec3(500, 0, 64), W, H)
        self.assertAlmostEqual(point.x, W / 2, places=3)
        self.assertAlmostEqual(point.y, H / 2, places=3)

    def test_demo_matrix_right_side(self):
        # 朝东(yaw=0) 时南边(-Y) 在右手边
        camera = Vec3(0, 0, 64)
        matrix = demo_matrix(camera, 0.0, 0.0, 90.0, W, H)
        point = world_to_screen(matrix, Vec3(500, -300, 64), W, H)
        self.assertGreater(point.x, W / 2)
        self.assertAlmostEqual(point.y, H / 2, places=3)

    def test_demo_matrix_yaw_90(self):
        camera = Vec3(0, 0, 64)
        matrix = demo_matrix(camera, 90.0, 0.0, 90.0, W, H)
        ahead = world_to_screen(matrix, Vec3(0, 500, 64), W, H)
        self.assertAlmostEqual(ahead.x, W / 2, places=3)
        self.assertAlmostEqual(ahead.y, H / 2, places=3)


class EspGeometryTests(unittest.TestCase):
    def test_box_from_head_feet(self):
        box = box_from_head_feet(Vec2(100, 50), Vec2(110, 150))
        self.assertAlmostEqual(box.center_x, 105)
        self.assertAlmostEqual(box.top, 48)  # head_pad=2
        self.assertAlmostEqual(box.bottom, 150)
        self.assertAlmostEqual(box.height, 102)
        self.assertAlmostEqual(box.width, 102 * 0.45)
        self.assertTrue(box.is_valid())

    def test_box_invalid_when_tiny(self):
        self.assertFalse(box_from_head_feet(Vec2(0, 0), Vec2(0, 2)).is_valid())

    def test_rect_helpers(self):
        rect = Rect(10, 20, 30, 60)
        self.assertAlmostEqual(rect.width, 20)
        self.assertAlmostEqual(rect.height, 40)
        self.assertAlmostEqual(rect.center_x, 20)

    def test_box_from_world(self):
        camera = Vec3(0, 0, 64)
        matrix = demo_matrix(camera, 0.0, 0.0, 90.0, W, H)
        box = box_from_world(matrix, Vec3(500, 0, 0), W, H)
        self.assertIsNotNone(box)
        self.assertTrue(box.is_valid())
        # 脚在 z=0，头在 z=72，相机在 64 -> 脚更低（sy 更大）
        self.assertGreater(box.bottom, box.top)

    def test_skeleton_segments_full(self):
        bones = {index: Vec2(index, index) for chain in BONE_CHAINS for index in chain}
        segments = skeleton_segments(bones)
        self.assertEqual(len(segments), 15)  # 5 条链 × 3 段

    def test_skeleton_segments_missing_bone_breaks_chain(self):
        bones = {index: Vec2(index, index) for chain in BONE_CHAINS for index in chain}
        del bones[BONE["arm_lower_L"]]
        segments = skeleton_segments(bones)
        self.assertLess(len(segments), 15)

    def test_health_color(self):
        self.assertEqual(health_color(1.0), "#5ad65a")
        self.assertNotEqual(health_color(0.9), health_color(0.1))

        def channels(color: str) -> tuple[int, int, int]:
            return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)

        red, green, _ = channels(health_color(0.1))
        self.assertGreater(red, green)  # 低血量偏红
        red, green, _ = channels(health_color(0.95))
        self.assertGreater(green, red)  # 高血量偏绿

    def test_bone_indices(self):
        self.assertEqual(BONE["head"], 6)
        self.assertEqual(BONE["pelvis"], 0)
        self.assertEqual(BONE["ankle_R"], 27)


if __name__ == "__main__":
    unittest.main(verbosity=2)
