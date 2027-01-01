#!/usr/bin/env python3
"""Upstream sync for tvbox-integration: three repos -> proven CMS line.

Sources (see docs/sources-and-licenses.md):
- youhunwl/TVAPP (Apache-2.0): interface-source index in README = candidate pool.
- qist/tvbox (no license declared): config files are REFERENCED by URL only;
  their jar/js/py/config bodies are never copied or mirrored by this script.
  Only factual CMS site endpoints (name + api URL) found in referenced
  configs are probed, and only stream-proven ones enter our own line.
- litan1016/spider-craft (MIT): quality-gate method; sync tracks its
  gates document hash/version, it contributes no sources.

Flow: ls-remote commit detection -> candidate registry -> per-site probe
(CMS: list -> play url -> playlist -> first segment really fetched;
js/csp/py: labelled uncertain, never claimed playable, kept in registry)
-> dead (404/410) pruned, uncertain retained for retest -> proven CMS
sites published as our own line_upstream_sync.json (no raw refs, so no
mirror copy of third-party bodies) -> duocang entry appended/replaced.
Runs after publish_production (13:00 CST) and before backend sync
(13:05 CST) so the entry survives the daily rebuild: cleanup_filter
drops it, this script re-adds it, backend sync then distributes it.
Any mass-failure keeps the previous line/entry untouched.
Python 3.8 compatible. No credentials.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPOS = [
    {"id": "tvapp", "repo": "youhunwl/TVAPP", "branch": "main",
     "license": "Apache-2.0", "role": "index"},
    {"id": "qist", "repo": "qist/tvbox", "branch": "master",
     "license": "none-declared-reference-only", "role": "config-reference"},
    {"id": "spider-craft", "repo": "litan1016/spider-craft", "branch": "main",
     "license": "MIT", "role": "quality-gates"},
]
LINE_NAME = "上游同步精选"
LINE_FILE = "line_upstream_sync.json"
LINE_URL = "https://tv.xigeer.xyz/app/lines/" + LINE_FILE
UA = {"User-Agent": "tvbox-integration/1.0"}


def fetch(url, timeout=8, limit=2 * 1024 * 1024):
    req = urllib.request.Request(urllib.parse.quote(url, safe=":/?&=#%"), headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read(limit)


def head_commit(repo):
    try:
        out = subprocess.run(["git", "ls-remote", "https://github.com/%s.git" % repo, "HEAD"],
                             capture_output=True, text=True, timeout=30)
        parts = out.stdout.split()
        return parts[0] if parts else ""
    except Exception:
        return ""


def parse_tvapp(text):
    sec = text.split("## 接口源", 1)[-1].split("## 直播源", 1)[0]
    out, kind = [], "single"
    for line in sec.splitlines():
        line = line.strip()
        if line.startswith("多仓"):
            kind = "warehouse"
        m = re.match(r"(https?://\S+?)\s*(?:#\s*(.+))?$", line)
        if m and "github.com/youhunwl" not in m.group(1):
            name = re.sub(r"(接口|单仓|多仓|线路)$", "", (m.group(2) or "").strip())
            out.append({"url": m.group(1), "name": name or m.group(1),
                        "source": "tvapp", "kind": kind})
    return out


def parse_qist(text):
    out = []
    sec = text.split("## 配置文件", 1)[-1].split("## 客户端", 1)[0]
    for m in re.finditer(r"`([A-Za-z0-9_]+\.json)`\s*\|\s*([^|]+)\|", sec):
        out.append({"url": "https://raw.githubusercontent.com/qist/tvbox/master/" + m.group(1),
                    "name": "qist/" + m.group(1), "source": "qist", "kind": "single",
                    "note": m.group(2).strip()})
    return out


def load_config(data):
    text = data.decode("utf-8", "ignore").lstrip("\ufeff")
    try:
        return json.loads(text)
    except Exception:
        text = re.sub(r"(?m)^\s*//.*$", "", text)
        return json.loads(text)


def classify(site):
    api = str(site.get("api", ""))
    if site.get("type") == 1:
        return "cms"
    if api.endswith(".js") or ".js?" in api:
        return "js"
    if api.endswith(".py") or "/pyapi/" in api:
        return "py"
    if api.startswith("csp_") or site.get("jar"):
        return "csp"
    return "other"


def stream_proven(play_url, timeout=8):
    try:
        status, body = fetch(play_url, timeout=timeout, limit=512 * 1024)
        if status != 200 or not body:
            return False
        if b"#EXTM3U" in body[:4096]:
            segs = [l.strip() for l in body.decode("utf-8", "ignore").splitlines()
                    if l.strip() and not l.startswith("#")]
            if not segs:
                return False
            seg = urllib.parse.urljoin(play_url, segs[0])
            if seg.endswith(".m3u8") or ".m3u8?" in seg:  # variant playlist
                return stream_proven(seg, timeout)
            req = urllib.request.Request(urllib.parse.quote(seg, safe=":/?&=#%"),
                                         headers=dict(UA, Range="bytes=0-65535"))
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status in (200, 206) and len(r.read(65536)) > 0
        return len(body) > 1024  # mp4/direct stream bytes
    except Exception:
        return False


def probe_cms(site):
    """list -> play url -> stream segment. Returns verdict."""
    api = str(site.get("api", ""))
    if not api.startswith("http"):
        return "uncertain", "non-http api"
    sep = "&" if "?" in api else "?"
    try:
        status, body = fetch(api + sep + "ac=videolist&pg=1", timeout=8)
    except urllib.error.HTTPError as e:
        return ("dead", "http %d" % e.code) if e.code in (404, 410) else ("uncertain", "http %d" % e.code)
    except Exception as e:
        return "uncertain", type(e).__name__
    if status != 200:
        return "uncertain", "http %d" % status
    try:
        data = json.loads(body.decode("utf-8", "ignore"))
        items = data.get("list") or []
    except Exception:
        return "uncertain", "list parse failed"
    if not items:
        return "uncertain", "empty list"
    tried = 0
    for item in items[:5]:
        for url in re.findall(r"https?://[^\s$#]+", str(item.get("vod_play_url", ""))):
            if ".m3u8" in url or ".mp4" in url:
                tried += 1
                if tried > 3:
                    return "uncertain", "no proven stream in sample"
                if stream_proven(url, timeout=5):
                    return "playable", "stream fetched"
    return "uncertain", "no proven stream in sample"


def probe_candidate(cand):
    cand = dict(cand)
    try:
        status, body = fetch(cand["url"], timeout=8)
    except urllib.error.HTTPError as e:
        cand.update(verdict="dead" if e.code in (404, 410) else "uncertain",
                    reason="http %d" % e.code, sites=[])
        return cand
    except Exception as e:
        cand.update(verdict="uncertain", reason=type(e).__name__, sites=[])
        return cand
    if status != 200:
        cand.update(verdict="uncertain", reason="http %d" % status, sites=[])
        return cand
    try:
        cfg = load_config(body)
    except Exception:
        cand.update(verdict="uncertain", reason="config parse failed", sites=[])
        return cand
    sites = cfg.get("sites") or []
    if not sites and (cfg.get("storeHouse") or cfg.get("urls")):
        cand.update(verdict="uncertain", reason="warehouse config, registry only", sites=[])
        return cand
    kinds = {}
    for s in sites:
        kinds[classify(s)] = kinds.get(classify(s), 0) + 1
    cand.update(verdict="eligible" if sites else "uncertain",
                reason="config ok" if sites else "no sites",
                site_count=len(sites), kinds=kinds,
                lives=len(cfg.get("lives") or []),
                raw_refs=len(re.findall(r"raw\.githubusercontent\.com", body.decode("utf-8", "ignore"))),
                sites=sites)
    return cand


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--app-dir", default="/www/wwwroot/tv.xigeer.xyz/app")
    ap.add_argument("--base-dir", default="/opt/tvbox-integration")
    ap.add_argument("--apply", action="store_true", help="publish line + duocang entry")
    ap.add_argument("--max-cms-probe", type=int, default=160)
    a = ap.parse_args()
    app, base = Path(a.app_dir), Path(a.base_dir)
    stage = base / "build" / "upstream_stage"
    stage.mkdir(parents=True, exist_ok=True)
    state_path = base / "upstream_state.json"
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    now = int(time.time())

    # 1. commit detection
    commits, changed = {}, []
    for r in REPOS:
        c = head_commit(r["repo"])
        commits[r["id"]] = c
        if c and state.get("commits", {}).get(r["id"]) != c:
            changed.append(r["id"])

    # 2. candidate discovery
    candidates, gates = [], {}
    try:
        _, body = fetch("https://raw.githubusercontent.com/youhunwl/TVAPP/main/README.md")
        candidates += parse_tvapp(body.decode("utf-8", "ignore"))
    except Exception as e:
        print("tvapp index fetch failed:", type(e).__name__)
    try:
        _, body = fetch("https://raw.githubusercontent.com/qist/tvbox/master/README.md")
        candidates += parse_qist(body.decode("utf-8", "ignore"))
    except Exception as e:
        print("qist readme fetch failed:", type(e).__name__)
    try:
        _, body = fetch("https://raw.githubusercontent.com/litan1016/spider-craft/main/spider-craft/validators/gates.md")
        gates = {"gates_sha256": hashlib.sha256(body).hexdigest()[:16],
                 "headings": re.findall(r"(?m)^#{1,3}\s+(.+)$", body.decode("utf-8", "ignore"))[:20]}
    except Exception as e:
        gates = {"error": type(e).__name__}
    seen_url, uniq = set(), []
    for c in candidates:
        if c["url"] not in seen_url:
            seen_url.add(c["url"])
            uniq.append(c)
    candidates = uniq

    # production dedupe set (api urls already in warehouse lines)
    prod_apis = set()
    lines_dir = app / "lines"
    if lines_dir.is_dir():
        for f in lines_dir.glob("line_*.json"):
            if f.name == LINE_FILE:
                continue
            try:
                for s in json.loads(f.read_text(encoding="utf-8")).get("sites", []):
                    if s.get("api"):
                        prod_apis.add(str(s["api"]).rstrip("/"))
            except Exception:
                pass

    print('candidates', len(candidates), 'changed', changed, flush=True)
    # 3. probe candidates (config level)
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        probed = list(ex.map(probe_candidate, candidates))

    # 4. collect CMS sites, dedupe vs production, probe streams (bounded, cached)
    cache = state.get("cms_cache", {})
    cms_sites, seen_api = [], set()
    kind_totals = {}
    for cand in probed:
        for k, v in (cand.get("kinds") or {}).items():
            kind_totals[k] = kind_totals.get(k, 0) + v
        for s in cand.get("sites", []):
            if classify(s) != "cms":
                continue
            api = str(s.get("api", "")).rstrip("/")
            if not api.startswith("http") or api in seen_api or api in prod_apis:
                continue
            seen_api.add(api)
            cms_sites.append({"key": "up_" + hashlib.md5(api.encode()).hexdigest()[:10],
                              "name": str(s.get("name") or api)[:60], "type": 1,
                              "api": s["api"], "searchable": 1, "quickSearch": 1,
                              "filterable": 1, "_from": cand["source"] + ":" + cand["name"]})
    to_probe, proven = [], []
    for s in cms_sites:
        hit = cache.get(s["key"])
        if hit and hit.get("verdict") in ("playable", "dead") and now - hit.get("ts", 0) < 7 * 86400:
            if hit["verdict"] == "playable":
                proven.append(s)
        else:
            to_probe.append(s)
    to_probe = to_probe[:a.max_cms_probe]
    print('cms new', len(cms_sites), 'probing', len(to_probe), flush=True)
    verdicts = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(probe_cms, s): s for s in to_probe}
        for fut in concurrent.futures.as_completed(futs):
            s = futs[fut]
            try:
                verdict, reason = fut.result()
            except Exception as e:
                verdict, reason = "uncertain", type(e).__name__
            verdicts[s["key"]] = (verdict, reason)
            cache[s["key"]] = {"verdict": verdict, "reason": reason, "ts": now, "api": s["api"]}
            if verdict == "playable":
                proven.append(s)
    proven.sort(key=lambda s: s["name"])
    for s in proven:
        s.pop("_from", None)

    report = {
        "ts": now, "commits": commits, "changed_repos": changed, "gates": gates,
        "candidates": [{k: v for k, v in c.items() if k != "sites"} for c in probed],
        "candidate_total": len(probed),
        "eligible": sum(1 for c in probed if c["verdict"] == "eligible"),
        "dead_candidates": sum(1 for c in probed if c["verdict"] == "dead"),
        "uncertain_candidates": sum(1 for c in probed if c["verdict"] == "uncertain"),
        "site_kinds_in_candidates": kind_totals,
        "cms_new_sites": len(cms_sites), "cms_probed": len(to_probe),
        "cms_playable": sum(1 for v in verdicts.values() if v[0] == "playable"),
        "cms_dead": sum(1 for v in verdicts.values() if v[0] == "dead"),
        "cms_uncertain": sum(1 for v in verdicts.values() if v[0] == "uncertain"),
        "proven_line_sites": len(proven),
        "note": "js/csp/py labelled uncertain (not executed/claimed); qist referenced only, no body copied/mirrored",
    }
    line = {"sites": proven, "parses": [], "flags": ["m3u8", "mp4"]}
    (stage / LINE_FILE).write_text(json.dumps(line, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (stage / "upstream_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    state.update(commits=commits, cms_cache=cache, last_report={k: report[k] for k in
                 ("ts", "candidate_total", "eligible", "proven_line_sites")})
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("changed_repos", "candidate_total", "eligible",
          "dead_candidates", "uncertain_candidates", "site_kinds_in_candidates",
          "cms_new_sites", "cms_probed", "cms_playable", "cms_dead",
          "cms_uncertain", "proven_line_sites")}, ensure_ascii=False))

    if not a.apply:
        print("dry-run only, staged at", stage)
        return 0
    if len(proven) < 5:
        print("ABORT apply: proven sites %d < 5, keep previous line/entry" % len(proven))
        return 1
    # 5. publish with backup, atomic replace, duocang entry append/replace
    backup = base / "backups" / ("upstream_" + time.strftime("%Y%m%d%H%M%S"))
    backup.mkdir(parents=True, exist_ok=True)
    for src in (app / "duocang.json", lines_dir / LINE_FILE):
        if src.exists():
            shutil.copyfile(str(src), str(backup / src.name))
    lines_dir.mkdir(parents=True, exist_ok=True)
    for name, data in ((LINE_FILE, line), ("upstream_report.json", report)):
        tmp = lines_dir / (name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.chmod(str(tmp), 0o644)
        os.rename(str(tmp), str(lines_dir / name))
    duocang = json.loads((app / "duocang.json").read_text(encoding="utf-8"))
    name = "%s（%d站）" % (LINE_NAME, len(proven))
    entry = {"name": name, "url": LINE_URL, "sourceName": name, "sourceUrl": LINE_URL}
    for key in ("storeHouse", "urls"):
        entries = [e for e in duocang.get(key, [])
                   if (e.get("sourceUrl") or e.get("url")) != LINE_URL]
        entries.append(dict(entry))
        duocang[key] = entries
    tmp = app / "duocang.json.tmp"
    tmp.write_text(json.dumps(duocang, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(str(tmp), 0o644)
    os.rename(str(tmp), str(app / "duocang.json"))
    try:
        import pwd
        uid = pwd.getpwnam("www-data").pw_uid
        gid = pwd.getpwnam("www-data").pw_gid
        for p in (app / "duocang.json", lines_dir / LINE_FILE):
            os.chown(str(p), uid, gid)
    except Exception:
        pass
    print("applied: duocang lines=%d entry=%s backup=%s"
          % (len(duocang["storeHouse"]), name, backup))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
