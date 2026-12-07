# -*- coding: utf-8 -*-
"""发版：打包目录 → 更新用整包 zip → version.json（sha256 / 大小）→ 上传 Release。

用法（在仓库根目录）：
    .venv\\Scripts\\python.exe tools\\make_release.py                 # 打 zip（用最新 dist_*）
    .venv\\Scripts\\python.exe tools\\make_release.py --dist <目录>    # 指定已打包目录
    .venv\\Scripts\\python.exe tools\\make_release.py --build          # 先 PyInstaller 再打 zip
    .venv\\Scripts\\python.exe tools\\make_release.py --upload        # 上传到 Gitee 发行版
                                                                     # 需要环境变量 GITEE_TOKEN

产出的 zip 根目录就是「小鸡辅助.exe + _internal」，更新器直接覆盖安装目录。
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = "小鸡辅助.exe"


def read_version():
    path = os.path.join(ROOT, "app", "version.py")
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)', src)
    if not m:
        raise SystemExit("app/version.py 里找不到 APP_VERSION")
    return m.group(1)


def newest_dist():
    cands = [d for d in glob.glob(os.path.join(ROOT, "..", "..", "..", "*", "dist_*", "*"))
             if os.path.isdir(d)]
    cands += [d for d in glob.glob(os.path.join(ROOT, "dist_*", "*")) if os.path.isdir(d)]
    cands += [d for d in glob.glob(os.path.join(ROOT, "dist", "*")) if os.path.isdir(d)]
    cands = [d for d in cands if os.path.exists(os.path.join(d, EXE))]
    if not cands:
        raise SystemExit("找不到打包目录（含 %s），请先 build 或用 --dist 指定" % EXE)
    return max(cands, key=os.path.getmtime)


def build():
    pyi = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
    if not os.path.exists(pyi):
        pyi = sys.executable
    out = os.path.join(ROOT, "release", "out", "build")
    print("[build] PyInstaller → %s" % out)
    subprocess.check_call([pyi, "-m", "PyInstaller", "--noconfirm",
                           "--distpath", out, "--workpath",
                           os.path.join(ROOT, "build"), "小鸡辅助.spec"], cwd=ROOT)
    return os.path.join(out, "小鸡辅助")


def make_zip(dist_dir, version):
    out_dir = os.path.join(ROOT, "release", "out")
    os.makedirs(out_dir, exist_ok=True)
    name = "xiaoji_v%s_win64.zip" % version
    dst = os.path.join(out_dir, name)
    if os.path.exists(dst):
        os.remove(dst)
    print("[zip] %s → %s" % (dist_dir, dst))
    n = 0
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for base, dirs, files in os.walk(dist_dir):
            for fn in files:
                p = os.path.join(base, fn)
                arc = os.path.relpath(p, dist_dir)
                z.write(p, arc)
                n += 1
    print("[zip] %d 个文件，%.1f MB" % (n, os.path.getsize(dst) / 1048576.0))
    return dst, name


def split_file(path, limit_mb):
    """切成 path.001/.002…（Gitee 社区版单附件 100MB）；返回 [(名字, 路径, 大小, sha256)]。

    不超限就原样返回一份，不切包。切完删掉整包，避免误传 160MB 那个。
    """
    limit = int(limit_mb * 1024 * 1024)
    if os.path.getsize(path) <= limit:
        return [(os.path.basename(path), path, os.path.getsize(path), sha256(path))]
    parts = []
    idx = 1
    with open(path, "rb") as f:
        while True:
            blk = f.read(limit)
            if not blk:
                break
            p = path + (".%03d" % idx)
            with open(p, "wb") as o:
                o.write(blk)
            parts.append((os.path.basename(p), p, len(blk), sha256(p)))
            idx += 1
    os.remove(path)
    print("[split] %d 段（每段 %.1f MB）" % (len(parts), limit / 1048576.0))
    return parts


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(blk)
    return h.hexdigest()


def cmd_upload(upload_files, version, notes):
    """Gitee：建发行版 + 逐个上传附件。需要 GITEE_TOKEN；owner/repo 读 res/update.json。

    附件可以是切好的 .001/.002 分卷（Gitee 单附件 100MB 上限）。
    """
    import urllib.request

    token = os.environ.get("GITEE_TOKEN", "").strip()
    with open(os.path.join(ROOT, "res", "update.json"), "r", encoding="utf-8") as f:
        cfg = json.load(f)
    owner, repo = cfg.get("owner"), cfg.get("repo")
    if not token:
        raise SystemExit("没有 GITEE_TOKEN 环境变量，无法上传")
    if not owner or not repo:
        raise SystemExit("res/update.json 里缺 owner/repo")
    api = "https://gitee.com/api/v5/repos/%s/%s" % (owner, repo)
    tag = "v" + version
    body = json.dumps({"access_token": token, "tag_name": tag,
                       "name": tag, "body": notes,
                       "target_commitish": "master"}, ensure_ascii=False).encode()
    try:
        rel = json.loads(urllib.request.urlopen(
            urllib.request.Request(api + "/releases", data=body,
                                   headers={"Content-Type": "application/json"}),
            timeout=30).read().decode())
    except Exception as e:
        raise SystemExit("建发行版失败（同一个 tag 已存在？）：%s" % e)
    rid = rel.get("id")
    print("[release] 已建 %s id=%s" % (tag, rid))
    for fname, fpath in upload_files:
        boundary = "----xjupdate%d" % int(hashlib.md5(fname.encode()).hexdigest()[:6], 16)
        with open(fpath, "rb") as f:
            data = f.read()
        body_parts = [
            ("--%s\r\nContent-Disposition: form-data; name=\"access_token\"\r\n\r\n%s\r\n"
             % (boundary, token)).encode(),
            ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
             "Content-Type: application/octet-stream\r\n\r\n"
             % (boundary, fname)).encode() + data + b"\r\n",
            ("--%s--\r\n" % boundary).encode(),
        ]
        req = urllib.request.Request(api + "/releases/%s/attach_files" % rid,
                                     data=b"".join(body_parts),
                                     headers={"Content-Type":
                                              "multipart/form-data; boundary=%s" % boundary})
        try:
            urllib.request.urlopen(req, timeout=900).read()
            print("[release] 附件 %s 上传完成" % fname)
        except Exception as e:
            print("[release] 附件 %s 上传失败：%s" % (fname, e))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default="")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--upload", action="store_true")
    ap.add_argument("--notes", default="")
    ap.add_argument("--split", type=float, default=95.0,
                    help="单文件上限 MB（Gitee 社区版附件 100MB，留余量）")
    a = ap.parse_args()

    ver = read_version()
    dist = build() if a.build else (a.dist or newest_dist())
    if not os.path.exists(os.path.join(dist, EXE)):
        raise SystemExit("%s 里没有 %s，不是有效打包目录" % (dist, EXE))
    zip_path, name = make_zip(dist, ver)
    digest = sha256(zip_path)
    size = os.path.getsize(zip_path)
    parts = split_file(zip_path, a.split)

    out_dir = os.path.dirname(zip_path)
    info = {
        "version": "v" + ver,
        "tag": "v" + ver,
        "file": parts[0][0] if len(parts) == 1 else name,
        "size": size,
        "sha256": digest,
        "parts": [{"name": p[0], "size": p[2], "sha256": p[3]} for p in parts],
        "url": "",        # 上传后由 release 附件地址填充（更新器自动从 API 取，可不填）
        "notes": a.notes or ("小鸡辅助 v%s" % ver),
    }
    with open(os.path.join(out_dir, "version.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    print("\n[ok] %s (%.1f MB)\n     sha256=%s" % (name, size / 1048576.0, digest))
    for p in parts:
        print("     分卷 %s  %.1f MB" % (p[0], p[2] / 1048576.0))
    print("     version.json 已写入 %s" % out_dir)

    if a.upload:
        cmd_upload([(p[0], p[1]) for p in parts], ver, info["notes"])
    else:
        print("""
下一步（二选一）：
  A. 网页：打开仓库 → 发行版 → 新建发行版，标签填 v%s，
     把上面列出的附件逐个传上去（%s）
  B. 命令行：
       set GITEE_TOKEN=<你的私人令牌>
       .venv\\Scripts\\python.exe tools\\make_release.py --dist "%s" --upload
  然后：git tag v%s && git push origin v%s
""" % (ver, "、".join(p[0] for p in parts), dist, ver, ver))


if __name__ == "__main__":
    main()
