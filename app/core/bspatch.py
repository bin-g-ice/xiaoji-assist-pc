# -*- coding: utf-8 -*-
"""bspatch：纯标准库实现的 BSDIFF4 补丁应用（客户端零依赖）。

格式：b"BSDIFF40" + ctrl_len + diff_len + dst_len（三个 int64，小端符号-数值）
      + bz2(ctrl) + bz2(diff) + bz2(extra)

每个 ctrl 三元组是 (x, y, z)：
  x —— 从旧文件取 x 字节，加上 diff 段对应字节，得到目标 x 字节
  y —— 从 extra 段直接取 y 字节
  z —— 旧文件位置额外前进 z（可为负，等于旧文件里的内容「移动」了）
目标位置固定前进 x+y；旧文件位置前进 x+z。
（注意：这与 C 版 bspatch 的 (lenf, lenb, lenx) 语义不同，不能混用。）
"""
import bz2

MAGIC = b"BSDIFF40"


def offtin(buf):
    """bsdiff 的 int64：小端，最高位是符号位（不是补码）。"""
    y = buf[7] & 0x7F
    for i in range(6, -1, -1):
        y = y * 256 + buf[i]
    return -y if (buf[7] & 0x80) else y


def bspatch(old, patch):
    """old/patch 都是 bytes，返回新文件 bytes。"""
    if len(patch) < 32 or patch[:8] != MAGIC:
        raise ValueError("不是 BSDIFF40 补丁")
    ctrl_len = offtin(patch[8:16])
    diff_len = offtin(patch[16:24])
    dst_len = offtin(patch[24:32])
    if ctrl_len < 0 or diff_len < 0 or dst_len < 0:
        raise ValueError("补丁头损坏")
    pos = 32
    ctrl = bz2.decompress(patch[pos:pos + ctrl_len])
    pos += ctrl_len
    diff = bz2.decompress(patch[pos:pos + diff_len])
    pos += diff_len
    extra = bz2.decompress(patch[pos:])
    if len(ctrl) % 24:
        raise ValueError("ctrl 段长度不是 24 的整数倍")
    if dst_len != len(diff) + len(extra):
        raise ValueError("目标长度与 diff/extra 段不符（%d vs %d）"
                         % (dst_len, len(diff) + len(extra)))

    dst = bytearray(dst_len)
    src_len = len(old)
    srcpos = dstpos = dpos = epos = 0
    for cpos in range(0, len(ctrl), 24):
        x = offtin(ctrl[cpos:cpos + 8])
        y = offtin(ctrl[cpos + 8:cpos + 16])
        z = offtin(ctrl[cpos + 16:cpos + 24])
        if x < 0 or y < 0:
            raise ValueError("ctrl 段长度非法")
        if dpos + x > len(diff):
            raise ValueError("diff 段长度不足")
        for i in range(x):
            s = srcpos + i
            dst[dstpos + i] = (diff[dpos + i] + (old[s] if 0 <= s < src_len else 0)) & 0xFF
        dstpos += x
        dpos += x
        for i in range(y):
            dst[dstpos + i] = extra[epos + i]
        dstpos += y
        epos += y
        srcpos += x + z
    return bytes(dst)
