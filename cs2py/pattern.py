"""特征码解析与匹配（纯 Python，可在 Linux/WSL 上单独测试）。

对应 C++ 工程：Utils/MemorySearch.cpp
  - GetSignatureArray  -> parse()
  - GetNextArray / SearchMemoryBlock -> find_all()
差别：C++ 用的是简化 KMP 跳跃表，这里用"最长连续片段做锚点 + bytes.find"，
      在 Python 里快得多（匹配主体走 C 实现），语义与 C++ 一致（支持 ?? 通配）。
"""

from __future__ import annotations

from dataclasses import dataclass

WILDCARD = -1


@dataclass(frozen=True)
class Pattern:
    tokens: tuple[int, ...]  # 每个字节 0..255，通配符为 WILDCARD
    chunks: tuple[tuple[int, bytes], ...]  # (相对偏移, 连续固定字节)；按长度降序

    def __len__(self) -> int:
        return len(self.tokens)

    @property
    def anchor(self) -> tuple[int, bytes]:
        return self.chunks[0]


def parse(signature: str) -> Pattern:
    """把 "48 8B 0D ?? ?? ?? ?? E9" 解析成 Pattern。

    同时兼容 C++ 那种先删空格再两两取字节的写法。
    """
    raw = signature.replace(" ", "").replace("\t", "").strip()
    if not raw:
        raise ValueError("空特征码")
    if len(raw) % 2:
        raise ValueError(f"特征码长度不是偶数: {signature!r}")

    tokens: list[int] = []
    for i in range(0, len(raw), 2):
        pair = raw[i : i + 2]
        if pair in ("??", "**"):
            tokens.append(WILDCARD)
        elif "?" in pair or "*" in pair:
            raise ValueError(f"通配符必须成对出现（用 ?? 表示）: {pair!r}")
        else:
            tokens.append(int(pair, 16))

    chunks: list[tuple[int, bytes]] = []
    start = None
    for index, token in enumerate(tokens):
        if token == WILDCARD:
            if start is not None:
                chunks.append((start, bytes(tokens[start:index])))
                start = None
        elif start is None:
            start = index
    if start is not None:
        chunks.append((start, bytes(tokens[start:])))

    if not chunks:  # 全是通配符
        raise ValueError("特征码不能全是通配符")

    chunks.sort(key=lambda c: len(c[1]), reverse=True)
    return Pattern(tokens=tuple(tokens), chunks=tuple(chunks))


def find_all(buffer: bytes, pattern: Pattern):
    """在 buffer 里找出所有匹配的起始偏移（允许重叠）。"""
    offset, anchor = pattern.anchor
    view = memoryview(buffer)
    size = len(buffer)
    anchor_len = len(anchor)
    limit = size - len(pattern) + 1

    pos = 0
    while pos < limit:
        index = buffer.find(anchor, pos, size)
        if index < 0:
            return
        base = index - offset
        if 0 <= base <= limit - 1:
            if all(
                view[base + off : base + off + len(blob)] == blob
                for off, blob in pattern.chunks
                if blob is not anchor
            ):
                yield base
        pos = index + 1


def find_first(buffer: bytes, pattern: Pattern) -> int | None:
    for index in find_all(buffer, pattern):
        return index
    return None
