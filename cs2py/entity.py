"""玩家实体（对应 C++ 工程的 Entity.h / Entity.cpp）。

本阶段只实现"读取人物位置信息"所需的部分：
    Controller: 名字 / 阵营 / 血量 / 是否存活 / 持有 pawn 的句柄
    Pawn:       世界坐标 / 血量 / 阵营 / 摄像机坐标 / GameSceneNode
骨骼、武器名、视角、aim punch 等留到后面再移植（见文件末尾 TODO）。
"""

from __future__ import annotations

import struct

from . import offsets as off
from .game import gGame
from .math3d import Vec2, Vec3
from .process import ProcessMgr

# 实体句柄拆分 / chunk 步长（实测 build 26879581：步长 0x70，旧版是 0x78）
_HANDLE_MASK = off.EntityList.HANDLE_MASK
_HANDLE_CHUNK_SHIFT = off.EntityList.HANDLE_CHUNK_SHIFT
_HANDLE_INDEX_MASK = off.EntityList.HANDLE_INDEX_MASK
_CHUNK_STRIDE = off.EntityList.STRIDE
_LIST_STRIDE = off.EntityList.STRIDE
_INVALID_HANDLE = off.EntityList.INVALID_HANDLE
_SYSTEM_LIST_OFFSET = off.EntityList.SYSTEM_LIST_OFFSET


class PlayerController:
    def __init__(self) -> None:
        self.address = 0
        self.team_id = 0
        self.health = 0
        self.alive_status = 0
        self.pawn_handle = 0
        self.player_name = ""

    def get_team_id(self) -> bool:
        value = ProcessMgr.read_i32(self.address + off.Entity.TEAM_ID)
        if value is None:
            return False
        self.team_id = value
        return True

    def get_health(self) -> bool:
        """控制器的血量在 m_iPawnHealth(0x938)；m_iHealth(0x34C) 在这一版恒为 0，仅作兜底。"""
        value = ProcessMgr.read_i32(self.address + off.Entity.PAWN_HEALTH)
        if value is None or not (0 <= value <= 200):
            fallback = ProcessMgr.read_i32(self.address + off.Entity.HEALTH)
            if fallback is None or not (0 <= fallback <= 200):
                return False
            value = fallback
        self.health = value
        return True

    def get_is_alive(self) -> bool:
        value = ProcessMgr.read_i32(self.address + off.Entity.IS_ALIVE)
        if value is None:
            return False
        self.alive_status = value
        return True

    def get_player_name(self) -> bool:
        name = ProcessMgr.read_string(self.address + off.Entity.ISZ_PLAYER_NAME, 260)
        if name is None:
            return False
        self.player_name = name or "Name_None"
        return True

    def get_player_pawn_address(self) -> int:
        """句柄 -> 实体列表 -> pawn。

            system = *(client.dll + dwEntityList)
            chunk  = *(system + 0x10 + 8 * ((h & 0x7FFF) >> 9))
            pawn   = *(chunk  + 0x70 * (h & 0x1FF))
        """
        handle = ProcessMgr.read_u32(self.address + off.Entity.PLAYER_PAWN)
        if handle is None:
            return 0
        self.pawn_handle = handle
        index = handle & _HANDLE_MASK
        if handle in (0, _INVALID_HANDLE) or index == _HANDLE_MASK:
            return 0

        system = ProcessMgr.read_u64(gGame.entity_list)
        if not system:
            return 0
        chunk = ProcessMgr.read_u64(
            system + _SYSTEM_LIST_OFFSET + 8 * (index >> _HANDLE_CHUNK_SHIFT)
        )
        if not chunk:
            return 0
        return ProcessMgr.read_u64(chunk + _CHUNK_STRIDE * (index & _HANDLE_INDEX_MASK)) or 0


class PlayerPawn:
    def __init__(self) -> None:
        self.address = 0
        self.pos = Vec3()
        self.camera_pos = Vec3()
        self.health = 0
        self.max_health = 0
        self.team_id = 0
        self.game_scene_node = 0
        self.fov = 0
        self.eye_angles = Vec2()  # x=pitch, y=yaw
        self.abs_origin = Vec3()  # 脚底附近（GameSceneNode::m_vecAbsOrigin）
        self.bones: list[Vec3] = []  # 30 个骨骼点，读不到就是空列表

    def get_pos(self) -> bool:
        value = ProcessMgr.read_vec3(self.address + off.Pawn.POS)
        if value is None:
            return False
        self.pos = Vec3(*value)
        return True

    def get_camera_pos(self) -> bool:
        value = ProcessMgr.read_vec3(self.address + off.Pawn.VEC_LAST_CLIP_CAMERA_POS)
        if value is None:
            return False
        self.camera_pos = Vec3(*value)
        return True

    def get_health(self) -> bool:
        value = ProcessMgr.read_i32(self.address + off.Pawn.CURRENT_HEALTH)
        if value is None:
            return False
        self.health = value
        return True

    def get_max_health(self) -> bool:
        value = ProcessMgr.read_i32(self.address + off.Pawn.MAX_HEALTH)
        if value is None:
            return False
        self.max_health = value
        return True

    def get_team_id(self) -> bool:
        value = ProcessMgr.read_i32(self.address + off.Pawn.I_TEAM_NUM)
        if value is None:
            return False
        self.team_id = value
        return True

    def get_eye_angles(self) -> bool:
        """C_CSPlayerPawn::m_angEyeAngles (0x3630)：QAngle，前两个 float 是 pitch/yaw。"""
        value = ProcessMgr.read_vec2(self.address + off.Pawn.ANG_EYE_ANGLES)
        if value is None:
            return False
        self.eye_angles = Vec2(*value)
        return True

    def get_game_scene_node(self) -> bool:
        value = ProcessMgr.read_u64(self.address + off.Pawn.GAME_SCENE_NODE)
        if value is None:
            return False
        self.game_scene_node = value
        return True

    def get_abs_origin(self) -> bool:
        if not self.game_scene_node:
            return False
        value = ProcessMgr.read_vec3(self.game_scene_node + off.SceneNode.ABS_ORIGIN)
        if value is None:
            return False
        self.abs_origin = Vec3(*value)
        return self.abs_origin.is_valid()

    def get_bones(self) -> bool:
        """读 30 个骨骼（每个 0x20 字节：Vec3 + pad）。读不到返回 False，不算致命错误。"""
        if not self.game_scene_node:
            return False
        bone_array = ProcessMgr.read_u64(self.game_scene_node + off.Pawn.BONE_ARRAY)
        if not bone_array:
            return False
        size = 30 * 0x20
        data = ProcessMgr.read_bytes(bone_array, size)
        if data is None or len(data) != size:
            return False
        bones = [Vec3(*struct.unpack_from("<3f", data, index * 0x20)) for index in range(30)]
        if not bones[0].is_valid():
            return False
        self.bones = bones
        return True

    def get_fov(self) -> bool:
        services = ProcessMgr.read_u64(self.address + off.Pawn.CAMERA_SERVICES)
        if not services:
            return False
        value = ProcessMgr.read_i32(services + off.Pawn.I_FOV_START)
        if value is None:
            return False
        self.fov = value
        return True


class CEntity:
    def __init__(self) -> None:
        self.controller = PlayerController()
        self.pawn = PlayerPawn()

    # ---------------------------------------------------------------- 更新

    def update_controller(self, controller_address: int) -> bool:
        if controller_address == 0:
            return False
        self.controller.address = controller_address
        if not self.controller.get_player_name():
            return False
        if not self.controller.get_health():
            return False
        if not self.controller.get_is_alive():
            return False
        if not self.controller.get_team_id():
            return False
        self.pawn.address = self.controller.get_player_pawn_address()
        return True

    def update_pawn(self, pawn_address: int, profile: str = "full") -> bool:
        """等价 CEntity::UpdatePawn()，按用途只读需要的字段。

        profile:
            "radar" - pos / 血量 / 阵营 / 朝向（每帧 syscall 最少）
            "esp"   - 再加上 max_health / GameSceneNode / abs origin / 骨骼
            "full"  - 再加摄像机坐标（run.py 用）
        """
        if pawn_address == 0:
            return False
        self.pawn.address = pawn_address
        if not self.pawn.get_pos():
            return False
        if not self.pawn.get_health():
            return False
        if not self.pawn.get_team_id():
            return False
        if not self.pawn.get_eye_angles():
            return False
        if profile == "radar":
            return True

        if not self.pawn.get_max_health():
            return False
        if not self.pawn.get_game_scene_node():
            return False

        # 下面这些属于"有更好、没有也能画"的字段，失败不影响实体本身
        self.pawn.get_abs_origin()
        self.pawn.get_bones()

        if profile == "esp":
            return True
        if not self.pawn.get_camera_pos():
            return False
        return True

    # ---------------------------------------------------------------- 查询

    def is_alive(self) -> bool:
        return self.controller.alive_status == 1 and self.pawn.health > 0

    def is_valid(self) -> bool:
        return self.pawn.address != 0 and self.pawn.pos.is_valid()

    # TODO(下一步移植): GetViewAngle / GetWeaponName / GetShotsFired /
    #                   GetAimPunchAngle / GetAimPunchCache / GetSpottedByMask /
    #                   GetFFlags / BoneData.UpdateAllBoneData / IsInScreen


def read_local_player() -> CEntity | None:
    """读取本机玩家（对应 Cheats.cpp 里 LocalEntity 那段）。"""
    controller_address = ProcessMgr.read_u64(gGame.local_controller)
    pawn_address = ProcessMgr.read_u64(gGame.local_pawn)
    if not controller_address:
        return None

    local = CEntity()
    if not local.update_controller(controller_address):
        return None
    if pawn_address:
        local.update_pawn(pawn_address)
    return local


def iter_controllers(max_index: int = off.EntityList.MAX_CONTROLLER_INDEX):
    """遍历 chunk0 里 index 1..max 的槽位，产出 (索引, controller 地址)。

        entity = *( entityListEntry + 0x70 * index )

    实测这一版玩家的 controller 索引很小（本机在 1），但其余实体（武器、pawn 等）
    也混在同一个数组里，所以后面还要按字段过滤。
    """
    if gGame.entity_list_entry == 0 and not gGame.update_entity_list_entry():
        return

    for index in range(1, max_index + 1):
        address = ProcessMgr.read_u64(gGame.entity_list_entry + index * _LIST_STRIDE)
        if address:
            yield index, address


def iter_entities(max_players: int = off.EntityList.MAX_CONTROLLER_INDEX,
                  profile: str = "full"):
    """产出 (索引, CEntity)，只包含"看起来确实是玩家控制器"的实体。

    过滤条件（宁可漏，不要脏数据）：
      1. 控制器能读出名字/阵营/存活标记/pawn 句柄
      2. 阵营是 2(T) 或 3(CT)
      3. pawn 句柄能解析出 pawn 地址
      4. pawn 的阵营和控制器一致，坐标合理
    """
    count = 0
    for index, address in iter_controllers(max_players):
        if count >= max_players:
            return

        entity = CEntity()
        if not entity.update_controller(address):
            continue

        # 阵营必须合法
        if entity.controller.team_id not in (2, 3):
            continue

        # pawn 句柄必须能解析
        if not entity.pawn.address:
            continue
        if not entity.update_pawn(entity.pawn.address, profile=profile):
            continue
        if entity.pawn.team_id not in (0, entity.controller.team_id):
            continue
        if not entity.pawn.pos.is_valid():
            continue

        count += 1
        yield index, entity
