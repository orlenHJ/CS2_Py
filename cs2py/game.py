"""游戏地址表（对应 C++ 工程的 Game.h / Game.cpp）。"""

from __future__ import annotations

from .offsets import Offset


class CGame:
    def __init__(self) -> None:
        self.client_dll = 0  # client.dll 基址
        self.entity_list = 0  # client.dll + dwEntityList
        self.matrix = 0  # 视图矩阵地址
        self.view_angle = 0  # 写入视角用的地址
        self.local_controller = 0  # 局部控制器的指针地址
        self.local_pawn = 0  # 局部 pawn 的指针地址
        self.force_jump = 0  # 强制跳跃
        self.global_vars = 0  # dwGlobalVars
        self.entity_list_entry = 0  # 实体列表第 0 块（读出来的指针）

    def init_address(self) -> bool:
        """等价 CGame::InitAddress()。"""
        from .process import ProcessMgr

        self.client_dll = ProcessMgr.get_module_handle("client.dll")
        if self.client_dll == 0:
            return False

        self.entity_list = self.client_dll + Offset.ENTITY_LIST
        self.matrix = self.client_dll + Offset.MATRIX
        self.view_angle = self.client_dll + Offset.VIEW_ANGLE
        self.local_controller = self.client_dll + Offset.LOCAL_PLAYER_CONTROLLER
        self.local_pawn = self.client_dll + Offset.LOCAL_PLAYER_PAWN
        self.force_jump = self.client_dll + Offset.FORCE_JUMP
        self.global_vars = self.client_dll + Offset.GLOBAL_VARS
        return True

    def update_entity_list_entry(self) -> bool:
        """等价 CGame::UpdateEntityListEntry()：entityList -> [0] -> +0x10。"""
        from .process import ProcessMgr

        entry = ProcessMgr.read_u64(self.entity_list)
        if not entry:
            return False
        entry = ProcessMgr.read_u64(entry + 0x10)
        if not entry:
            return False
        self.entity_list_entry = entry
        return True


# 与 C++ 一样提供全局单例
gGame = CGame()
