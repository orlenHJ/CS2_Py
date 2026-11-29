"""雷达几何单测（纯 Python，可在 WSL/Linux 上跑）。"""

from __future__ import annotations

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cs2py.math3d import Vec2, Vec3  # noqa: E402
from cs2py.radar import (  # noqa: E402
    UNIT_TO_METER,
    RadarConfig,
    facing_angle_screen,
    fov_cone,
    is_inside,
    relative_components,
    world_to_radar,
)

LOCAL = Vec3(0.0, 0.0, 0.0)


class RelativeTests(unittest.TestCase):
    def test_ahead_when_facing_east(self):
        forward, right, distance = relative_components(LOCAL, 0.0, Vec3(100.0, 0.0, 0.0))
        self.assertAlmostEqual(forward, 100.0)
        self.assertAlmostEqual(right, 0.0, places=6)
        self.assertAlmostEqual(distance, 100.0)

    def test_north_is_left_when_facing_east(self):
        # 朝东(yaw=0)时，北(+Y)在左手边 -> right 为负
        forward, right, _ = relative_components(LOCAL, 0.0, Vec3(0.0, 100.0, 0.0))
        self.assertAlmostEqual(forward, 0.0, places=6)
        self.assertAlmostEqual(right, -100.0)

    def test_ahead_when_facing_north(self):
        forward, right, _ = relative_components(LOCAL, 90.0, Vec3(0.0, 100.0, 0.0))
        self.assertAlmostEqual(forward, 100.0, places=6)
        self.assertAlmostEqual(right, 0.0, places=6)

    def test_east_is_right_when_facing_north(self):
        forward, right, _ = relative_components(LOCAL, 90.0, Vec3(100.0, 0.0, 0.0))
        self.assertAlmostEqual(forward, 0.0, places=6)
        self.assertAlmostEqual(right, 100.0)

    def test_distance_is_horizontal_only(self):
        _, _, distance = relative_components(LOCAL, 0.0, Vec3(30.0, 40.0, 999.0))
        self.assertAlmostEqual(distance, 50.0)


class RadarMappingTests(unittest.TestCase):
    def setUp(self):
        self.config = RadarConfig(radius_px=250.0, range_units=3000.0, rotate=True)
        self.center = Vec2(250.0, 250.0)

    def test_full_range_ahead_hits_top_edge(self):
        point = world_to_radar(LOCAL, 0.0, Vec3(3000.0, 0.0, 0.0), self.config, self.center)
        self.assertAlmostEqual(point.x, 250.0, places=6)
        self.assertAlmostEqual(point.y, 0.0, places=6)

    def test_half_range_ahead(self):
        point = world_to_radar(LOCAL, 0.0, Vec3(1500.0, 0.0, 0.0), self.config, self.center)
        self.assertAlmostEqual(point.y, 125.0, places=6)

    def test_left_goes_to_left_side(self):
        # 朝东，目标在北 -> 屏幕左半边
        point = world_to_radar(LOCAL, 0.0, Vec3(0.0, 1500.0, 0.0), self.config, self.center)
        self.assertLess(point.x, 250.0)
        self.assertAlmostEqual(point.x, 125.0, places=6)

    def test_rotation_keeps_relative_direction(self):
        # 玩家朝北(yaw=90)，敌人在北 -> 仍然画在正上方
        point = world_to_radar(LOCAL, 90.0, Vec3(0.0, 3000.0, 0.0), self.config, self.center)
        self.assertAlmostEqual(point.x, 250.0, places=6)
        self.assertAlmostEqual(point.y, 0.0, places=6)

    def test_fixed_mode_uses_world_axes(self):
        config = RadarConfig(radius_px=250.0, range_units=3000.0, rotate=False)
        north = world_to_radar(LOCAL, 0.0, Vec3(0.0, 3000.0, 0.0), config, self.center)
        self.assertAlmostEqual(north.x, 250.0, places=6)
        self.assertAlmostEqual(north.y, 0.0, places=6)  # 北朝上
        east = world_to_radar(LOCAL, 0.0, Vec3(3000.0, 0.0, 0.0), config, self.center)
        self.assertAlmostEqual(east.x, 500.0, places=6)
        self.assertAlmostEqual(east.y, 250.0, places=6)

    def test_is_inside(self):
        self.assertTrue(is_inside(Vec2(250.0, 250.0), self.center, 250.0))
        self.assertTrue(is_inside(Vec2(250.0, 0.0), self.center, 250.0))
        self.assertFalse(is_inside(Vec2(250.0, -1.0), self.center, 250.0))

    def test_units_to_meters(self):
        self.assertAlmostEqual(3000.0 * UNIT_TO_METER, 57.15, places=2)


class FacingAndConeTests(unittest.TestCase):
    def test_facing_relative(self):
        self.assertAlmostEqual(facing_angle_screen(90.0, 90.0, True), 0.0)
        self.assertAlmostEqual(facing_angle_screen(90.0, 180.0, True), 90.0)
        self.assertAlmostEqual(facing_angle_screen(90.0, 180.0, False), 180.0)

    def test_cone_points_up_in_rotate_mode(self):
        config = RadarConfig(radius_px=100.0, range_units=1000.0, rotate=True, fov=90.0)
        points = fov_cone(LOCAL, 0.0, config, Vec2(100.0, 100.0))
        self.assertEqual(len(points), 3)
        self.assertAlmostEqual(points[0].x, 100.0, places=6)
        self.assertAlmostEqual(points[1].x, 100.0 - 98.0 * math.sin(math.radians(45)), places=6)
        self.assertAlmostEqual(points[1].y, 100.0 - 98.0 * math.cos(math.radians(45)), places=6)
        self.assertGreater(points[2].x, 100.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
