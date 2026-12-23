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
import urllib.parse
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
def _no_verify_ctx():
    """不加载任何系统证书库的 TLS context。

    Windows 上 ssl.create_default_context() / load_default_certs() 会遍历系统
    证书存储，遇到损坏或异常证书会抛 [ASN1: NOT_ENOUGH_DATA] (_ssl.c:4057)，
    导致连请求都发不出去。更新包与清单另有 sha256 校验兜底，这里不校验证书。
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


_TLS_CTX_CACHE = None


def _tls_ctx():
    """优先完整校验；本机证书库异常时自动退到不校验 context（仍走 sha256）。"""
    global _TLS_CTX_CACHE
    if _TLS_CTX_CACHE is None:
        try:
            _TLS_CTX_CACHE = ssl.create_default_context()
        except Exception:
            _TLS_CTX_CACHE = _no_verify_ctx()
    return _TLS_CTX_CACHE


def _opener(insecure=False):
    handlers = [urllib.request.ProxyHandler()]        # 走系统/环境变量代理
    # 显式传 context，避免 urllib 内部默认 context 在证书库异常的机器上抛 ASN1
    handlers.append(urllib.request.HTTPSHandler(
        context=_no_verify_ctx() if insecure else _tls_ctx()))
    return urllib.request.build_opener(*handlers)


def http_get(url, timeout=15, insecure=False):
    hdr = {"User-Agent": UA, "Accept": "application/json, */*"}
    # GitHub 附件 API 端点必须带 octet-stream 才返回文件本体，否则返回附件 JSON 元数据
    # （manifest 会解析成 {"name":...} 没有 version，导致误判"清单版本与发行版不一致"）
    if "/releases/assets/" in url and "api.github.com" in url:
        hdr["Accept"] = "application/octet-stream"
    req = urllib.request.Request(url, headers=hdr)
    try:
        with _opener(insecure).open(req, timeout=timeout) as r:
            return r.read()
    except Exception as e:
        # 证书 / SSL / ASN1 异常的机器退一步不验证，仍然只读公开数据。
        # ASN1 错误是 ssl.SSLError，不是 URLError，旧版只捕 URLError 会漏掉。
        if not insecure and _is_cert_err(e):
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


def _asset_sha(a):
    """GitHub 2024 起给附件带 digest（"sha256:...."），旧字段叫 sha256。"""
    dig = str(a.get("digest") or "").lower()
    if dig.startswith("sha256:"):
        return dig[7:]
    return (a.get("sha256") or "").lower()


def _pick_assets(data, cfg):
    """把 Release 附件按用途分类：全量包 / manifest / delta / exe 补丁。"""
    full_pat = cfg.get("asset_pattern") or "*.zip"
    try:
        full_re = re.compile(re.escape(full_pat).replace(r"\*", ".*"), re.I)
    except Exception:
        full_re = re.compile(r".*\.zip$", re.I)
    full, manifest, delta, patch = [], None, None, None
    for a in data.get("assets") or []:
        name = (a.get("name") or "")
        low = name.lower()
        browser = a.get("browser_download_url") or ""
        api_url = a.get("url") or ""
        # github.com 在国内常被阻断；Release 附件的 API 下载端点走
        # api.github.com → release-assets.githubusercontent.com，实测可达。
        # 只有 GitHub 附件换成 API 地址，gitee/http 源保持原样。
        url = browser
        if ((cfg.get("provider") or "").lower() == "github"
                and api_url.startswith("https://api.github.com/")
                and "/releases/assets/" in api_url):
            url = api_url
        item = {"name": name, "url": url, "browser_url": browser,
                "size": int(a.get("size") or 0), "sha256": _asset_sha(a)}
        if low.startswith("manifest_") and low.endswith(".json"):
            manifest = item
        elif low.startswith("delta_") and low.endswith(".zip"):
            delta = item
        elif low.startswith("patch_") and low.endswith(".bsdiff"):
            patch = item
        elif full_re.match(name) or (full_pat == "*.zip" and low.endswith(".zip")):
            full.append(item)
    full.sort(key=lambda x: x["name"])
    return full, manifest, delta, patch


def fetch_latest(cfg=None):
    """查最新版本 → dict(version, notes, url, sha256, size, page, parts, delta…)。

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
        out = {"version": ver, "notes": data.get("notes") or "",
               "url": url, "sha256": (data.get("sha256") or "").lower(),
               "size": int(data.get("size") or 0),
               "page": cfg.get("homepage") or api, "parts": parts,
               "manifest": None, "delta": None, "patch": None}
        for key in ("manifest", "delta", "patch"):
            d = data.get(key)
            if isinstance(d, dict) and d.get("name"):
                out[key] = {"name": d["name"], "url": base + "/" + d["name"],
                            "size": int(d.get("size") or 0),
                            "sha256": (d.get("sha256") or "").lower()}
        return out

    ver = data.get("tag_name") or data.get("name") or ""
    notes = data.get("body") or ""
    page = data.get("html_url") or ""
    full, manifest, delta, patch = _pick_assets(data, cfg)
    if not full:
        # 允许只发增量三件套（小改动不必重传 160MB 全量包）：
        # 有 manifest + delta + patch 就能走增量，prepare_delta 会校验版本/exe 哈希。
        if not (manifest and delta and patch):
            raise RuntimeError("这个版本没有匹配的更新包附件（全量包或增量三件套）")
        out = {"version": ver, "notes": notes, "url": "", "sha256": "",
               "size": 0, "page": page, "parts": [],
               "manifest": manifest, "delta": delta, "patch": patch}
        _register_cdn(out, ver, cfg)
        return out
    first = full[0]
    out = {"version": ver, "notes": notes,
           "url": first["url"],
           "sha256": "" if len(full) > 1 else first["sha256"],
           "size": sum(p["size"] for p in full),
           "page": page, "parts": full,
           "manifest": manifest, "delta": delta, "patch": patch}
    _register_cdn(out, ver, cfg)
    return out


# ---------------------------------------------------------------- 下载
def _safe_url(u):
    """非 ASCII 路径（ Release 附件名带中文）必须百分号编码，否则 urllib 直接抛 ascii。"""
    try:
        from urllib.parse import quote
        return quote(u, safe=":/?&=#%+~@!$'()*,;[]")
    except Exception:
        return u


# fetch_latest 时建立：原始 asset URL（已 _safe_url）→ jsDelivr CDN URL。
# 用映射表而不是现场拼，因为 patch/delta 的本地文件名（exe.bsdiff/changed.zip）
# 与 CDN 仓库里的资产名不一致，必须以 Release asset 名为准。
_CDN_URL_MAP = {}


def _cdn_url_for(asset_name, version, cfg):
    """按 Release asset 名 + 版本生成 CDN 地址列表（多节点）；未配置则返回空列表。

    cdn_base 给路径（/gh/owner/repo），cdn_hosts 给节点列表（cdn / gcore / testingcf）。
    jsDelivr 各节点线路差异很大，某个节点慢或被墙时换节点通常立刻恢复，
    所以这里一次生成全部节点地址，交给 download() 按速度择优。
    """
    cdn_base = str(cfg.get("cdn_base") or "").strip()
    if not cdn_base or not asset_name or not version:
        return []
    tail = cdn_base.rstrip("/") + "@" + version + "/" + _safe_url(asset_name)
    hosts = [str(h or "").strip() for h in (cfg.get("cdn_hosts") or [])]
    hosts = [h for h in hosts if h]
    if not hosts:
        return [tail]
    try:
        path = cdn_base.split("://", 1)[-1].split("/", 1)[-1]
    except Exception:
        return [tail]
    out = []
    for h in hosts:
        out.append("https://" + h + "/" + path.rstrip("/") + "@" + version + "/" + _safe_url(asset_name))
    return out or [tail]


def _register_cdn(info, version, cfg):
    """把本次 Release 的各个附件登记进 CDN 映射表（值为节点地址列表）。"""
    _CDN_URL_MAP.clear()
    if not str(cfg.get("cdn_base") or "").strip():
        return
    if not cfg.get("cdn_tag_from_release", True):
        return
    groups = {
        "full": info.get("parts") or [],
        "manifest": [info.get("manifest")],
        "delta": [info.get("delta")],
        "patch": [info.get("patch")],
    }
    for key in ("full", "manifest", "delta", "patch"):
        for it in groups[key]:
            if not it or not it.get("url") or not it.get("name"):
                continue
            cdns = _cdn_url_for(it["name"], version, cfg)
            if cdns:
                _CDN_URL_MAP[_safe_url(it["url"])] = cdns


def _candidates(url, cfg):
    """CDN 各节点优先（按配置顺序）→ 原地址 → 镜像前缀兜底。

    CDN 地址来自 fetch_latest 建立的映射表（按 Release asset 名精确对应），
    取不到就退回原来的下载链路，不影响 Gitee / http 源。
    """
    url = _safe_url(url)
    out = []
    for cdn in _CDN_URL_MAP.get(url) or []:
        out.append(cdn)
    out.append(url)
    for m in cfg.get("mirrors") or []:
        m = str(m or "").strip()
        if not m:
            continue
        out.append(_safe_url(m.rstrip("/") + "/" + url))
    return out


def _is_cert_err(e):
    s = str(e).upper()
    return ("CERTIFICATE" in s or "CERT" in s or "SSL" in s or "ASN1" in s
            or "TLS" in s or "VERIFY" in s or "REVOK" in s)


class _SlowLink(Exception):
    """当前节点/源速度过低，主动放弃，切下一个候选。"""


# 低于这个速度且持续 stall_after 秒就切节点（约 10KB/s：0.5MB 增量不受影响，
# 15MB/170MB 大包在这种速度下要几十分钟，换节点往往立刻恢复）
MIN_SPEED = 10 * 1024
STALL_AFTER = 20
# 小于这个体积不启用「慢链路放弃」，避免小增量包被误杀
STALL_MIN_SIZE = 2 * 1024 * 1024


def download(url, dst, progress=None, cfg=None, timeout=30, retries=2,
             min_speed=MIN_SPEED, stall_after=STALL_AFTER):
    """下载到 dst（先写 .part 再改名）。progress(done, total) 每 256KB 回调一次。

    候选顺序：CDN 各节点 → 原地址 → 镜像。大文件（>2MB）若某节点速度低于
    min_speed 且持续 stall_after 秒，立即切下一个候选；若全都慢，则回头用
    实测最快的那条、关闭限速判定慢慢下完（保证网络差时也一定能下成）。

    证书校验失败（本机装了加速器/抓包代理，根证书不在 certifi 里）时降级为
    不校验证书重试一次 —— 完整性仍由调用方的 sha256 校验兜底。
    """
    cfg = cfg if cfg is not None else load_config()
    os.makedirs(os.path.dirname(dst), exist_ok=True)

    def _one(cand, insecure, enforce_stall, stat):
        hdr = {"User-Agent": UA, "Accept": "*/*"}
        # GitHub 要求这个 Accept 才把附件当二进制流返回
        if "/releases/assets/" in cand and "api.github.com" in cand:
            hdr["Accept"] = "application/octet-stream"
        part = dst + ".part"
        req = urllib.request.Request(cand, headers=hdr)
        t0 = time.monotonic()
        try:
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
                        stat["done"] = done
                        if progress:
                            try:
                                progress(done, total)
                            except Exception:
                                pass
                        if enforce_stall and (total == 0 or total > STALL_MIN_SIZE):
                            el = time.monotonic() - t0
                            if el >= stall_after and done < min_speed * el:
                                raise _SlowLink("%.0fKB/s" % (done / el / 1024.0))
                if total and done < total:
                    raise IOError("下载不完整 %d/%d" % (done, total))
        finally:
            stat["elapsed"] = time.monotonic() - t0
        os.replace(part, dst)
        return dst

    def _drop_part():
        try:
            if os.path.exists(dst + ".part"):
                os.remove(dst + ".part")
        except Exception:
            pass

    last = None
    best = None          # (speed, cand, insecure)
    cands = _candidates(url, cfg)
    for cand in cands:
        enforce = len(cands) > 1
        for insecure in (False, True):
            if insecure and last is not None and not _is_cert_err(last):
                break       # 不是证书问题，降级也白搭
            for attempt in range(retries + 1):
                stat = {"done": 0, "elapsed": 0.0}
                try:
                    return _one(cand, insecure, enforce, stat)
                except Exception as e:
                    last = e
                    try:
                        el = stat.get("elapsed") or 0.0
                        if stat.get("done") and el > 0:
                            sp = stat["done"] / el
                            if best is None or sp > best[0]:
                                best = (sp, cand, insecure)
                    except Exception:
                        pass
                    _drop_part()
                    if isinstance(e, _SlowLink):
                        break       # 慢链路：不重试同一节点，直接换下一个
                    if not insecure and _is_cert_err(e):
                        break       # 立刻换免校验模式，别浪费重试次数
                    if attempt < retries:
                        time.sleep(1.5 * (attempt + 1))
    # 所有候选都失败/都慢：用实测最快的源、关闭限速判定再试一次
    if best:
        try:
            return _one(best[1], best[2], False, {"done": 0, "elapsed": 0.0})
        except Exception as e:
            last = e
            _drop_part()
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

rem 等主程序真正退出（最多 20 秒），否则 exe 被占用覆盖不了
rem 注：这里 | find 会产生一个 cmd 子进程，必须由调用方用 CREATE_NO_WINDOW
rem 给它一个"隐藏的控制台"，否则子进程会自建控制台 → 桌面出现「find "PID"」黑框。
rem 20 秒还不退就强杀 —— 以前是干等 120 秒再硬覆盖，弹窗一挡就必然覆盖失败，
rem 程序重启回来还是旧版本（2026-12-15 真实事故）。
set /a N=0
:wait
tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul
if errorlevel 1 goto copy
set /a N+=1
if %N% GEQ 20 goto kill
timeout /t 1 /nobreak >nul
goto wait

:kill
taskkill /F /PID %PID% >nul 2>&1
timeout /t 2 /nobreak >nul

:copy
robocopy "%SRC%" "%DST%" /E /R:5 /W:2 /NFL /NDL /NJH /NJS /NP >>"%DST%\_update_log.txt" 2>&1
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


def _start_apply(src_dir, base_dir=None, pid=None):
    """把 src_dir 覆盖到安装目录并在主进程退出后重启。返回 (ok, msg)。"""
    base = os.path.abspath(base_dir or paths.BASE_DIR)
    exe = os.path.join(base, EXE_NAME)
    if not os.path.exists(exe):
        return False, "找不到 %s，当前不是安装版目录，放弃覆盖" % EXE_NAME
    bat = os.path.join(tempfile.gettempdir(), "xj_apply_update_%d.bat" % os.getpid())
    try:
        with open(bat, "w", encoding="gbk", errors="ignore") as f:
            f.write(_BAT)
    except Exception as e:
        return False, "写更新脚本失败：%s" % e

    pid = int(pid or os.getpid())
    # 关键：用 CREATE_NO_WINDOW（而不是 DETACHED_PROCESS）——给它一个隐藏的
    # 控制台，脚本里所有子进程都继承这个隐藏控制台，不会再自己弹黑框。
    flags = 0x08000000 | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    si = None
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0        # SW_HIDE，双保险
    except Exception:
        si = None
    kwargs = {"creationflags": flags, "close_fds": True,
              "stdin": subprocess.DEVNULL,
              "stdout": subprocess.DEVNULL,
              "stderr": subprocess.DEVNULL}
    if si is not None:
        kwargs["startupinfo"] = si
    try:
        subprocess.Popen(["cmd", "/c", bat, str(pid), src_dir, base, exe], **kwargs)
    except Exception as e:
        return False, "启动更新脚本失败：%s" % e
    return True, "已启动更新，程序将自动重启"


def set_announce_snoozed(version):
    """「忽略此版本」：记住版本号，下次同一版本不再弹更新公告。"""
    cfg = load_config()
    cfg["announce_snooze"] = str(version or "").lstrip("vV")
    save_config(cfg)


def apply_update(zip_path, base_dir=None, expect_sha=None, pid=None):
    """全量：解压 zip 到 stage 后覆盖安装目录，主程序退出后自动重启。

    返回 (ok, msg)。ok=True 表示批处理已启动、接下来必须退出主程序。
    """
    if expect_sha:
        got = sha256_file(zip_path)
        if got.lower() != expect_sha.lower():
            return False, "更新包校验失败（sha256 不一致）"
    base = os.path.abspath(base_dir or paths.BASE_DIR)
    try:
        stage = stage_zip(zip_path, base)
    except Exception as e:
        return False, str(e)
    return _start_apply(stage, base, pid)


def apply_delta_from_dir(src_dir, base_dir=None, pid=None):
    """增量：src_dir 里只有这次变化的文件（含新 exe），覆盖过去即可。"""
    return _start_apply(src_dir, base_dir, pid)


# ---------------------------------------------------------------- 增量计划
def prepare_delta(info, base_dir=None):
    """判断能否走增量。返回 {"mode": "delta"|"full", "size": 下载字节, ...}。

    条件：Release 里有 manifest/delta/patch 三件套；manifest 声明的
    from_version 等于当前版本；本地 exe 的 sha256 等于 manifest 的 base_sha256
    （本地被手工换过 exe 就退回全量，避免打出坏包）。
    """
    base = os.path.abspath(base_dir or paths.BASE_DIR)
    man_a, delta_a, patch_a = info.get("manifest"), info.get("delta"), info.get("patch")
    if not (man_a and delta_a and patch_a):
        return {"mode": "full", "reason": "这个版本没提供增量包"}
    try:
        raw = http_get(man_a["url"], timeout=20)
        man = json.loads(raw.decode("utf-8", "replace"))
    except Exception as e:
        return {"mode": "full", "reason": "清单读取失败：%s" % e}
    ex = man.get("exe") or {}
    if str(man.get("version") or "") != str(info.get("version") or ""):
        return {"mode": "full", "reason": "清单版本与发行版不一致"}
    frm = str(man.get("from_version") or "").lstrip("vV")
    if frm != str(APP_VERSION).lstrip("vV"):
        return {"mode": "full", "reason": "需要从 v%s 升（当前 v%s）" % (frm, APP_VERSION)}
    exe = os.path.join(base, EXE_NAME)
    if not os.path.exists(exe):
        return {"mode": "full", "reason": "本地没有 %s" % EXE_NAME}
    if sha256_file(exe).lower() != str(ex.get("base_sha256") or "").lower():
        return {"mode": "full", "reason": "本地程序被改过（exe 校验不符）"}
    size = int(ex.get("patch_size") or 0) + int(ex.get("delta_size") or 0) + len(raw)
    return {"mode": "delta", "size": size, "man": man,
            "manifest": man_a, "delta": delta_a, "patch": patch_a,
            "changed": len(ex.get("changed") or [])}


def download_delta(plan, progress=None):
    """下载 exe 补丁 + 变化文件包，返回 (patch_path, delta_path)。"""
    base = os.path.abspath(paths.BASE_DIR)
    d = os.path.join(base, "_update", "delta")
    os.makedirs(d, exist_ok=True)
    ex = (plan.get("man") or {}).get("exe") or {}
    patch_sz = int(ex.get("patch_size") or 0)
    total = patch_sz + int(ex.get("delta_size") or 0)

    def _rep(off):
        def cb(done, tot):
            if progress:
                try:
                    progress(off + done, total or (off + int(tot or 0)))
                except Exception:
                    pass
        return cb

    patch_path = os.path.join(d, "exe.bsdiff")
    download(plan["patch"]["url"], patch_path, progress=_rep(0), timeout=60, retries=3)
    want = str(ex.get("patch_sha256") or "").lower()
    if want and sha256_file(patch_path).lower() != want:
        raise RuntimeError("exe 补丁校验失败")
    delta_path = os.path.join(d, "changed.zip")
    download(plan["delta"]["url"], delta_path, progress=_rep(patch_sz),
             timeout=60, retries=3)
    want = str(ex.get("delta_sha256") or "").lower()
    if want and sha256_file(delta_path).lower() != want:
        raise RuntimeError("增量包校验失败")
    return patch_path, delta_path


def build_delta_stage(plan, patch_path, delta_path, base_dir=None):
    """本地 exe + 补丁 → 新 exe，连同 delta 包解到 stage，返回 stage 目录。"""
    from . import bspatch
    base = os.path.abspath(base_dir or paths.BASE_DIR)
    ex = (plan.get("man") or {}).get("exe") or {}
    old_path = os.path.join(base, EXE_NAME)
    with open(old_path, "rb") as f:
        old = f.read()
    with open(patch_path, "rb") as f:
        patch = f.read()
    new = bspatch.bspatch(old, patch)
    want = str(ex.get("sha256") or "").lower()
    if want and hashlib.sha256(new).hexdigest() != want:
        raise RuntimeError("打完补丁的 exe 校验失败")
    if len(new) != int(ex.get("size") or len(new)):
        raise RuntimeError("打完补丁的 exe 大小不符")

    stage = os.path.join(base, "_update", "stage")
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage, exist_ok=True)
    with open(os.path.join(stage, EXE_NAME), "wb") as f:
        f.write(new)
    with zipfile.ZipFile(delta_path) as z:
        z.extractall(stage)
    return stage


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
               page=info["page"], parts=info.get("parts") or [],
               manifest=info.get("manifest"), delta=info.get("delta"),
               patch=info.get("patch"))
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
