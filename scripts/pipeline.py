#!/usr/bin/env python3
"""tvbox-integration sync pipeline: fetch -> check -> mirror -> filter -> publish.

Production-compatible output:
- duocang.json is {"storeHouse": [...], "urls": [...]} (not a bare array)
- line name and publish URL are preserved exactly as configured
  (no automatic station-count suffix, no line_line_ double prefix);
  station count is appended only when upstream sets "append_count": true
- raw.githubusercontent.com references are rewritten only after the file
  is really downloaded into the mirror directory (or found in an existing
  mirror directory); failed downloads keep the original URL and are
  reported in mirror_failed.json instead of pointing at a missing file

Verdicts: dead (dead-list / definitive 404-410) pruned; uncertain
(403/timeout/auth/js/csp/py not executed) kept. Python 3.8 compatible.
Never publishes credentials; config must not contain tokens in the repo.
"""
import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RAW_RE = re.compile(r"https://raw\.githubusercontent\.com/[^\s\"\'\\]+")
# proxy-prefixed raw URLs, e.g. https://gh-proxy.com/https:/raw.githubusercontent.com/...
PROXY_RAW_RE = re.compile(r"https://[^\s\"\'/]+/(?:https?:/+)?raw\.githubusercontent\.com/[^\s\"\'\\]+")


def load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def fetch(src, timeout=30):
    if src.startswith(("http://", "https://")):
        req = urllib.request.Request(src, headers={"User-Agent": "tvbox-integration/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    return Path(src).read_bytes()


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


def check_site(site, dead_keys, probe=False, timeout=8):
    if site.get("key", "") in dead_keys:
        return "dead", "dead-list"
    kind = classify(site)
    if kind in ("js", "csp", "py"):
        return "uncertain", "%s not executed server-side" % kind
    if not probe:
        return "uncertain", "probe disabled"
    api = str(site.get("api", ""))
    if not api.startswith("http"):
        return "uncertain", "non-http api"
    try:
        req = urllib.request.Request(api, headers={"User-Agent": "tvbox-integration/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(65536)
            if r.status == 200 and body:
                return "uncertain", "api reachable; stream not proven"
            return "uncertain", "http %s" % r.status
    except urllib.error.HTTPError as e:
        return ("dead", "http %s" % e.code) if e.code in (404, 410) else ("uncertain", "http %s" % e.code)
    except Exception as e:  # noqa: BLE001
        return "uncertain", type(e).__name__


def canonical_raw(url):
    """Strip proxy prefix so same raw file via different proxies dedupes."""
    i = url.find("raw.githubusercontent.com/")
    return "https://" + url[i:] if i >= 0 else url


def mirror_name(url):
    url = canonical_raw(url)
    base = urllib.parse.unquote(url.rstrip("/").split("/")[-1].split("?")[0]) or "file"
    return hashlib.md5(url.encode()).hexdigest()[:10] + "_" + base


class Mirror(object):
    """Really download raw refs into mirror_dir; rewrite only on success."""

    def __init__(self, mirror_base, mirror_dir, download=True, existing_dirs=None):
        self.base = mirror_base.rstrip("/")
        self.dir = Path(mirror_dir)
        self.download = download
        self.existing = [Path(d) for d in (existing_dirs or [])]
        self.map = {}
        self.failed = {}
        self.dir.mkdir(parents=True, exist_ok=True)

    def ensure(self, url):
        if url in self.map:
            return self.map[url]
        if url in self.failed:
            return None
        name = mirror_name(url)
        dest = self.dir / name
        ok = dest.exists() and dest.stat().st_size > 0
        if not ok:
            for d in self.existing:
                cand = d / name
                if cand.exists() and cand.stat().st_size > 0:
                    dest.write_bytes(cand.read_bytes())
                    ok = True
                    break
        if not ok and self.download:
            for cand in (url, canonical_raw(url)):
                try:
                    data = fetch(urllib.parse.quote(cand, safe=":/?&=#%"), timeout=60)
                    if data:
                        dest.write_bytes(data)
                        ok = True
                        break
                    self.failed[url] = "empty response"
                except Exception as e:  # noqa: BLE001
                    self.failed[url] = type(e).__name__
        if not ok and not self.download:
            # offline/example mode: rewrite recorded, file not fetched
            ok = True
        if ok:
            self.failed.pop(url, None)
            new = "%s/%s" % (self.base, urllib.parse.quote(name))
            self.map[url] = new
            return new
        self.failed.setdefault(url, "not downloaded")
        return None

    def rewrite(self, text):
        def repl(m):
            new = self.ensure(m.group(0))
            return new if new else m.group(0)
        text = PROXY_RAW_RE.sub(repl, text)
        return RAW_RE.sub(repl, text)


def process_line(data, dead_keys, mirror, probe=False):
    report = []
    kept = []
    for site in data.get("sites", []):
        verdict, reason = check_site(site, dead_keys, probe)
        report.append({"key": site.get("key"), "name": site.get("name"),
                       "kind": classify(site), "verdict": verdict, "reason": reason})
        if verdict != "dead":
            kept.append(site)
    data = dict(data)
    data["sites"] = kept
    if data.get("lives") == []:
        data.pop("lives")
    text = mirror.rewrite(json.dumps(data, ensure_ascii=False))
    return json.loads(text), report


def line_filename(up):
    if up.get("filename"):
        return up["filename"]
    uid = str(up["id"])
    return uid + ".json" if uid.startswith("line_") else "line_" + uid + ".json"


def make_entry(up, name, url, template_key):
    entry = dict(up.get(template_key) or {})
    entry["name"] = name
    entry["url"] = url
    entry["sourceName"] = name
    entry["sourceUrl"] = url
    if "json" in entry:
        entry["json"] = url
    return entry


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="config/upstreams.json")
    ap.add_argument("--out-dir", default="build/app")
    ap.add_argument("--probe", action="store_true", help="probe CMS APIs over network")
    ap.add_argument("--dead-list", help="JSON file: list of dead site keys")
    a = ap.parse_args()
    cfg = load_json(a.config)
    pub = cfg.get("publish", {})
    base = pub.get("base_url", "https://example.com/app").rstrip("/")
    mirror_rel = pub.get("mirror_dir", "lines/mirror")
    mirror_base = "%s/%s" % (base, mirror_rel)
    dead = set(load_json(a.dead_list)) if a.dead_list else set(cfg.get("dead_keys", []))
    out = Path(a.out_dir)
    (out / "lines").mkdir(parents=True, exist_ok=True)
    mirror = Mirror(mirror_base, out / mirror_rel,
                    download=pub.get("mirror_download", True),
                    existing_dirs=pub.get("mirror_existing_dirs", []))
    store, urls, full_report = [], [], []
    lines = [u for u in cfg.get("upstreams", []) if u.get("enabled", True) and u.get("kind") == "line"]
    lines.sort(key=lambda u: u.get("pinned_position", 999))
    for up in lines:
        try:
            data = json.loads(fetch(up["source"]).decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            full_report.append({"id": up["id"], "verdict": "uncertain",
                                "reason": "fetch failed: %s" % type(e).__name__})
            continue
        data, report = process_line(data, dead, mirror, a.probe)
        fname = line_filename(up)
        (out / "lines" / fname).write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        name = up.get("name", up["id"])  # preserved exactly
        count = len(data.get("sites", []))
        if up.get("append_count") and "站）" not in name:
            name = "%s（%d站）" % (name, count)
        url = up.get("publish_url") or "%s/lines/%s" % (base, fname)
        store.append(make_entry(up, name, url, "store_entry"))
        urls.append(make_entry(up, name, url, "urls_entry"))
        full_report.append({"id": up["id"], "sites": count, "report": report})
    duocang = {"storeHouse": store, "urls": urls}
    (out / "duocang.json").write_text(
        json.dumps(duocang, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "mirror_map.json").write_text(
        json.dumps(mirror.map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "mirror_failed.json").write_text(
        json.dumps(mirror.failed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "report.json").write_text(
        json.dumps(full_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("published %d line(s), mirror ok %d failed %d -> %s"
          % (len(store), len(mirror.map), len(mirror.failed), out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
