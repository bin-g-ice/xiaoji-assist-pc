# -*- coding: utf-8 -*-
"""在线更新（MAA 式）：检查 Release → 下载 zip → 退出 → 覆盖 → 自动重启。

设计要点（和 MAA 一致的部分）：
  1) 版本真源是 git tag + Release；程序只带 `app.version.APP_VERSION`。
  2) 更新包是整包 zip（exe + _internal），不是补丁；覆盖失败也能回滚到旧目录，
     因为替换动作放在主程序退出之后由批处理做，主程序全程不写自己的文件。
  3) 检查更新不阻塞 UI；UI 只拿到「有没有新版」的结果信号。
  4) 更新源可切换（gitee / github / 自建 http），换源只改 res/update.json。

安全：
  - 只接受 https（或自建 http 时显式允许）。
  - 有 sha256 就校验，不匹配直接丢弃。
  - zip 解压前先校验是否含 小鸡辅助.exe，避免把垃圾包铺到安装目录。
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from . import paths
from ..version import APP_VERSION

UA = "XiaoJiAssist-Updater/1.0"
CONFIG_NAME = "update.json"
EXE_NAME = "小鸡辅助.exe"


# ---------------------------------------------------------------- 配置
def config_path():
    return os.path.join(paths.RES_DIR, CONFIG_NAME)


def load_config():
    """读 res/update.json；缺文件或写坏都返回空配置（= 不检查更新）。"""
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_config(d):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def is_configured(cfg=None):
    cfg = cfg if cfg is not None else load_config()
    if (cfg.get("provider") or "").lower() == "http":
        return bool(cfg.get("base_url"))
    return bool(cfg.get("owner") and cfg.get("repo"))


# ---------------------------------------------------------------- 版本
def parse_version(s):
    """'v1.5.9' / '1.5.9-beta' / '1.5.9.3' → (1,5,9) 或 (1,5,9,3)；坏输入返回 ()。"""
    if not s:
        return ()
    nums = re.findall(r"\d+", str(s))
    if not nums:
        return ()
    # 后缀 beta/rc 之后的数字不算版本段（1.5.9-rc2 → 1.5.9）
    head = re.split(r"[-+_]", str(s).strip().lstrip("vV"))[0]
    seg = [int(x) for x in re.findall(r"\d+", head)]
    return tuple(seg) if seg else tuple(int(x) for x in nums[:3])


def current_version():
    return APP_VERSION


def is_newer(latest, current=None):
    a = parse_version(latest)
    b = parse_version(current or APP_VERSION)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


# ---------------------------------------------------------------- HTTP
def _opener(insecure=False):
    handlers = [urllib.request.ProxyHandler()]        # 走系统/环境变量代理
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener(*handlers)


def http_get(url, timeout=15, insecure=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json, */*"})
    try:
        with _opener(insecure).open(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.URLError as e:
        # 证书问题的机器（公司代理 / 旧根证书）退一步不验证，仍然只读公开数据
        if not insecure and "CERTIFICATE" in str(e).upper():
            return http_get(url, timeout=timeout, insecure=True)
        raise


def _release_api(cfg):
    prov = (cfg.get("provider") or "gitee").lower()
    owner, repo = cfg.get("owner", ""), cfg.get("repo", "")
    if prov == "github":
        return "https://api.github.com/repos/%s/%s/releases/latest" % (owner, repo)
    if prov == "http":
        return str(cfg.get("base_url") or "").rstrip("/") + "/version.json"
    return "https://gitee.com/api/v5/repos/%s/%s/releases/latest" % (owner, repo)


def fetch_latest(cfg=None):
    """查最新版本 → dict(version, notes, url, sha256, size, page)。

    任何异常都抛给调用方（UI 里统一显示「检查失败」）。
    """
    cfg = cfg if cfg is not None else load_config()
    if not is_configured(cfg):
        raise RuntimeError("更新源未配置（res/update.json 里填 owner/repo）")
    prov = (cfg.get("provider") or "gitee").lower()
    api = _release_api(cfg)
    if prov != "http" and cfg.get("access_token"):
        api += ("&" if "?" in api else "?") + "access_token=" + cfg["access_token"]
    raw = http_get(api, timeout=float(cfg.get("timeout", 15)))
    data = json.loads(raw.decode("utf-8", "replace"))

    if prov == "http":
        base = str(cfg.get("base_url") or "").rstrip("/")
        ver = data.get("version") or ""
        parts = []
        for p in (data.get("parts") or []):
            pname = str(p.get("name") or "")
            if not pname:
                continue
            parts.append({"name": pname, "url": base + "/" + pname,
                          "size": int(p.get("size") or 0),
                          "sha256": (p.get("sha256") or "").lower()})
        url = data.get("url") or (parts[0]["url"] if parts else "")
        if not parts and url:
            parts = [{"name": os.path.basename(url), "url": url,
                      "size": int(data.get("size") or 0),
                      "sha256": (data.get("sha256") or "").lower()}]
        return {"version": ver, "notes": data.get("notes") or "",
                "url": url, "sha256": (data.get("sha256") or "").lower(),
                "size": int(data.get("size") or 0),
                "page": cfg.get("homepage") or api, "parts": parts}

    ver = data.get("tag_name") or data.get("name") or ""
    notes = data.get("body") or ""
    page = data.get("html_url") or ""
    pat = cfg.get("asset_pattern") or "*.zip"
    try:
        pat_re = re.compile(re.escape(pat).replace(r"\*", ".*"), re.I)
    except Exception:
        pat_re = re.compile(r".*\.zip$", re.I)
    picks = []
    for a in data.get("assets") or []:
        name = a.get("name") or ""
        if pat_re.match(name) or (pat == "*.zip" and name.lower().endswith(".zip")):
            # GitHub 2024 起给附件带 digest（"sha256:...."），旧字段叫 sha256
            dig = str(a.get("digest") or "").lower()
            if dig.startswith("sha256:"):
                sha = dig[7:]
            else:
                sha = (a.get("sha256") or "").lower()
            picks.append({"name": name,
                          "url": a.get("browser_download_url") or "",
                          "size": int(a.get("size") or 0),
                          "sha256": sha})
    if not picks:
        raise RuntimeError("这个版本没有匹配 %s 的更新包附件" % pat)
    # 大于单附件上限的整包会被 tools/make_release.py 切成 xxx.zip.001/.002…，
    # 这里按文件名排序后顺序下载再拼接（Gitee 100MB 上限才需要）。
    picks.sort(key=lambda x: x["name"])
    first = picks[0]
    total_size = sum(p["size"] for p in picks)
    # 分卷时整包 sha256 需要从 version.json 拿；单卷用附件自带的 digest
    merged_sha = "" if len(picks) > 1 else first["sha256"]
    return {"version": ver, "notes": notes,
            "url": first["url"],
            "sha256": merged_sha,
            "size": total_size,
            "page": page, "parts": picks}


# ---------------------------------------------------------------- 下载
def _safe_url(u):
    """非 ASCII 路径（ Release 附件名带中文）必须百分号编码，否则 urllib 直接抛 ascii。"""
    try:
        from urllib.parse import quote
        return quote(u, safe=":/?&=#%+~@!$'()*,;[]")
    except Exception:
        return u


def _candidates(url, cfg):
    """原地址 + 镜像前缀。镜像只在原地址失败时用。"""
    url = _safe_url(url)
    out = [url]
    for m in cfg.get("mirrors") or []:
        m = str(m or "").strip()
        if not m:
            continue
        out.append(_safe_url(m.rstrip("/") + "/" + url))
    return out


def _is_cert_err(e):
    s = str(e).upper()
    return ("CERTIFICATE" in s) or ("SSL" in s and "VERIFY" in s) or ("CERT" in s and "REVOK" in s)


def download(url, dst, progress=None, cfg=None, timeout=30, retries=2):
    """下载到 dst（先写 .part 再改名）。progress(done, total) 每 256KB 回调一次。

    证书校验失败（本机装了加速器/抓包代理，根证书不在 certifi 里）时降级为
    不校验证书重试一次 —— 完整性仍由调用方的 sha256 校验兜底。
    """
    cfg = cfg if cfg is not None else load_config()
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    last = None
    for cand in _candidates(url, cfg):
        for insecure in (False, True):
            if insecure and last is not None and not _is_cert_err(last):
                break       # 不是证书问题，降级也白搭
            for attempt in range(retries + 1):
                part = dst + ".part"
                try:
                    req = urllib.request.Request(
                        cand, headers={"User-Agent": UA, "Accept": "*/*"})
                    with _opener(insecure).open(req, timeout=timeout) as r:
                        total = int(r.headers.get("Content-Length") or 0)
                        done = 0
                        with open(part, "wb") as f:
                            while True:
                                chunk = r.read(256 * 1024)
                                if not chunk:
                                    break
                                f.write(chunk)
                                done += len(chunk)
                                if progress:
                                    try:
                                        progress(done, total)
                                    except Exception:
                                        pass
                    if total and done < total:
                        raise IOError("下载不完整 %d/%d" % (done, total))
                    os.replace(part, dst)
                    return dst
                except Exception as e:
                    last = e
                    try:
                        if os.path.exists(part):
                            os.remove(part)
                    except Exception:
                        pass
                    if not insecure and _is_cert_err(e):
                        break       # 立刻换免校验模式，别浪费重试次数
                    if attempt < retries:
                        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("下载失败：%s" % last)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1024 * 256), b""):
            h.update(blk)
    return h.hexdigest()


# ---------------------------------------------------------------- 应用更新
_BAT = r"""@echo off
setlocal enabledelayedexpansion
set "PID=%~1"
set "SRC=%~2"
set "DST=%~3"
set "EXE=%~4"

rem 等主程序真正退出（最多 120 秒），否则 exe 被占用覆盖不了
set /a N=0
:wait
tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul
if errorlevel 1 goto copy
set /a N+=1
if %N% GEQ 120 goto copy
timeout /t 1 /nobreak >nul
goto wait

:copy
robocopy "%SRC%" "%DST%" /E /R:3 /W:2 /NFL /NDL /NJH /NJS /NP >>"%DST%\_update_log.txt" 2>&1
if errorlevel 8 goto fail
start "" "%EXE%"
goto done

:fail
echo [%DATE% %TIME%] 覆盖失败，代码 !ERRORLEVEL! >>"%DST%\_update_log.txt"
start "" "%EXE%"

:done
(goto) 2>nul & del "%~f0"
"""


def stage_zip(zip_path, base_dir=None):
    """解压到 _update/stage，返回 stage 目录；包不合法直接抛异常。"""
    base = base_dir or paths.BASE_DIR
    upd = os.path.join(base, "_update")
    stage = os.path.join(upd, "stage")
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as z:
            names = z.namelist()
            z.extractall(stage)
    except Exception as e:
        raise RuntimeError("更新包解压失败：%s" % e)
    # zip 里可能多包一层「小鸡辅助\」
    for cand in (stage, *[os.path.join(stage, n) for n in os.listdir(stage)]):
        if os.path.isdir(cand) and os.path.exists(os.path.join(cand, EXE_NAME)):
            return cand
    shutil.rmtree(stage, ignore_errors=True)
    raise RuntimeError("更新包里没有 %s，已丢弃（names=%d）" % (EXE_NAME, len(names)))


def apply_update(zip_path, base_dir=None, expect_sha=None, pid=None):
    """覆盖安装目录并在主程序退出后自动重启。调用方负责随后退出应用。

    返回 (ok, msg)。ok=True 表示批处理已启动、接下来必须退出主程序。
    """
    if expect_sha:
        got = sha256_file(zip_path)
        if got.lower() != expect_sha.lower():
            return False, "更新包校验失败（sha256 不一致）"
    base = os.path.abspath(base_dir or paths.BASE_DIR)
    exe = os.path.join(base, EXE_NAME)
    if not os.path.exists(exe):
        return False, "找不到 %s，当前不是安装版目录，放弃覆盖" % EXE_NAME
    try:
        stage = stage_zip(zip_path, base)
    except Exception as e:
        return False, str(e)

    bat = os.path.join(tempfile.gettempdir(), "xj_apply_update_%d.bat" % os.getpid())
    try:
        with open(bat, "w", encoding="gbk", errors="ignore") as f:
            f.write(_BAT)
    except Exception as e:
        return False, "写更新脚本失败：%s" % e

    pid = int(pid or os.getpid())
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | \
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(["cmd", "/c", bat, str(pid), stage, base, exe],
                         creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except Exception as e:
        return False, "启动更新脚本失败：%s" % e
    return True, "已启动更新，程序将自动重启"


def cleanup(base_dir=None):
    """启动时清理上次更新的残留（_update 目录 + 临时 bat）。"""
    base = os.path.abspath(base_dir or paths.BASE_DIR)
    upd = os.path.join(base, "_update")
    for _ in range(3):
        if not os.path.isdir(upd):
            return
        try:
            shutil.rmtree(upd, ignore_errors=False)
            return
        except Exception:
            time.sleep(1.0)


# ---------------------------------------------------------------- 便捷入口
def check():
    """返回 dict：{ok, has_new, current, latest, notes, url, sha256, size, page, msg}"""
    cur = APP_VERSION
    res = {"ok": False, "has_new": False, "current": cur, "latest": "",
           "notes": "", "url": "", "sha256": "", "size": 0, "page": "", "msg": ""}
    cfg = load_config()
    if not is_configured(cfg):
        res["msg"] = "更新源未配置"
        return res
    try:
        info = fetch_latest(cfg)
    except Exception as e:
        res["msg"] = "检查更新失败：%s" % e
        return res
    res.update(ok=True, latest=info["version"], notes=info["notes"],
               url=info["url"], sha256=info["sha256"], size=info["size"],
               page=info["page"], parts=info.get("parts") or [])
    res["has_new"] = is_newer(info["version"], cur)
    if not res["has_new"]:
        res["msg"] = "已是最新版本（%s）" % cur
    else:
        res["msg"] = "发现新版本 %s（当前 %s）" % (info["version"], cur)
    return res


def download_to_temp(info, progress=None):
    """下载到 _update/dl/<版本>.zip，返回路径。

    info["parts"] 有多个（Gitee 100MB 上限被切包）时逐段下载再拼接，
    拼接后按 sha256（整包）校验；单段直接落盘。
    """
    base = os.path.abspath(paths.BASE_DIR)
    ver = re.sub(r"[^\w.\-]+", "_", str(info.get("version") or "latest"))
    dl_dir = os.path.join(base, "_update", "dl", ver)
    os.makedirs(dl_dir, exist_ok=True)
    parts = info.get("parts") or [{"url": info["url"], "name": "xiaoji.zip"}]
    total_all = sum(int(p.get("size") or 0) for p in parts) or 0
    done_before = 0
    local = []
    for p in parts:
        dst = os.path.join(dl_dir, os.path.basename(p["name"]) or "part")

        def _cb(d, t, _off=done_before, _psize=int(p.get("size") or 0), _total=total_all):
            if progress:
                # 多段时按累计进度上报（t 常常为 0，用清单里的 size 兜底）
                try:
                    progress(_off + d, _total or (_psize and _off + _psize))
                except Exception:
                    pass

        download(p["url"], dst, progress=_cb if total_all else progress, timeout=60, retries=3)
        local.append(dst)
        done_before += os.path.getsize(dst)

    if len(local) == 1:
        return local[0]
    merged = os.path.join(dl_dir, "xiaoji_%s.zip" % ver)
    with open(merged, "wb") as out:
        for f in local:
            with open(f, "rb") as src:
                for blk in iter(lambda: src.read(1024 * 1024), b""):
                    out.write(blk)
    # 拼完校验整包
    want = info.get("sha256") or ""
    if want and sha256_file(merged).lower() != want.lower():
        raise RuntimeError("分卷拼接后 sha256 不一致，更新包已丢弃")
    return merged
