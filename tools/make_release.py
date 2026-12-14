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


# ---------------------------------------------------------------- 增量（delta）
def scan_tree(root):
    """目录 → {相对路径(posix): {size, sha256}}"""
    out = {}
    for base, dirs, files in os.walk(root):
        for fn in files:
            p = os.path.join(base, fn)
            rel = os.path.relpath(p, root).replace("\\", "/")
            out[rel] = {"size": os.path.getsize(p), "sha256": sha256(p)}
    return out


def make_delta(dist_dir, base_dir, version, base_version, out_dir):
    """相对 base_dir 生成三件套：changed.zip / exe.bsdiff / manifest.json。

    返回 (files_to_upload, manifest)。base 不存在时返回 ([], None)。
    """
    if not base_dir or not os.path.isdir(base_dir):
        print("[delta] 没给 --base，跳过增量（只能全量更新）")
        return [], None
    new = scan_tree(dist_dir)
    old = scan_tree(base_dir)
    exe_rel = EXE
    if exe_rel not in new or exe_rel not in old:
        print("[delta] 新旧目录里都缺 %s，跳过增量" % EXE)
        return [], None

    changed = []
    for rel, info in new.items():
        if rel == exe_rel:
            continue
        if old.get(rel, {}).get("sha256") != info["sha256"]:
            changed.append(rel)
    dropped = [rel for rel in old if rel not in new]

    # 1) 变化的非 exe 文件打成一个 delta zip（路径保持相对）
    delta_name = "delta_v%s_from_v%s.zip" % (version, base_version)
    delta_path = os.path.join(out_dir, delta_name)
    if os.path.exists(delta_path):
        os.remove(delta_path)
    with zipfile.ZipFile(delta_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in changed:
            z.write(os.path.join(dist_dir, rel.replace("/", os.sep)), rel)
    print("[delta] 变化文件 %d 个 → %s（%.2f MB）"
          % (len(changed), delta_name, os.path.getsize(delta_path) / 1048576.0))

    # 2) exe 二进制差分（bsdiff4 只在发布端用；客户端是纯 Python bspatch）
    patch_name = "patch_v%s_from_v%s_exe.bsdiff" % (version, base_version)
    patch_path = os.path.join(out_dir, patch_name)
    if os.path.exists(patch_path):
        os.remove(patch_path)
    try:
        import bsdiff4
    except ImportError:
        print("[delta] 没装 bsdiff4，跳过 exe 补丁（只能全量）：pip install bsdiff4")
        patch_name = ""
        patch_path = ""
    else:
        op = os.path.join(base_dir, EXE)
        np_ = os.path.join(dist_dir, EXE)
        print("[delta] 生成 exe 补丁（%.1f MB → %.1f MB）…"
              % (os.path.getsize(op) / 1048576.0, os.path.getsize(np_) / 1048576.0))
        with open(op, "rb") as f:
            oldb = f.read()
        with open(np_, "rb") as f:
            newb = f.read()
        patch = bsdiff4.diff(oldb, newb)
        with open(patch_path, "wb") as f:
            f.write(patch)
        print("[delta] exe 补丁 %.2f MB" % (len(patch) / 1048576.0))

    manifest = {
        "version": "v" + version,
        "from_version": "v" + base_version,
        "exe": {
            "path": exe_rel,
            "size": new[exe_rel]["size"],
            "sha256": new[exe_rel]["sha256"],
            "base_sha256": old[exe_rel]["sha256"],
            "patch": patch_name,
            "patch_size": os.path.getsize(patch_path) if patch_path else 0,
            "patch_sha256": sha256(patch_path) if patch_path else "",
            "delta": delta_name,
            "delta_size": os.path.getsize(delta_path),
            "delta_sha256": sha256(delta_path),
            "changed": changed,
            "dropped": dropped,
        },
        "total_files": len(new),
    }
    man_name = "manifest_v%s.json" % version
    man_path = os.path.join(out_dir, man_name)
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, separators=(",", ":"))

    total = (os.path.getsize(patch_path) if patch_path else 0) + \
        os.path.getsize(delta_path) + os.path.getsize(man_path)
    print("[delta] 增量总下载约 %.2f MB（含 manifest %.0f KB）"
          % (total / 1048576.0, os.path.getsize(man_path) / 1024.0))
    ups = [(delta_name, delta_path), (man_name, man_path)]
    if patch_name:
        ups.append((patch_name, patch_path))
    return ups, manifest


def make_core_zip(dist_dir, delta_files, manifest, version, out_dir):
    """CDN 专用精简全量包：exe + 本版相对基线变化的文件，控制 < 20MB。

    jsDelivr 单文件上限 20MB，170MB 完整包放不上去。哈希不匹配（exe 被改过）
    的设备无法用 bsdiff 补丁，必须下一份新 exe；这个精简包只给那些设备用，
    正常设备仍走 0.5MB 增量。文件名与 Release 全量包一致，便于 CDN 映射。
    """
    name = "xiaoji_v%s_win64.zip" % version
    dst = os.path.join(out_dir, "cdn", name)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):
        os.remove(dst)
    changed = ((manifest or {}).get("exe") or {}).get("changed") or []
    n = 0
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.write(os.path.join(dist_dir, EXE), EXE)
        n += 1
        for rel in changed:
            p = os.path.join(dist_dir, rel.replace("/", os.sep))
            if os.path.exists(p):
                z.write(p, rel.replace(os.sep, "/"))
                n += 1
    size = os.path.getsize(dst)
    print("[cdn] 精简全量包 %s（%d 文件，%.2f MB）" % (name, n, size / 1048576.0))
    if size > 19 * 1024 * 1024:
        print("[cdn] 警告：超过 19MB，jsDelivr 单文件上限 20MB，可能上传后无法加速")
    return name, dst, size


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


def cmd_sync_cdn(upload_files, version, token, cdn_repo, work_dir=None):
    """把精简包 + 增量三件套同步到 CDN 仓库并打 tag v<version>。

    用 git clone / commit / tag / push，token 只放在进程参数里不落盘。
    jsDelivr 通过 @tag 取文件，tag 必须和 GitHub Release 的 tag 一致。
    """
    import tempfile
    tmp = work_dir or os.path.join(tempfile.gettempdir(), "xiaoji_cdn_sync")
    url = "https://%s@github.com/%s.git" % (token, cdn_repo)
    tag = "v" + version

    if os.path.isdir(os.path.join(tmp, ".git")):
        subprocess.check_call(["git", "fetch", "origin"], cwd=tmp,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.check_call(["git", "reset", "--hard", "origin/main"], cwd=tmp,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        shutil.rmtree(tmp, ignore_errors=True)
        subprocess.check_call(["git", "clone", url, tmp],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # 清掉仓库里旧版本的包，只保留 README 和本版本文件
    for fn in os.listdir(tmp):
        if fn.startswith("."):
            continue
        if fn.lower() == "readme.md":
            continue
        p = os.path.join(tmp, fn)
        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)

    for fname, fpath in upload_files:
        shutil.copy2(fpath, os.path.join(tmp, fname))
        print("[cdn]   %s（%.2f MB）" % (fname, os.path.getsize(fpath) / 1048576.0))

    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = env["GIT_COMMITTER_NAME"] = "bin-g-ice"
    env["GIT_AUTHOR_EMAIL"] = env["GIT_COMMITTER_EMAIL"] = "bin-g-ice@users.noreply.github.com"
    subprocess.check_call(["git", "add", "-A"], cwd=tmp, env=env)
    # 没有变化时 commit 会返回非零，忽略
    subprocess.call(["git", "commit", "-m", "CDN assets for " + tag], cwd=tmp, env=env,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.check_call(["git", "tag", "-f", tag], cwd=tmp, env=env)
    subprocess.check_call(["git", "push", "-f", "origin", "main"], cwd=tmp, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.check_call(["git", "push", "-f", "origin", tag], cwd=tmp, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("[cdn] ✓ 已同步 %s → %s@%s" % (tag, cdn_repo, tag))
    return True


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
    ap.add_argument("--base", default="",
                    help="上一版本的打包目录（生成增量补丁用，如 D:/.../dist_1260/小鸡辅助）")
    ap.add_argument("--base-version", default="",
                    help="上一版本号（如 1.5.9）；不填则读 res/update.json 的 base_version")
    ap.add_argument("--with-full", action="store_true",
                    help="同时上传 169MB 完整全量包（_full.zip，仅手工兜底用，通常不需要）")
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
    print("\n[ok] 全量 %s (%.1f MB)\n     sha256=%s" % (name, size / 1048576.0, digest))

    # 增量三件套（manifest / delta.zip / exe.bsdiff）
    base_ver = a.base_version or str(_cfg.get("base_version") or "").lstrip("vV")
    delta_files, manifest = ([], None)
    if a.base:
        if not base_ver:
            raise SystemExit("用了 --base 就必须给 --base-version（上一版本号）")
        delta_files, manifest = make_delta(dist, a.base, ver, base_ver, out_dir)
    elif base_ver and _cfg.get("base_dir"):
        delta_files, manifest = make_delta(dist, _cfg["base_dir"], ver, base_ver, out_dir)

    # CDN 同步：精简全量包 + 增量三件套 → xiaoji-cdn 仓库 @v<version>，
    # jsDelivr 大站加速下载。只在配了 cdn_repo 且有增量基线时做。
    cdn_files = []
    core = None
    cdn_repo = str(_cfg.get("cdn_repo") or "").strip()
    if cdn_repo and delta_files:
        core_name, core_path, core_size = make_core_zip(
            dist, delta_files, manifest, ver, out_dir)
        cdn_files = [(core_name, core_path)] + delta_files
        core = (core_name, core_path)
        print("[cdn] 待同步 %d 个文件（%.2f MB）→ %s@v%s"
              % (len(cdn_files), sum(os.path.getsize(p) for _, p in cdn_files) / 1048576.0,
                 cdn_repo, ver))

    # Release 附件命名（关键，别改回去）：
    # 更新器用 asset_pattern「xiaoji_v*_win64.zip*」挑"全量"包。这个位置必须放
    # 精简包（exe+变化文件），否则哈希不符的老设备会判定不能增量、去下 169MB
    # 全量；而完整全量包改名 _full.zip，不匹配规则，只作手工兜底。
    # 同一文件名在 CDN 仓库也必须是同一份内容，否则 sha256 校验会失败。
    plain = [(p[0], p[1]) for p in parts]
    if core:
        if a.with_full:
            renamed = [(n.replace(".zip", "_full.zip") if n == name else n, p)
                       for n, p in plain]
            uploads = [core] + delta_files + renamed
        else:
            # 默认不传 169MB 完整包（上一次的 _full.zip 仍可手工兜底），
            # 只传精简包 + 增量三件套，省上传时间也省仓库体积。
            uploads = [core] + delta_files
            print("[rel] 跳过 169MB 完整包（加 --with-full 才传）")
    else:
        uploads = plain + delta_files

    if a.upload:
        cmd_upload(uploads, ver, info["notes"])
        if cdn_files:
            token = (os.environ.get("GITHUB_TOKEN") or "").strip()
            if not token:
                print("[cdn] 无 GITHUB_TOKEN，跳过 CDN 同步")
            else:
                try:
                    cmd_sync_cdn(cdn_files, ver, token, cdn_repo)
                except Exception as e:
                    print("[cdn] 同步失败（不影响 Release）：%s" % e)
                    print("[cdn] 可用 API 兜底（git 协议 502 时）：")
                    print("      .venv\\Scripts\\python.exe tools\\cdn_api_push.py --tag v%s %s"
                          % (ver, " ".join('"%s"' % p for _, p in cdn_files)))
    else:
        print("""
下一步（二选一）：
  A. 网页：打开 %s → 发行版 → 新建发行版，标签填 v%s，
     把上面列出的附件逐个传上去（%s）
  B. 命令行：
       set GITHUB_TOKEN=<你的令牌>
       .venv\\Scripts\\python.exe tools\\make_release.py --dist "%s" --base "%s" --base-version %s --upload
  然后：git tag v%s && git push origin v%s

提示：下次发版记得带 --base（上一个已发布版本的 dist 目录），
      否则老用户只能下 %.0f MB 全量包。
""" % (_cfg.get("homepage") or "https://github.com/%s/%s"
       % (_cfg.get("owner"), _cfg.get("repo")),
       ver, "、".join(u[0] for u in uploads), dist,
       a.base or "<上一版dist>", base_ver or "<上一版号>",
       ver, ver, size / 1048576.0))


if __name__ == "__main__":
    main()
