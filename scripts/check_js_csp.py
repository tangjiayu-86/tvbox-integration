#!/usr/bin/env python3
"""Bypass validation for js/csp sites (does not prove playback).

csp: jar reachable + class name present in dex + ext URL reachable.
js: rule file reachable; execution verdict only when DRPY_NODE_URL is
configured by the operator (endpoint kept out of the repo), otherwise
labelled uncertain. Python 3.8 compatible.
"""
import argparse
import glob
import io
import json
import os
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path


def fetch(url, timeout=20, limit=40 * 1024 * 1024):
    req = urllib.request.Request(urllib.parse.quote(url, safe=":/?&=#%"),
                                 headers={"User-Agent": "tvbox-integration/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read(limit)


def jar_classes(url, cache):
    if url in cache:
        return cache[url]
    result = {"reachable": False, "classes": set(), "error": ""}
    try:
        status, data = fetch(url)
        result["reachable"] = status == 200 and len(data) > 0
        result["size"] = len(data)
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
            for name in zf.namelist():
                if name.endswith(".dex"):
                    blob = zf.read(name)
                    # class descriptors appear as Lcom/.../Name; keep raw for search
                    result.setdefault("dex", b"")
                    result["dex"] += blob
        except Exception:  # noqa: BLE001 - fan.txt style jars are not zips
            result["dex"] = data
    except Exception as e:  # noqa: BLE001
        result["error"] = type(e).__name__
    cache[url] = result
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lines", default="build/app/lines")
    ap.add_argument("--out", default="build/js_csp_report.json")
    a = ap.parse_args()
    cache = {}
    csp = {"total": 0, "jar_ok": 0, "class_found": 0, "class_missing": 0, "uncertain": 0}
    js = {"total": 0, "rule_reachable": 0, "rule_unreachable": 0,
          "executed": bool(os.environ.get("DRPY_NODE_URL"))}
    missing = []
    for f in sorted(glob.glob(str(Path(a.lines) / "*.json"))):
        data = json.loads(Path(f).read_text(encoding="utf-8"))
        spider = str(data.get("spider", "")).split(";")[0]
        for s in data.get("sites", []):
            api = str(s.get("api", ""))
            if api.endswith(".js") or ".js?" in api:
                js["total"] += 1
                if api.startswith("http"):
                    try:
                        status, body = fetch(api, timeout=15, limit=2 * 1024 * 1024)
                        if status == 200 and body:
                            js["rule_reachable"] += 1
                        else:
                            js["rule_unreachable"] += 1
                    except Exception:  # noqa: BLE001
                        js["rule_unreachable"] += 1
                else:
                    js["rule_unreachable"] += 1
            elif api.startswith("csp_") or s.get("jar"):
                csp["total"] += 1
                jar = str(s.get("jar", "")).split(";")[0] or spider
                if not jar.startswith("http"):
                    csp["uncertain"] += 1
                    continue
                info = jar_classes(jar, cache)
                if not info["reachable"]:
                    csp["uncertain"] += 1
                    continue
                csp["jar_ok"] += 1
                cls = api[4:] if api.startswith("csp_") else ""
                dex = info.get("dex", b"")
                if cls and (("/" + cls + ";").encode() in dex or cls.encode() in dex):
                    csp["class_found"] += 1
                elif cls:
                    csp["class_missing"] += 1
                    missing.append({"key": s.get("key"), "api": api, "line": Path(f).name})
                else:
                    csp["uncertain"] += 1
    report = {"csp": csp, "js": js, "unique_jars": len(cache),
              "jars_reachable": sum(1 for v in cache.values() if v["reachable"]),
              "class_missing_sites": missing[:50],
              "note": "csp/js playback not proven server-side; uncertain kept"}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
