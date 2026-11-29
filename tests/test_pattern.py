"""不需要 Windows / 不需要 cs2.exe 的纯逻辑自测。

运行：
    python -m unittest discover -s tests -v        # Windows
    python3 -m unittest discover -s tests -v       # WSL / Linux（也可以用 WSL 跑）
"""

from __future__ import annotations

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cs2py import pattern as pat  # noqa: E402
from cs2py import offsets as off  # noqa: E402


class PatternTests(unittest.TestCase):
    def test_parse(self):
        p = pat.parse("48 8B 0D ?? ?? ?? ?? E9")
        self.assertEqual(len(p), 8)
        self.assertEqual(list(p.tokens), [0x48, 0x8B, 0x0D, -1, -1, -1, -1, 0xE9])
        # 锚点应该是"最长连续固定片段"
        self.assertEqual(p.anchor, (0, b"\x48\x8b\x0d"))

    def test_parse_without_spaces(self):
        self.assertEqual(list(pat.parse("488B0D????????").tokens),
                         list(pat.parse("48 8B 0D ?? ?? ?? ??").tokens))

    def test_parse_errors(self):
        with self.assertRaises(ValueError):
            pat.parse("")
        with self.assertRaises(ValueError):
            pat.parse("48 8B 0")
        with self.assertRaises(ValueError):
            pat.parse("48 ? 0D")
        with self.assertRaises(ValueError):
            pat.parse("?? ?? ??")

    def test_find_all_wildcards(self):
        buffer = bytes.fromhex("00112233445566778899")
        # 11 ?? ?? 44 命中偏移 1
        hits = list(pat.find_all(buffer, pat.parse("11 ?? ?? 44")))
        self.assertEqual(hits, [1])

    def test_find_all_overlap_and_edges(self):
        buffer = b"\xaa\xbb\xaa\xbb\xaa\xbb"
        hits = list(pat.find_all(buffer, pat.parse("AA BB AA")))
        self.assertEqual(hits, [0, 2])

    def test_find_all_no_match(self):
        self.assertEqual(list(pat.find_all(b"\x00" * 32, pat.parse("48 8B 0D"))), [])

    def test_anchor_at_tail_of_pattern(self):
        # 固定片段在特征码末尾，验证 base = index - offset 的计算
        buffer = bytes.fromhex("deadbeef99" + "cafebabe")
        hits = list(pat.find_all(buffer, pat.parse("?? ?? 99 CA FE BA BE")))
        self.assertEqual(hits, [2])

    def test_find_first(self):
        buffer = bytes.fromhex("0000 488b0d 0000 488b0d")
        self.assertEqual(pat.find_first(buffer, pat.parse("48 8B 0D")), 2)


class FakeManager:
    """内存里放一段假的 client.dll，用来测试 search_offsets / update_offsets。"""

    def __init__(self, base: int, buffer: bytes):
        self.base = base
        self.buffer = buffer

    def get_module_handle(self, _name: str) -> int:
        return self.base

    def get_module(self, _name: str):
        return self.base, len(self.buffer)

    def read_bytes(self, address: int, size: int):
        start = address - self.base
        if start < 0 or start + size > len(self.buffer):
            return None
        return self.buffer[start : start + size]

    def read_u64(self, address: int):
        data = self.read_bytes(address, 8)
        return None if data is None else struct.unpack("<Q", data)[0]

    def search_memory(self, signature: str, start: int, end: int, limit: int = 1):
        start = max(start, self.base)
        end = min(end, self.base + len(self.buffer))
        if start >= end:
            return []
        window = self.buffer[start - self.base : end - self.base]
        compiled = pat.parse(signature)
        return [start + index for index in list(pat.find_all(window, compiled))[:limit]]


BASE = 0x7FF800000000
SIZE = 0x4000


def put(buf: bytearray, offset: int, data: bytes) -> int:
    buf[offset : offset + len(data)] = data
    return BASE + offset


def rip_relative(target: int, instruction_offset_in_buf: int, opcode: bytes, tail: bytes = b"") -> bytes:
    """构造一条 <opcode> disp32 <tail> 指令，让 disp 指向 target。"""
    instruction_address = BASE + instruction_offset_in_buf
    disp = target - (instruction_address + len(opcode) + 4)
    return opcode + struct.pack("<i", disp) + tail


class OffsetScanTests(unittest.TestCase):
    def build_image(self):
        buf = bytearray(b"\xCC" * SIZE)
        expected = {}

        # 每个"全局变量"放在缓冲区里不同的位置
        targets = {
            "ENTITY_LIST": 0x1000,
            "LOCAL_PLAYER_CONTROLLER": 0x1010,
            "VIEW_MATRIX": 0x1020,
            "GLOBAL_VARS": 0x1030,
            "LOCAL_PLAYER_PAWN": 0x1040,
            "FORCE_JUMP": 0x1050,
            "VIEW_ANGLES": 0x1058,
        }
        positions = {
            "ENTITY_LIST": 0x100,
            "LOCAL_PLAYER_CONTROLLER": 0x200,
            "VIEW_MATRIX": 0x300,
            "GLOBAL_VARS": 0x400,
            "VIEW_ANGLES": 0x500,
            "LOCAL_PLAYER_PAWN": 0x600,
            "FORCE_JUMP": 0x700,
        }

        put(buf, positions["ENTITY_LIST"],
            rip_relative(BASE + targets["ENTITY_LIST"], positions["ENTITY_LIST"],
                         b"\x48\x8B\x0D", b"\x48\x89\x7C\x24\x08\x8B\xFA\xC1"))
        put(buf, positions["LOCAL_PLAYER_CONTROLLER"],
            rip_relative(BASE + targets["LOCAL_PLAYER_CONTROLLER"],
                         positions["LOCAL_PLAYER_CONTROLLER"], b"\x48\x8B\x05", b"\x48\x85\xC0\x74\x4F"))
        put(buf, positions["VIEW_MATRIX"],
            rip_relative(BASE + targets["VIEW_MATRIX"], positions["VIEW_MATRIX"],
                         b"\x48\x8D\x0D", b"\x48\xC1\xE0\x06"))
        put(buf, positions["GLOBAL_VARS"],
            rip_relative(BASE + targets["GLOBAL_VARS"], positions["GLOBAL_VARS"],
                         b"\x48\x89\x0D", b"\x48\x89\x41"))
        put(buf, positions["VIEW_ANGLES"],
            rip_relative(BASE + targets["VIEW_ANGLES"], positions["VIEW_ANGLES"],
                         b"\x48\x8B\x0D", b"\xE9" + b"\x00" * 4 + b"\xCC" * 4 + b"\x40\x55"))
        put(buf, positions["LOCAL_PLAYER_PAWN"],
            rip_relative(BASE + targets["LOCAL_PLAYER_PAWN"], positions["LOCAL_PLAYER_PAWN"],
                         b"\x48\x8D\x05", b"\xC3" + b"\xCC" * 8 + b"\x48\x83\xEC\x00\x8B\x0D"))
        put(buf, positions["FORCE_JUMP"],
            rip_relative(BASE + targets["FORCE_JUMP"], positions["FORCE_JUMP"],
                         b"\x48\x8B\x05", b"\x48\x8D\x1D\x00\x00\x00\x00\x48\x89\x45"))

        # VIEW_ANGLES 的那条指令是"取指针再解引用"
        struct.pack_into("<Q", buf, targets["VIEW_ANGLES"], BASE + 0x2000)

        expected["entity_list"] = BASE + targets["ENTITY_LIST"]
        expected["local_controller"] = BASE + targets["LOCAL_PLAYER_CONTROLLER"]
        expected["matrix"] = BASE + targets["VIEW_MATRIX"]
        expected["global_vars"] = BASE + targets["GLOBAL_VARS"]
        expected["local_pawn"] = BASE + targets["LOCAL_PLAYER_PAWN"] + 0x138
        expected["force_jump"] = BASE + targets["FORCE_JUMP"] + 0x30
        expected["view_angle"] = BASE + 0x2000 + 0x6140
        return buf, expected

    def test_search_offsets_single(self):
        buf, expected = self.build_image()
        mgr = FakeManager(BASE, bytes(buf))
        address = off.search_offsets(mgr, off.Signatures.ENTITY_LIST, BASE)
        self.assertEqual(address, expected["entity_list"])

    def test_update_offsets_all(self):
        buf, expected = self.build_image()
        mgr = FakeManager(BASE, bytes(buf))

        off.Offset.ENTITY_LIST = off.Offset.MATRIX = 0
        off.Offset.VIEW_ANGLE = off.Offset.LOCAL_PLAYER_CONTROLLER = 0
        off.Offset.LOCAL_PLAYER_PAWN = off.Offset.FORCE_JUMP = off.Offset.GLOBAL_VARS = 0

        self.assertTrue(off.update_offsets(mgr, scan_limit=SIZE))

        self.assertEqual(off.Offset.ENTITY_LIST, expected["entity_list"] - BASE)
        self.assertEqual(off.Offset.LOCAL_PLAYER_CONTROLLER, expected["local_controller"] - BASE)
        self.assertEqual(off.Offset.MATRIX, expected["matrix"] - BASE)
        self.assertEqual(off.Offset.GLOBAL_VARS, expected["global_vars"] - BASE)
        self.assertEqual(off.Offset.LOCAL_PLAYER_PAWN, expected["local_pawn"] - BASE)
        self.assertEqual(off.Offset.FORCE_JUMP, expected["force_jump"] - BASE)
        self.assertEqual(off.Offset.VIEW_ANGLE, expected["view_angle"] - BASE)

    def test_update_offsets_fails_when_signature_missing(self):
        mgr = FakeManager(BASE, b"\xCC" * SIZE)
        self.assertFalse(off.update_offsets(mgr, scan_limit=SIZE))

    def test_static_offsets_match_dump(self):
        # 抽查几个关键静态偏移，防止以后改坏
        self.assertEqual(off.Entity.PAWN_HEALTH, 0x938)
        self.assertEqual(off.Entity.IS_ALIVE, 0x934)
        self.assertEqual(off.Entity.PLAYER_PAWN, 0x92C)
        self.assertEqual(off.Pawn.POS, 0x14A4)
        self.assertEqual(off.Pawn.CURRENT_HEALTH, 0x34C)
        self.assertEqual(off.Pawn.GAME_SCENE_NODE, 0x330)
        self.assertEqual(off.Pawn.I_TEAM_NUM, 0x3E7)
        self.assertEqual(off.Pawn.B_SPOTTED_BY_MASK, 0x1EB8 + 0xC)

    def test_entity_list_layout(self):
        # 实测 build 26879581：步长 0x70（旧版 0x78），chunk 数组在 system+0x10
        self.assertEqual(off.EntityList.STRIDE, 0x70)
        self.assertEqual(off.EntityList.SYSTEM_LIST_OFFSET, 0x10)
        self.assertEqual(off.EntityList.HANDLE_MASK, 0x7FFF)
        self.assertEqual(off.EntityList.HANDLE_CHUNK_SHIFT, 9)
        self.assertEqual(off.EntityList.HANDLE_INDEX_MASK, 0x1FF)


class StaticOffsetTests(unittest.TestCase):
    def test_apply_static_offsets(self):
        off.apply_static_offsets()
        self.assertEqual(off.Offset.ENTITY_LIST, 0x27145B0)
        self.assertEqual(off.Offset.MATRIX, 0x25643D0)
        self.assertEqual(off.Offset.LOCAL_PLAYER_CONTROLLER, 0x2536300)
        self.assertEqual(off.Offset.LOCAL_PLAYER_PAWN, 0x255EAB8)
        self.assertEqual(off.Offset.GLOBAL_VARS, 0x222AAD0)

    def test_plausible_pointer(self):
        self.assertTrue(off.plausible_pointer(0x1F0000))
        self.assertTrue(off.plausible_pointer(0x7FF6_0000_1000))
        self.assertFalse(off.plausible_pointer(0))
        self.assertFalse(off.plausible_pointer(0xFFFF))
        self.assertFalse(off.plausible_pointer(None))

    def test_check_static_offsets(self):
        # 用小区块模拟 client.dll：RVA 0x100 存着指向 0x500 的指针
        buf = bytearray(b"\x00" * 0x1000)
        struct.pack_into("<Q", buf, 0x100, BASE + 0x500)
        mgr = FakeManager(BASE, bytes(buf))

        original = dict(off.STATIC_OFFSETS)
        try:
            off.STATIC_OFFSETS.update({
                "EntityList": 0x100,
                "LocalPlayerController": 0x100,
                "LocalPlayerPawn": 0x100,
                "GlobalVars": 0x100,
                "Matrix": 0x200,
            })
            checks = off.check_static_offsets(mgr)
            self.assertTrue(checks["EntityList"][1])
            self.assertEqual(checks["EntityList"][0], BASE + 0x500)
            self.assertTrue(off.static_offsets_usable(mgr))

            # 换成空内存（指针为 0）应判定失效
            empty = FakeManager(BASE, b"\x00" * 0x1000)
            self.assertFalse(off.static_offsets_usable(empty))
        finally:
            off.STATIC_OFFSETS.clear()
            off.STATIC_OFFSETS.update(original)


class VecTests(unittest.TestCase):
    def test_vec3(self):
        from cs2py.math3d import Vec3

        a = Vec3(0.0, 0.0, 0.0)
        b = Vec3(3.0, 4.0, 0.0)
        self.assertAlmostEqual(a.distance_to(b), 5.0)
        self.assertTrue(b.is_valid())
        self.assertFalse(Vec3(float("nan"), 0, 0).is_valid())
        self.assertFalse(Vec3(1e9, 0, 0).is_valid())


if __name__ == "__main__":
    unittest.main(verbosity=2)
