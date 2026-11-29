"""三维/二维向量（对应 OS-ImGui 里的 Vec2 / Vec3）。"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class Vec3:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def __sub__(self, other: "Vec3") -> "Vec3":
        return Vec3(self.x - other.x, self.y - other.y, self.z - other.z)

    def length(self) -> float:
        return math.sqrt(self.x * self.x + self.y * self.y + self.z * self.z)

    def distance_to(self, other: "Vec3") -> float:
        return (self - other).length()

    def is_valid(self) -> bool:
        return all(math.isfinite(v) and abs(v) < 1.0e7 for v in (self.x, self.y, self.z))

    def __str__(self) -> str:
        return f"({self.x:8.1f}, {self.y:8.1f}, {self.z:7.1f})"


@dataclass
class Vec2:
    x: float = 0.0
    y: float = 0.0

    def distance_to(self, other: "Vec2") -> float:
        return math.hypot(self.x - other.x, self.y - other.y)
