# -*- coding: utf-8 -*-
"""增量更新端到端自测（本地 HTTP 源，不碰 GitHub）。

    python tools/test_delta.py <旧dist目录> <新dist目录>

流程：生成 delta 三件套 → 本地起 http 服务 → 客户端下载补丁/增量包 →
bspatch 还原 exe → 校验 sha256 → 校验变化文件内容。
"""
import http.server
import json
import os
import shutil
import socketserver
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import make_release as MR            # noqa: E402
from app.core import updater         # noqa: E402


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else \
        r"D:/AI项目/2026-12-03-23-28-14/dist_1259/小鸡辅助"
    new = sys.argv[2] if len(sys.argv) > 2 else \
        r"D:/AI项目/2026-12-03-23-28-14/dist_1260/小鸡辅助"
    out = os.path.join(ROOT, "release", "delta_test")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out, exist_ok=True)

    ups, man = MR.make_delta(new, base, "9.9.9", "9.9.8", out)
    if man is None:
        raise SystemExit("make_delta 失败")
    ex = man["exe"]

    # 本地 http 服务
    os.chdir(out)
    handler = http.server.SimpleHTTPRequestHandler
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base_url = "http://127.0.0.1:%d/" % port
    print("[test] 服务 %s" % base_url)

    plan = {
        "mode": "delta", "man": man,
        "delta": {"name": ex["delta"], "url": base_url + ex["delta"],
                  "size": ex["delta_size"], "sha256": ex["delta_sha256"]},
        "patch": {"name": ex["patch"], "url": base_url + ex["patch"],
                  "size": ex["patch_size"], "sha256": ex["patch_sha256"]},
    }

    # 客户端下载（BASE_DIR 指向旧安装目录，补丁基于它的 exe）
    old_base = updater.paths.BASE_DIR
    updater.paths.BASE_DIR = base
    try:
        p, d = updater.download_delta(plan)
        print("[test] 下载 patch %.2f MB / delta %.2f MB"
              % (os.path.getsize(p) / 1048576.0, os.path.getsize(d) / 1048576.0))
        stage = updater.build_delta_stage(plan, p, d)
        print("[test] stage:", stage)
        got_exe = os.path.join(stage, updater.EXE_NAME)
        want = os.path.join(new, updater.EXE_NAME)
        import hashlib

        def sha(x):
            h = hashlib.sha256()
            with open(x, "rb") as f:
                for b in iter(lambda: f.read(1 << 20), b""):
                    h.update(b)
            return h.hexdigest()
        print("[test] exe 一致:", sha(got_exe) == sha(want))
        total = 0
        bad = 0
        for rel in ex["changed"]:
            src = os.path.join(new, rel.replace("/", os.sep))
            dst = os.path.join(stage, rel.replace("/", os.sep))
            total += 1
            if not os.path.exists(dst) or sha(dst) != sha(src):
                bad += 1
                print("   MISMATCH", rel)
        print("[test] 变化文件 %d 个，不一致 %d 个" % (total, bad))
        print("[test] 增量下载合计 %.2f MB（全量 zip 165.5 MB）"
              % ((os.path.getsize(p) + os.path.getsize(d) + len(json.dumps(man)))
                 / 1048576.0))
        ok = (sha(got_exe) == sha(want)) and bad == 0
        print("[test] 结果:", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        updater.paths.BASE_DIR = old_base
        httpd.shutdown()


if __name__ == "__main__":
    sys.exit(main())
