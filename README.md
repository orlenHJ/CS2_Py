# CS2_Py —— CS2 外部读取器（Python 版）


只使用 Python 标准库（`ctypes`），**不需要 pip 安装任何东西**。

---

## 1. 快速开始

前提：
- Windows（WSL / Linux 读不到 `cs2.exe` 的内存）
- **以管理员身份运行**终端（`OpenProcess` 打不开受保护进程时会直接报错）
- 已启动 CS2 并进入地图

```bat
cd CS2_Py

python run.py                 :: 抓一次快照并打印所有人物位置
python run.py --watch 1.0     :: 每秒刷新
python run.py --json          :: JSON 输出（方便给别的程序吃）
python run.py --limit 16      :: 只遍历前 16 个实体
python run.py --process cs2.exe

python run.py --offsets auto      :: 默认：先扫特征码，失败则回退到 dump 静态偏移
python run.py --offsets scan      :: 只用特征码
python run.py --offsets static    :: 只用 dump 里的静态 RVA（跳过扫描，最快）

python tools\diag.py          :: 诊断：进程/版本/每个签名是否命中/静态偏移是否有效
python run.py --demo          :: 不需要游戏，用假数据看输出格式

python radar.py               :: ★ 雷达窗口：俯视看到所有人的位置
python radar.py --offsets static --topmost
python radar.py --team-only --range 5000

python esp.py                 :: ★ ESP 覆盖层：直接在游戏画面上画方框/骨骼/血量
python esp.py --demo          :: 不用游戏，先看 ESP 长什么样
python esp.py --offsets static --hz 60
```

也可以双击 `run.bat`（会自动请求管理员权限）。

输出示例：

```
[+] 已附加 cs2.exe  pid=12345  client.dll=0x7FF8A2C00000
[+] 偏移扫描完成，用时 1.83s
[+] 运行时偏移（特征码扫描结果，client.dll 相对偏移）:
    --EntityList             0x27145B0
    --Matrix                 0x25643D0
    ...

idx  name                 team   hp alive pos (x, y, z)                     dist  pawn
------------------------------------------------------------------------------------------------
  1* LocalPlayer          CT    100 yes     1234.5,  -890.2,  128.0          0.0  0x7FF6BBBB0001
  2  Bot_Alpha            T      87 yes     -450.0,  1620.0,  -96.0       2143.6  0x7FF6BBBB0BC1
------------------------------------------------------------------------------------------------
共 2 个实体（* = 本机玩家）
```

---

## 2. 目录结构 / 与 C++ 工程的对应关系

| C++ | Python | 说明 |
|---|---|---|
| `Utils/ProcessManager.hpp` | `cs2py/process.py` | 附加进程、`ReadProcessMemory` / `WriteProcessMemory`、模块枚举、指针链 `TraceAddress` |
| `Utils/MemorySearch.cpp` | `cs2py/pattern.py` + `cs2py/process.py:search_memory` | 特征码解析（支持 `??` 通配）与分块扫描 |
| `Offsets.h` / `Offsets.cpp` | `cs2py/offsets.py` | 静态结构体偏移 + 运行时 `SearchOffsets` / `UpdateOffsets` |
| `Game.h` / `Game.cpp` | `cs2py/game.py` | `client.dll` 基址 + 各地址表 |
| `Entity.h` / `Entity.cpp` | `cs2py/entity.py` | `PlayerController` / `PlayerPawn` / `CEntity`，实体列表遍历 |
| `Radar/Radar.cpp` | `cs2py/radar.py` + `radar.py` | 雷达几何（相对坐标/旋转/视锥）+ tkinter 窗口 |
| `View.hpp` | `cs2py/view.py` | 视图矩阵解析 + `WorldToScreen` |
| `Render.hpp` | `cs2py/esp.py` + `esp.py` | 方框/血量条/骨骼连线的几何 + 透明覆盖层 |
| `View.hpp` 里的 `Vec2/Vec3` | `cs2py/math3d.py` | 向量与距离 |
| `main.cpp` | `run.py` | 入口 |
| — | `tests/test_pattern.py` / `test_radar.py` / `test_view.py` | 纯逻辑单元测试（不需要游戏） |
| — | `tools/selftest.py` / `tools/diag.py` | Windows 实机自检与偏移诊断 |

平台相关的最底层 API 全部集中在 `cs2py/winapi.py`（ctypes 声明），
其余模块都是纯 Python 逻辑，方便单测。

---

## 3. 本阶段已实现的流程

与 C++ 版本一一对应的调用链：

1. `ProcessMgr.attach("cs2.exe")` —— Toolhelp32 拿 pid，`OpenProcess`，枚举全部模块
2. `offsets.update_offsets()` —— 在 `client.dll` 前 64MB 里搜 7 个特征码，
   命中地址 `+3` 处读出 RIP 相对位移，得到 `命中 + 位移 + 7`，再减去模块基址存成 RVA
   （`EntityList` / `LocalPlayerController` / `ViewMatrix` / `GlobalVars` / `ViewAngles` /
   `LocalPlayerPawn` / `ForceJump`）
3. `gGame.init_address()` —— RVA + `client.dll` 基址 = 绝对地址
4. `gGame.update_entity_list_entry()` —— `system = *(client.dll + dwEntityList)`，`entityListEntry = *(system + 0x10)`
5. `read_local_player()` —— `read64(dwLocalPlayerController)` / `read64(dwLocalPlayerPawn)`
6. `iter_controllers()` / `iter_entities()` —— 第 `i` 个实体 = `entityListEntry + 0x70 * i`；
   控制器 `m_hPlayerPawn` 句柄 → `chunk = *(system + 0x10 + 8 * ((h & 0x7FFF) >> 9))`
   → `pawn = *(chunk + 0x70 * (h & 0x1FF))`
7. 从 pawn 读位置：`C_BasePlayerPawn::m_vOldOrigin`(0x14A4) 等
8. 打印表格 / JSON，并算出每个人的"到本机玩家的距离"

静态偏移取自 dump `cs2-dumper-main/output/client_dll.hpp`（build 14201），
每个字段在 `cs2py/offsets.py` 里都标了来源类名。

### 本机实测校准（实测客户端 Steam buildid 26879581）

| 项目 | dump / 旧工程 | 本机实测 | 说明 |
|---|---|---|---|
| 实体列表步长 | 0x78 | **0x70** | `entityListEntry + 0x70*i`，`tools/diag.py` 探针确认 |
| chunk 指针数组 | `system + 0x10` | 一致 | `system = *(client.dll + dwEntityList)` |
| controller 血量 | `m_iHealth` 0x34C | **`m_iPawnHealth` 0x938** | 0x34C 在控制器上恒为 0 |
| 7 条特征码 | — | **大部分失效** | 只有 `Matrix` 巧合同值，所以用 `--offsets static` |
| `CSGlobalVarsBase` | 0x00/0x04/0x10 对 | 0x14 之后错位 | 只影响诊断输出，不影响位置读取 |

这些常量集中在 `cs2py/offsets.py` 的 `EntityList` 类里，换版本只改这一处。

---

## 3.5 雷达窗口（直观看到所有人的位置）

```bat
python radar.py                        :: 跟着本机朝向旋转，范围 3000 单位（≈57m）
python radar.py --offsets static        :: 跳过特征码扫描（启动快）
python radar.py --no-rotate            :: 北朝上（固定坐标系）
python radar.py --team-only            :: 只显示敌人
python radar.py --range 5000 --hz 30   :: 范围/刷新率
python radar.py --topmost              :: 窗口置顶
```

| 窗口内快捷键 | 作用 |
|---|---|
| `Esc` | 退出 |
| `R` | 切换「跟随朝向 / 北朝上」 |
| `T` | 切换「只看敌人」 |
| `+` / `-` / 滚轮 | 缩放范围 |
| `L` | 显示/隐藏名字与距离标签 |

画面含义：

- 屏幕正中心 = 本机玩家，绿色小箭头 = 本机视线；上方 = 本机前方（旋转模式）
- 淡绿色大三角 = 视锥（默认 90°）
- 蓝点 = CT，橙点 = T，队友 = 淡绿；**空心虚线**= 已死
- 每个点下面有血量条（>35% 绿 / 否则红），上方是名字，下方是水平距离（米）
- 点向外伸出的短线 = 该玩家的朝向
- 最下面一行 HUD：人数 / 模式 / 范围 / fps / 偏移来源

---

## 3.6 ESP 覆盖层（把方框/骨骼直接画到画面上）

```bat
python esp.py                          :: 附加 cs2.exe，覆盖在游戏客户区上
python esp.py --offsets static         :: 跳过特征码扫描
python esp.py --demo                   :: ★ 不需要游戏：假场景演示 ESP 效果
python esp.py --no-bones --team-only   :: 只要方框、只看敌人
python esp.py --hz 60 --limit 128
python esp.py --debug                  :: 打 HWND / exstyle / 异常堆栈（排查用）
python esp.py --no-click-through        :: 不设鼠标穿透（排查用）
```

> 游戏请用 **无边框窗口化**（`-fullscreen` 时透明覆盖层盖不上去）。

热键（全局轮询，不需要窗口焦点）：

| 热键 | 作用 |
|---|---|
| `F2` | 骨骼开/关 |
| `F3` | 名字+距离开/关 |
| `F4` | 血量条开/关 |
| `F5` | 只看敌人 |
| `F10` | 退出 |

画的东西：

- 2D 方框：优先用**骨骼**（头骨 + 左右脚踝）确定上下边界；读不到骨骼时退化成
  `GameSceneNode::m_vecAbsOrigin` 脚底 + 72 单位身高
- 左侧血量条（绿 > 50% → 黄 → 红）、上方名字 + 距离（米）
- 骨骼线：15 段（躯干 3 + 双臂各 3 + 双腿各 3），与 C++ 的 `BoneJointList` 一致
- 已死玩家：虚线框 + 灰色
- 队友淡绿、T 橙、CT 蓝
- 左上角 HUD：人数 / fps / 偏移来源 / 当前开关

实现要点：

- 透明部分靠 Windows 的 `wm_attributes("-transparentcolor")` 抠色（`#010203`）
- 鼠标穿透 / 不抢焦点：`WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`
- 每帧用 `GetClientRect + ClientToScreen` 把覆盖层对齐到游戏客户区（窗口移动/缩放会跟着走）
- 矩阵：`client.dll + dwViewMatrix` 读 64 字节（y 平台实测 `0x25643D0`）
- **不用 `mainloop()`**，而是 `while` + `root.update()` 自驱动：这样即使覆盖层窗口被系统/其他程序
  销毁，也能在检测到 `winfo_exists()` 为假时重新建窗继续画（日志会打印“窗口已失效...重建”）
- `-transparentcolor` 只设一次，`geometry`/`overrideredirect` 变更后会重新套用一次鼠标穿透样式
  （Tk 可能重建原生窗口，扩展样式会丢）

---

## 4. 验证情况

在没有运行 CS2 的情况下也能验证大部分东西：

```bat
:: 纯逻辑单测：特征码解析/匹配、RIP 相对地址计算、UpdateOffsets 全流程（用假内存镜像）
python -m unittest discover -s tests -v

:: 实机自检：任意活着的进程即可，验证 OpenProcess / RPM / 模块枚举 / 扫描器
python tools\selftest.py                    :: 默认 explorer.exe
python tools\selftest.py --process cs2.exe --scan-client   :: 直接验证 cs2 的偏移扫描
```

本次开发时在 Windows Python 3.12 上的实测结果：
- `unittest` 50 项全过（特征码 / 偏移 / 雷达几何 / 矩阵与 ESP 几何）
- `tools/selftest.py` 对 `explorer.exe` 全 PASS（能读到 PE 头、扫描器能找回原始地址）

### 偏移失效时怎么排查

如果 `python run.py` 报 `[ERROR] 偏移扫描失败`，跑：

```bat
python tools\diag.py
```

它会打印：
1. 进程 / `client.dll` 基址和大小 / `cs2.exe` 文件版本 / Steam buildid
2. 7 个特征码逐个结果（命中数、首个命中 RVA）；未命中时会"放宽成前 6 字节"再试，
   用来区分"签名过期"和"根本不是同一个模块"
3. dump 静态偏移（build 14201）指向的指针是否还像有效地址
4. GlobalVars 内容（maxclients / interval / curtime / mapname）—— 判断版本与是否在对局中
5. 实体列表粗测（64 个槽位的原始内容、本机 controller/pawn）
6. 结构体探针：用"本机 controller 指针"反推实体列表的 base/stride，并直接试读玩家

根据结果有两种修法：
- 只有特征码失效 → `python run.py --offsets static` 先跑起来；之后用 cs2-dumper 重新 dump
- 特征码和静态偏移都失效（客户端版本 ≠ build 14201）→ 需要重新 dump 并更新
  `cs2py/offsets.py` 里的 `STATIC_OFFSETS` / `Entity` / `Pawn`

---

## 5. 已知限制 / 下一步

- `cs2.exe` 未运行时 `run.py` 会直接报"找不到进程"，属正常。
- 上一次更新 dump 时发现 4 个字段已从 schema 移除，代码里仍未替换（详见 `cs2py/offsets.py` 注释）：
  `pClippingWeapon`、`aimPunchAngle`、`aimPunchCache`、`vecLastClipCameraPos`（现暂用
  `m_vecLastCameraSetupLocalOrigin`）。对应功能（武器名、RCS、可见性判断）等后续阶段一起改。
- 建议后续按这个顺序接着移植（每步都能独立验证）：
  1. 自瞄：`SetViewAngle` 写 `dwViewAngles`（这一版的 RVA 需要用新 dump 确认）
  2. 连跳（`ForceJump`）、扳机（`m_iIDEntIndex`）
  3. 武器名/护甲/装弹/可见性判断（`m_bSpottedByMask`，0x1EC4 已就位）

### 性能上还能做的优化

- `iter_entities(profile="radar")` 只读 4 个字段，ESP 用 `profile="esp"`（多读骨骼 960 字节）；
  还可以把同一个 pawn 的多个字段合并成一次 `ReadProcessMemory`（读 0x2200 字节再切片）。
- 实体地址缓存：controller/pawn 指针一变就重建，每帧只重读血量/坐标等易变字段。
- 把 `--hz` 降到 30 对 ESP 也够用；两个窗口的 HUD 都有 fps 可以直接看开销。
- 静态偏移模式（`--offsets static`）启动无需 41MB 特征码扫描，省 2~4 秒。
