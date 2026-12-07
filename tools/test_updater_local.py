# -*- coding: utf-8 -*-
"""本地端到端自测：起一个临时 HTTP 更新源，跑 检查→分卷下载→拼接→解压校验。

不触碰真实安装目录（用临时目录当 BASE_DIR），不会覆盖任何东西。
    .venv\\Scripts\\python.exe tools\\test_updater_local.py
"""
import hashlib
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.core import updater  # noqa: E402


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    srv_dir = tempfile.mkdtemp(prefix="xj_upd_srv_")
    work = tempfile.mkdtemp(prefix="xj_upd_work_")

    # 1) 造一个「假发行包」
    pkg = os.path.join(work, "pkg")
    os.makedirs(os.path.join(pkg, "_internal", "res"), exist_ok=True)
    with open(os.path.join(pkg, "小鸡辅助.exe"), "wb") as f:
        f.write(b"MZ fake exe" * 2000)
    with open(os.path.join(pkg, "_internal", "res", "a.txt"), "w", encoding="utf-8") as f:
        f.write("hello update" * 500)

    zip_path = os.path.join(srv_dir, "小鸡辅助_v9.9.9_win64.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for base, _, files in os.walk(pkg):
            for fn in files:
                p = os.path.join(base, fn)
                z.write(p, os.path.relpath(p, pkg))

    # 2) 切成两段（模拟 Gitee 100MB 上限）
    full_sha = sha(zip_path)
    data = open(zip_path, "rb").read()
    half = max(1, len(data) // 2)
    parts = []
    for i, chunk in enumerate((data[:half], data[half:]), 1):
        name = os.path.basename(zip_path) + ".%03d" % i
        p = os.path.join(srv_dir, name)
        with open(p, "wb") as f:
            f.write(chunk)
        parts.append({"name": name, "size": len(chunk), "sha256": sha(p)})
    os.remove(zip_path)
    with open(os.path.join(srv_dir, "version.json"), "w", encoding="utf-8") as f:
        json.dump({"version": "v9.9.9", "size": len(data), "sha256": full_sha,
                   "parts": parts, "notes": "本地自测"}, f, ensure_ascii=False)

    # 3) 起 HTTP
    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=srv_dir, **kw)

        def log_message(self, *a):
            pass

    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base_url = "http://127.0.0.1:%d" % port
    print("[srv] %s  分卷 %d 个" % (base_url, len(parts)))

    # 4) 指向本地源 + 临时安装目录
    updater.load_config = lambda: {"provider": "http", "base_url": base_url, "timeout": 10}
    updater.paths = type("P", (), {"BASE_DIR": work, "RES_DIR": work})()

    r = updater.check()
    assert r["ok"], r
    assert r["has_new"], r
    assert r["latest"] == "v9.9.9", r
    assert len(r["parts"]) == 2, r
    print("[check] ok  has_new=%s latest=%s parts=%d size=%.1fKB"
          % (r["has_new"], r["latest"], len(r["parts"]), r["size"] / 1024.0))

    seen = []
    got = updater.download_to_temp(r, progress=lambda d, t: seen.append((d, t)))
    assert os.path.exists(got), got
    assert sha(got) == r["sha256"], "拼接后 sha 不一致"
    print("[dl]    ok  %s  sha 校验通过  进度回调 %d 次" % (os.path.basename(got), len(seen)))

    # 5) 解压校验（用临时目录当安装目录）
    inst = os.path.join(work, "install")
    os.makedirs(inst, exist_ok=True)
    open(os.path.join(inst, "小鸡辅助.exe"), "wb").write(b"old")
    stage = updater.stage_zip(got, inst)
    assert os.path.exists(os.path.join(stage, "小鸡辅助.exe"))
    assert os.path.exists(os.path.join(stage, "_internal", "res", "a.txt"))
    print("[stage] ok  %s" % stage)

    # 6) 坏包必须被拒
    bad = os.path.join(work, "bad.zip")
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("readme.txt", "no exe here")
    try:
        updater.stage_zip(bad, inst)
        raise AssertionError("坏包竟然通过了")
    except RuntimeError as e:
        print("[stage] ok  坏包已拒绝：%s" % e)

    # 7) sha 不符必须被拒
    ok, msg = updater.apply_update(got, base_dir=inst, expect_sha="00" * 32)
    assert not ok, msg
    print("[apply] ok  校验失败已拒绝：%s" % msg)

    httpd.shutdown()
    import shutil
    shutil.rmtree(srv_dir, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
    print("\n全部通过 ✔  （_update 残留一并清掉）")


if __name__ == "__main__":
    main()
