"""偏移量：静态结构体偏移 + 运行时特征码扫描出来的偏移。

对应 C++ 工程：Offsets.h + Offsets.cpp
  - Signatures / Entity / Pawn / GlobalVar  -> 本文件里的同名变量
  - SearchOffsets() / UpdateOffsets()       -> search_offsets() / update_offsets()

静态值来自 dump: cs2-dumper-main/output/client_dll.hpp (build 14201)
另外 dump 的 offsets.hpp 里还有一批 dw* 全局地址，游戏版本匹配时可以直接用，
作为"特征码扫描失败"时的兜底（见 STATIC_OFFSETS / apply_static_offsets）。
"""

from __future__ import annotations

import struct


class Signatures:
    """client.dll 里的特征码（与 Offsets.h 中一致）。"""

    GLOBAL_VARS = "48 89 0D ?? ?? ?? ?? 48 89 41"
    VIEW_MATRIX = "48 8D 0D ?? ?? ?? ?? 48 C1 E0 06"
    VIEW_ANGLES = "48 8B 0D ?? ?? ?? ?? E9 ?? ?? ?? ?? CC CC CC CC 40 55"
    ENTITY_LIST = "48 8B 0D ?? ?? ?? ?? 48 89 7C 24 ?? 8B FA C1"
    LOCAL_PLAYER_CONTROLLER = "48 8B 05 ?? ?? ?? ?? 48 85 C0 74 4F"
    FORCE_JUMP = "48 8B 05 ?? ?? ?? ?? 48 8D 1D ?? ?? ?? ?? 48 89 45"
    LOCAL_PLAYER_PAWN = "48 8D 05 ?? ?? ?? ?? C3 CC CC CC CC CC CC CC CC 48 83 EC ?? 8B 0D"


class Entity:
    """CCSPlayerController (CBasePlayerController -> C_BaseEntity)。"""

    HEALTH = 0x34C  # C_BaseEntity::m_iHealth（控制器上已废弃，实测恒为 0）
    PAWN_HEALTH = 0x938  # CCSPlayerController::m_iPawnHealth（控制器血量要读这个）
    TEAM_ID = 0x3E7  # C_BaseEntity::m_iTeamNum
    IS_ALIVE = 0x934  # CCSPlayerController::m_bPawnIsAlive
    PLAYER_PAWN = 0x92C  # CCSPlayerController::m_hPlayerPawn
    ISZ_PLAYER_NAME = 0x6FC  # CBasePlayerController::m_iszPlayerName


class EntityList:
    """CGameEntitySystem 实体列表布局。

    实测（Steam buildid 26879581）：
        system   = *(client.dll + dwEntityList)
        chunk[0] = *(system + 0x10)
        entity   = *(chunk[chunkIdx] + 0x70 * subIdx)
    旧版步长是 0x78，这一版改成了 0x70。
    """

    SYSTEM_LIST_OFFSET = 0x10  # system + 0x10 -> chunk0 基址（也是 chunk 指针数组首元素）
    STRIDE = 0x70  # 每个 entity 在 chunk 内的步长（旧版 0x78）
    CHUNK_POINTER_SIZE = 0x8
    HANDLE_MASK = 0x7FFF  # CHandle 的 index 掩码
    HANDLE_CHUNK_SHIFT = 9  # index >> 9 = 第几个 chunk（每个 chunk 512 个）
    HANDLE_INDEX_MASK = 0x1FF  # index & 0x1FF = chunk 内下标
    MAX_CONTROLLER_INDEX = 128  # 遍历 controller 的上限（玩家 controller 索引很小）
    INVALID_HANDLE = 0xFFFFFFFF


class Pawn:
    """C_CSPlayerPawn (C_CSPlayerPawnBase -> C_BasePlayerPawn -> ... -> C_BaseEntity)。"""

    POS = 0x14A4  # C_BasePlayerPawn::m_vOldOrigin
    MAX_HEALTH = 0x348  # C_BaseEntity::m_iMaxHealth
    CURRENT_HEALTH = 0x34C  # C_BaseEntity::m_iHealth
    GAME_SCENE_NODE = 0x330  # C_BaseEntity::m_pGameSceneNode
    BONE_ARRAY = 0x140 + 0x80  # CSkeletonInstance::m_modelState + CModelState::m_pBoneArray
    ANG_EYE_ANGLES = 0x3630  # C_CSPlayerPawn::m_angEyeAngles
    VEC_LAST_CLIP_CAMERA_POS = 0x148C  # 原名已移除，暂用 m_vecLastCameraSetupLocalOrigin
    P_CLIPPING_WEAPON = 0x12A8  # 当前 schema 已移除，需改走 m_pWeaponServices
    I_SHOTS_FIRED = 0x1EE8  # C_CSPlayerPawn::m_iShotsFired
    FL_FLASH_DURATION = 0x1510  # C_CSPlayerPawnBase::m_flFlashDuration
    AIM_PUNCH_ANGLE = 0x1714  # 当前 schema 已移除
    AIM_PUNCH_CACHE = 0x1738  # 当前 schema 已移除
    I_ID_ENT_INDEX = 0x370C  # C_CSPlayerPawn::m_iIDEntIndex
    I_TEAM_NUM = 0x3E7  # C_BaseEntity::m_iTeamNum
    CAMERA_SERVICES = 0x1328  # C_BasePlayerPawn::m_pCameraServices
    I_FOV_START = 0x29C  # CCSPlayerBase_CameraServices::m_iFOVStart
    F_FLAGS = 0x3F4  # C_BaseEntity::m_fFlags
    B_SPOTTED_BY_MASK = 0x1EB8 + 0xC  # m_entitySpottedState + EntitySpottedState_t::m_bSpottedByMask
    WEAPON_SERVICES = 0x12F0  # C_BasePlayerPawn::m_pWeaponServices（替代 pClippingWeapon 用）


class SceneNode:
    """CGameSceneNode / CSkeletonInstance。"""

    ABS_ORIGIN = 0xC8  # CGameSceneNode::m_vecAbsOrigin（脚底附近）
    MODEL_STATE = 0x140  # CSkeletonInstance::m_modelState


class GlobalVar:
    """CSGlobalVarsBase —— 不是 schema 类，布局无法从 dump 更新，保持原值。"""

    REAL_TIME = 0x00
    FRAME_COUNT = 0x04
    MAX_CLIENTS = 0x10
    INTERVAL_PER_TICK = 0x14
    CURRENT_TIME = 0x2C
    CURRENT_TIME_2 = 0x30
    TICK_COUNT = 0x40
    INTERVAL_PER_TICK_2 = 0x44
    CURRENT_NETCHAN = 0x48
    CURRENT_MAP = 0x180
    CURRENT_MAP_NAME = 0x188


class NetVar:
    """其它模块级 netvar（写武器名、瞄准等后续功能会用到）。"""

    WEAPON_SERVICES_ACTIVE_WEAPON = 0x60  # CPlayer_WeaponServices::m_hActiveWeapon
    ENTITY_SPOTTED_STATE = 0x1EB8  # C_CSPlayerPawn::m_entitySpottedState


class Offset:
    """运行时由特征码扫描（或静态兜底）得到的 client.dll 相对偏移。"""

    ENTITY_LIST = 0
    MATRIX = 0
    VIEW_ANGLE = 0
    LOCAL_PLAYER_CONTROLLER = 0
    LOCAL_PLAYER_PAWN = 0
    FORCE_JUMP = 0
    GLOBAL_VARS = 0

    # 扫描范围上限（对应 C++ SearchOffsets 里的 ModuleAddress + 0x4000000）
    SCAN_LIMIT = 0x4000000

    @classmethod
    def as_dict(cls) -> dict[str, int]:
        return {
            "EntityList": cls.ENTITY_LIST,
            "Matrix": cls.MATRIX,
            "ViewAngles": cls.VIEW_ANGLE,
            "LocalPlayerController": cls.LOCAL_PLAYER_CONTROLLER,
            "LocalPlayerPawn": cls.LOCAL_PLAYER_PAWN,
            "ForceJump": cls.FORCE_JUMP,
            "GlobalVars": cls.GLOBAL_VARS,
        }

    @classmethod
    def clear(cls) -> None:
        cls.ENTITY_LIST = cls.MATRIX = cls.VIEW_ANGLE = 0
        cls.LOCAL_PLAYER_CONTROLLER = cls.LOCAL_PLAYER_PAWN = 0
        cls.FORCE_JUMP = cls.GLOBAL_VARS = 0


# --------------------------------------------------------------------------- 特征码扫描

# 名字 -> (特征码, 命中地址需要做的额外处理)
SIGNATURE_TABLE: dict[str, tuple[str, str | None]] = {
    "EntityList": (Signatures.ENTITY_LIST, None),
    "LocalPlayerController": (Signatures.LOCAL_PLAYER_CONTROLLER, None),
    "Matrix": (Signatures.VIEW_MATRIX, None),
    "GlobalVars": (Signatures.GLOBAL_VARS, None),
    "ViewAngles": (Signatures.VIEW_ANGLES, "deref+0x6140"),
    "LocalPlayerPawn": (Signatures.LOCAL_PLAYER_PAWN, "+0x138"),
    "ForceJump": (Signatures.FORCE_JUMP, "+0x30"),
}


def read_rip_displacement(manager, hit: int) -> int | None:
    """读 hit+3 处的 4 字节有符号位移，并算出指令引用的绝对地址。"""
    raw = manager.read_bytes(hit + 3, 4)
    if raw is None:
        return None
    displacement = struct.unpack("<i", raw)[0]
    return hit + displacement + 7


def search_offsets(manager, signature: str, module_base: int,
                   scan_limit: int = Offset.SCAN_LIMIT) -> int:
    """等价 C++ SearchOffsets()：命中地址 + 3 读 disp32，返回 命中 + disp + 7。

    注意：C++ 版本把位移当无符号 DWORD 读；x86-64 的 disp32 是有符号的，
    这里用有符号解读，位移为正时与 C++ 完全相同，为负时才是正确值。
    """
    hits = manager.search_memory(signature, module_base, module_base + scan_limit, limit=1)
    if not hits:
        return 0
    return read_rip_displacement(manager, hits[0]) or 0


def resolve_signature(manager, name: str, module_base: int,
                      scan_limit: int = Offset.SCAN_LIMIT) -> tuple[int, int]:
    """扫描单个特征码并完成额外处理，返回 (最终绝对地址, 首个命中地址)。"""
    signature, adjust = SIGNATURE_TABLE[name]
    hits = manager.search_memory(signature, module_base, module_base + scan_limit, limit=1)
    if not hits:
        return 0, 0

    hit = hits[0]
    address = read_rip_displacement(manager, hit)
    if not address:
        return 0, hit

    if adjust == "deref+0x6140":
        pointer = manager.read_u64(address)
        if not pointer:
            return 0, hit
        address = pointer + 0x6140
    elif adjust == "+0x138":
        address += 0x138
    elif adjust == "+0x30":
        address += 0x30
    return address, hit


def scan_offsets(manager, module_name: str = "client.dll",
                 scan_limit: int | None = None, report=None) -> dict[str, int]:
    """逐个扫描全部特征码，返回 {名字: 绝对地址}；失败的项为 0。

    report 是可选回调 report(name, hit, absolute, rva)，用于诊断输出。
    """
    module_base, module_size = manager.get_module(module_name)
    if module_base == 0:
        return {name: 0 for name in SIGNATURE_TABLE}

    limit = scan_limit if scan_limit is not None else (module_size or Offset.SCAN_LIMIT)
    results: dict[str, int] = {}
    for name in SIGNATURE_TABLE:
        address, hit = resolve_signature(manager, name, module_base, limit)
        results[name] = address
        if report is not None:
            report(name, hit, address, address - module_base if address else 0)
    return results


def update_offsets(manager, module_name: str = "client.dll",
                   scan_limit: int | None = None, report=None) -> bool:
    """等价 C++ Offset::UpdateOffsets()：全部成功才返回 True。"""
    module_base = manager.get_module_handle(module_name)
    if module_base == 0:
        return False

    results = scan_offsets(manager, module_name, scan_limit, report)
    if all(results.values()):
        Offset.ENTITY_LIST = results["EntityList"] - module_base
        Offset.LOCAL_PLAYER_CONTROLLER = results["LocalPlayerController"] - module_base
        Offset.MATRIX = results["Matrix"] - module_base
        Offset.GLOBAL_VARS = results["GlobalVars"] - module_base
        Offset.VIEW_ANGLE = results["ViewAngles"] - module_base
        Offset.LOCAL_PLAYER_PAWN = results["LocalPlayerPawn"] - module_base
        Offset.FORCE_JUMP = results["ForceJump"] - module_base
        return True

    # 部分成功时也把能用的写进去，方便诊断/兜底
    for name, key in (
        ("EntityList", "ENTITY_LIST"),
        ("LocalPlayerController", "LOCAL_PLAYER_CONTROLLER"),
        ("Matrix", "MATRIX"),
        ("GlobalVars", "GLOBAL_VARS"),
        ("ViewAngles", "VIEW_ANGLE"),
        ("LocalPlayerPawn", "LOCAL_PLAYER_PAWN"),
        ("ForceJump", "FORCE_JUMP"),
    ):
        value = results[name]
        if value:
            setattr(Offset, key, value - module_base)
    return False


# --------------------------------------------------------------------------- 静态兜底
#
# 来自 cs2-dumper 的 output/offsets.hpp（build 14201）。这些是"全局变量的 RVA"，
# 只有当客户端版本与 dump 一致时才成立；用之前一定要先 validate 一下。

STATIC_OFFSETS: dict[str, int] = {
    "EntityList": 0x27145B0,  # dwEntityList
    "Matrix": 0x25643D0,  # dwViewMatrix（矩阵数据本身，不是指针）
    "ViewAngles": 0,  # dwViewAngles 语义与特征码版不同，暂不使用
    "LocalPlayerController": 0x2536300,  # dwLocalPlayerController
    "LocalPlayerPawn": 0x255EAB8,  # dwLocalPlayerPawn
    "ForceJump": 0,  # 这份 dump 没有 dwForceJump
    "GlobalVars": 0x222AAD0,  # dwGlobalVars
}

# 这些 RVA 指向的是"指针"（存着某个对象的地址），可以做有效性检查
POINTER_OFFSETS = ("EntityList", "LocalPlayerController", "LocalPlayerPawn", "GlobalVars")


def apply_static_offsets() -> None:
    """把 dump 里的静态 RVA 直接灌进 Offset。"""
    Offset.ENTITY_LIST = STATIC_OFFSETS["EntityList"]
    Offset.MATRIX = STATIC_OFFSETS["Matrix"]
    Offset.VIEW_ANGLE = STATIC_OFFSETS["ViewAngles"]
    Offset.LOCAL_PLAYER_CONTROLLER = STATIC_OFFSETS["LocalPlayerController"]
    Offset.LOCAL_PLAYER_PAWN = STATIC_OFFSETS["LocalPlayerPawn"]
    Offset.FORCE_JUMP = STATIC_OFFSETS["ForceJump"]
    Offset.GLOBAL_VARS = STATIC_OFFSETS["GlobalVars"]


def plausible_pointer(value: int | None) -> bool:
    """判断读出来的值像不像一个用户态指针。"""
    return value is not None and 0x10000 <= value < 0x7FFF_FFFF_FFFF


def check_static_offsets(manager, module_name: str = "client.dll") -> dict[str, tuple[int, bool]]:
    """读 client.dll + RVA 处的值，判断静态偏移是否还有效。

    返回 {名字: (读到的值, 是否可用)}。Matrix 这类数据地址无法用指针判断，直接给 True。
    """
    module_base = manager.get_module_handle(module_name)
    result: dict[str, tuple[int, bool]] = {}
    for name, rva in STATIC_OFFSETS.items():
        if rva == 0:
            result[name] = (0, False)
        elif name not in POINTER_OFFSETS:
            result[name] = (0, True)
        else:
            value = manager.read_u64(module_base + rva)
            result[name] = (value or 0, plausible_pointer(value))
    return result


def static_offsets_usable(manager, module_name: str = "client.dll") -> bool:
    """只要求"读位置"必需的三个偏移有效即可。"""
    checks = check_static_offsets(manager, module_name)
    required = ("EntityList", "LocalPlayerController", "LocalPlayerPawn")
    return all(checks.get(name, (0, False))[1] for name in required)
