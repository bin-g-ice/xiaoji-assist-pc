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


_UA = "xiaoji-release/1.0"


def _https_ctx():
    """GitHub 走本机加速器（Steam++ 之类）时是本地反代，根证书不在 certifi 里，
    只能放宽证书校验；更新包的完整性由 sha256 兜底，不依赖 TLS。"""
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _https_request(method, url, token, payload=None, file_path=None, timeout=1800):
    """流式 HTTPS 请求；返回 (status, body_bytes)。file_path 存在时按文件流上传。"""
    import http.client
    import urllib.parse
    u = urllib.parse.urlsplit(url)
    path = u.path or "/"
    if u.query:
        path += "?" + u.query
    conn = http.client.HTTPSConnection(u.hostname, u.port or 443,
                                       context=_https_ctx(), timeout=timeout)
    headers = {"Authorization": "token " + token, "User-Agent": _UA,
               "Accept": "application/vnd.github+json"}
    body = None
    if file_path:
        size = os.path.getsize(file_path)
        headers["Content-Type"] = "application/zip"
        headers["Content-Length"] = str(size)
    elif payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
        headers["Content-Length"] = str(len(body))
    try:
        conn.putrequest(method, path, skip_accept_encoding=True)
        for k, v in headers.items():
            conn.putheader(k, v)
        conn.endheaders()
        if file_path:
            sent = 0
            with open(file_path, "rb") as f:
                while True:
                    blk = f.read(1024 * 1024)
                    if not blk:
                        break
                    conn.send(blk)
                    sent += len(blk)
                    if sent % (20 * 1024 * 1024) < 1024 * 1024:
                        print("        ...已上传 %.0f MB / %.0f MB"
                              % (sent / 1048576.0, size / 1048576.0))
        elif body:
            conn.send(body)
        r = conn.getresponse()
        data = r.read()
        return r.status, data
    finally:
        try:
            conn.close()
        except Exception:
            pass


def cmd_upload_github(upload_files, version, notes, token, owner, repo):
    tag = "v" + version
    api = "https://api.github.com/repos/%s/%s" % (owner, repo)
    # 已存在同名 tag 的 release → 复用，避免重复失败
    rel = {}
    st, data = _https_request("GET", api + "/releases/tags/" + tag, token, timeout=30)
    if st == 200:
        rel = json.loads(data.decode("utf-8", "replace"))
        print("[release] 复用已存在的 %s id=%s" % (tag, rel.get("id")))
    else:
        st, data = _https_request("POST", api + "/releases", token, payload={
            "tag_name": tag, "name": tag, "body": notes,
            "target_commitish": "main", "draft": False, "prerelease": False})
        if st not in (200, 201):
            raise SystemExit("建发行版失败 HTTP %s：%s"
                             % (st, data.decode("utf-8", "replace")[:300]))
        rel = json.loads(data.decode("utf-8", "replace"))
        print("[release] 已建 %s id=%s" % (tag, rel.get("id")))
    rid = rel.get("id")
    existing = {a.get("name"): a.get("id") for a in (rel.get("assets") or [])}
    for fname, fpath in upload_files:
        if fname in existing:
            print("[release] 附件 %s 已存在（%.1f MB），跳过"
                  % (fname, os.path.getsize(fpath) / 1048576.0))
            continue
        import urllib.parse
        url = ("https://uploads.github.com/repos/%s/%s/releases/%s/assets?name=%s"
               % (owner, repo, rid, urllib.parse.quote(fname)))
        print("[release] 上传 %s（%.1f MB）…" % (fname, os.path.getsize(fpath) / 1048576.0))
        st, data = _https_request("POST", url, token, file_path=fpath)
        if st in (200, 201):
            d = json.loads(data.decode("utf-8", "replace"))
            print("[release] ✓ %s → %s" % (fname, d.get("browser_download_url")))
        else:
            print("[release] ✗ %s HTTP %s：%s"
                  % (fname, st, data.decode("utf-8", "replace")[:300]))


def cmd_upload_gitee(upload_files, version, notes):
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


def cmd_upload(upload_files, version, notes):
    """按 res/update.json 的 provider 选上传通道。"""
    with open(os.path.join(ROOT, "res", "update.json"), "r", encoding="utf-8") as f:
        cfg = json.load(f)
    prov = (cfg.get("provider") or "github").lower()
    if prov == "github":
        token = (os.environ.get("GITHUB_TOKEN") or "").strip()
        if not token:
            raise SystemExit("没有 GITHUB_TOKEN 环境变量，无法上传")
        owner, repo = cfg.get("owner"), cfg.get("repo")
        if not owner or not repo:
            raise SystemExit("res/update.json 里缺 owner/repo")
        cmd_upload_github(upload_files, version, notes, token, owner, repo)
    else:
        cmd_upload_gitee(upload_files, version, notes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default="")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--upload", action="store_true")
    ap.add_argument("--notes", default="")
    ap.add_argument("--split", type=float, default=0,
                    help="单文件上限 MB；0=按更新源自动（GitHub 1900 / Gitee 95）")
    a = ap.parse_args()

    with open(os.path.join(ROOT, "res", "update.json"), "r", encoding="utf-8") as f:
        _cfg = json.load(f)
    _prov = (_cfg.get("provider") or "github").lower()
    if a.split <= 0:
        a.split = 1900.0 if _prov == "github" else 95.0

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
  A. 网页：打开 %s → 发行版 → 新建发行版，标签填 v%s，
     把上面列出的附件逐个传上去（%s）
  B. 命令行：
       set GITHUB_TOKEN=<你的令牌>
       .venv\\Scripts\\python.exe tools\\make_release.py --dist "%s" --upload
  然后：git tag v%s && git push origin v%s
""" % (_cfg.get("homepage") or "https://github.com/%s/%s"
       % (_cfg.get("owner"), _cfg.get("repo")),
       ver, "、".join(p[0] for p in parts), dist, ver, ver))


if __name__ == "__main__":
    main()
