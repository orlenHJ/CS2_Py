"""cs2py —— CS2 外部读取器（Python 版）的顶层包。

目录对应关系（C++ 工程 -> Python）：
    Utils/ProcessManager.hpp + Utils/MemorySearch.cpp -> cs2py/process.py, cs2py/pattern.py
    Offsets.h + Offsets.cpp                           -> cs2py/offsets.py
    Game.h + Game.cpp                                 -> cs2py/game.py
    Entity.h + Entity.cpp                             -> cs2py/entity.py
    main.cpp                                          -> run.py
"""

__version__ = "0.1.0"
