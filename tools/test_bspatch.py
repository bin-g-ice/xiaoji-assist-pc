# -*- coding: utf-8 -*-
"""bspatch 交叉验证：bsdiff4 生成补丁 → 纯 Python 应用 → 比对 sha256。"""
import bz2
import hashlib
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.core import bspatch as BP      # noqa: E402

A = r"D:/AI项目/2026-12-03-23-28-14/dist_1258/小鸡辅助/小鸡辅助.exe"
B = r"D:/AI项目/2026-12-03-23-28-14/dist_1260/小鸡辅助/小鸡辅助.exe"


def main():
    import bsdiff4
    a = open(A, "rb").read()
    b = open(B, "rb").read()
    t0 = time.time()
    patch = bsdiff4.diff(a, b)
    t1 = time.time()
    print("patch: %.2f MB  (diff %.1fs)" % (len(patch) / 1048576.0, t1 - t0))

    # 头部诊断：确认是标准 BSDIFF40 且三段长度自洽
    print("magic:", patch[:8])
    off = BP.offtin
    cl, dl, ns = off(patch[8:16]), off(patch[16:24]), off(patch[24:32])
    print("ctrl_len=%d diff_len=%d new_size=%d  total=%d vs %d"
          % (cl, dl, ns, 32 + cl + dl, len(patch)))
    ctrl = bz2.decompress(patch[32:32 + cl])
    diff = bz2.decompress(patch[32 + cl:32 + cl + dl])
    print("ctrl bytes=%d (三元的 %d 倍) diff bytes=%d new_size=%d"
          % (len(ctrl), len(ctrl) / 24.0, len(diff), ns))
    triples = [off(ctrl[i:i + 8]) for i in range(0, min(len(ctrl), 72), 8)]
    print("前 9 个整数:", triples)

    out = BP.bspatch(a, patch)
    t2 = time.time()
    ref = bsdiff4.patch(a, patch)
    print("pure-python bspatch: %.1fs  len=%d" % (t2 - t1, len(out)))
    print("sha 一致:", hashlib.sha256(out).hexdigest() == hashlib.sha256(b).hexdigest())
    print("bytes 一致:", out == b)
    print("与 bsdiff4.patch 一致:", out == ref)


if __name__ == "__main__":
    main()
