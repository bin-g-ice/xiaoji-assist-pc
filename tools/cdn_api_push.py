"""CDN 仓库同步的 API 兜底（git 协议在国内经常 502 时用）。

用法：
    set GITHUB_TOKEN=ghp_xxx
    .venv\\Scripts\\python.exe tools\\cdn_api_push.py --tag v1.5.31 --files a.zip b.json ...

做的事：把文件用 contents API 传到 <cdn_repo> 默认分支，再建（或更新）同名 tag 指向
该提交。等价于 git clone + commit + tag + push，但不依赖 git 协议。
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.github.com"


def _req(url, token, method="GET", data=None, raw=None):
    hdr = {"User-Agent": "xiaoji-release/1.0", "Authorization": "token " + token}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        hdr["Content-Type"] = "application/json"
    elif raw is not None:
        body = raw
        hdr["Content-Type"] = "application/octet-stream"
    req = urllib.request.Request(url, data=body, method=method, headers=hdr)
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            txt = r.read()
            return r.status, (json.loads(txt) if txt[:1] in (b"{", b"[") else txt)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")[:400]


def main(argv):
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise SystemExit("缺 GITHUB_TOKEN")
    tag, repo, files = "", "bin-g-ice/xiaoji-cdn", []
    i = 0
    while i < len(argv):
        if argv[i] == "--tag":
            tag = argv[i + 1]
            i += 2
        elif argv[i] == "--repo":
            repo = argv[i + 1]
            i += 2
        else:
            files.append(argv[i])
            i += 1
    if not tag or not files:
        raise SystemExit("用法: cdn_api_push.py --tag vX.Y.Z file1 file2 ...")

    st, info = _req("%s/repos/%s" % (API, repo), token)
    if st != 200:
        raise SystemExit("读仓库失败 %s %s" % (st, info))
    branch = info.get("default_branch") or "main"

    for p in files:
        name = os.path.basename(p)
        st, cur = _req("%s/repos/%s/contents/%s" % (API, repo, name), token)
        payload = {"message": "CDN assets %s: %s" % (tag, name),
                   "content": base64.b64encode(open(p, "rb").read()).decode(),
                   "branch": branch}
        if st == 200 and isinstance(cur, dict) and cur.get("sha"):
            payload["sha"] = cur["sha"]
        st, res = _req("%s/repos/%s/contents/%s" % (API, repo, name), token,
                       method="PUT", data=payload)
        print("  %-42s %s %s" % (name, st, "" if st in (200, 201) else res))
        if st not in (200, 201):
            raise SystemExit("上传失败：%s" % name)

    st, ref = _req("%s/repos/%s/git/refs/heads/%s" % (API, repo, branch), token)
    if st != 200:
        raise SystemExit("读分支失败 %s %s" % (st, ref))
    sha = ref["object"]["sha"]
    st, res = _req("%s/repos/%s/git/refs" % (API, repo), token, method="POST",
                   data={"ref": "refs/tags/" + tag, "sha": sha})
    if st == 422:      # 已存在 → 强制指向新提交
        st, res = _req("%s/repos/%s/git/refs/tags/%s" % (API, repo, tag), token,
                       method="PATCH", data={"sha": sha, "force": True})
    print("TAG %s -> %s  %s" % (tag, sha[:8], st))


if __name__ == "__main__":
    main(sys.argv[1:])
