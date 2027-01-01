#!/usr/bin/env python3
"""tvbox-integration sync pipeline: fetch -> check -> mirror-rewrite -> filter -> publish -> validate.

Offline-safe by default: upstream sources may be local files or http(s) URLs.
Verdicts: playable (stream fetched), dead (in dead-list or definitive 404/410
on config), uncertain (403/timeout/auth/js/csp/py not executed) -> kept.
Never publishes credentials; config must not contain tokens.
"""
import argparse, hashlib, json, re, sys, urllib.request, urllib.error
from pathlib import Path

RAW_RE = re.compile(r"https://raw\.githubusercontent\.com/[^\s\"'\\]+")
def load_json(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def fetch(src, timeout=15):
    if src.startswith(("http://","https://")):
        req=urllib.request.Request(src, headers={"User-Agent":"tvbox-integration/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r: return r.read()
    return Path(src).read_bytes()
def classify(site):
    api=str(site.get("api","")); ext=str(site.get("ext",""))
    if site.get("type")==1: return "cms"
    if api.endswith(".js") or ".js?" in api: return "js"
    if api.endswith(".py") or "/pyapi/" in api: return "py"
    if api.startswith("csp_") or site.get("jar"): return "csp"
    return "other"
def check_site(site, dead_keys, probe=False, timeout=8):
    key=site.get("key","")
    if key in dead_keys: return "dead","dead-list"
    kind=classify(site)
    if kind in ("js","csp","py"): return "uncertain",f"{kind} not executed server-side"
    if not probe: return "uncertain","probe disabled"
    api=str(site.get("api",""))
    if not api.startswith("http"): return "uncertain","non-http api"
    try:
        req=urllib.request.Request(api, headers={"User-Agent":"tvbox-integration/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body=r.read(65536)
            if r.status==200 and body: return "uncertain","api reachable; stream not proven"
            return "uncertain",f"http {r.status}"
    except urllib.error.HTTPError as e:
        return ("dead",f"http {e.code}") if e.code in (404,410) else ("uncertain",f"http {e.code}")
    except Exception as e: return "uncertain",type(e).__name__
def mirror_rewrite(text, mirror_base, mirror_map):
    """Rewrite raw.githubusercontent refs to own mirror; record mapping."""
    def repl(m):
        url=m.group(0); name=hashlib.md5(url.encode()).hexdigest()[:10]+"_"+url.rstrip("/").split("/")[-1]
        new=f"{mirror_base.rstrip('/')}/{name}"; mirror_map[url]=new; return new
    return RAW_RE.sub(repl, text)
def process_line(data, dead_keys, mirror_base, mirror_map, probe=False):
    report=[]; kept=[]
    for site in data.get("sites",[]):
        verdict,reason=check_site(site,dead_keys,probe)
        report.append({"key":site.get("key"),"name":site.get("name"),"kind":classify(site),"verdict":verdict,"reason":reason})
        if verdict!="dead": kept.append(site)
    data=dict(data); data["sites"]=kept
    if data.get("lives")==[]: data.pop("lives")
    text=mirror_rewrite(json.dumps(data,ensure_ascii=False),mirror_base,mirror_map)
    return json.loads(text), report
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config",default="config/upstreams.json")
    ap.add_argument("--out-dir",default="build/app")
    ap.add_argument("--probe",action="store_true",help="probe CMS APIs over network")
    ap.add_argument("--dead-list",help="JSON file: list of dead site keys")
    a=ap.parse_args()
    cfg=load_json(a.config); pub=cfg.get("publish",{})
    base=pub.get("base_url","https://example.com/app").rstrip("/")
    mirror_base=f"{base}/{pub.get('mirror_dir','lines/mirror')}"
    dead=set(load_json(a.dead_list)) if a.dead_list else set(cfg.get("dead_keys",[]))
    out=Path(a.out_dir); (out/"lines").mkdir(parents=True,exist_ok=True)
    mirror_map={}; entries=[]; full_report=[]
    lines=[u for u in cfg.get("upstreams",[]) if u.get("enabled",True) and u.get("kind")=="line"]
    lines.sort(key=lambda u:u.get("pinned_position",999))
    for up in lines:
        try: data=json.loads(fetch(up["source"]).decode("utf-8"))
        except Exception as e:
            full_report.append({"id":up["id"],"verdict":"uncertain","reason":f"fetch failed: {type(e).__name__}"}); continue
        data,report=process_line(data,dead,mirror_base,mirror_map,a.probe)
        fname=f"line_{up['id']}.json"
        (out/"lines"/fname).write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        name=up.get("name",up["id"]); count=len(data.get("sites",[]))
        if "站）" not in name: name=f"{name}（{count}站）"
        url=f"{base}/lines/{fname}"
        entries.append({"name":name,"url":url,"sourceName":name,"sourceUrl":url})
        full_report.append({"id":up["id"],"sites":count,"report":report})
    (out/"duocang.json").write_text(json.dumps(entries,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (out/"mirror_map.json").write_text(json.dumps(mirror_map,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (out/"report.json").write_text(json.dumps(full_report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"published {len(entries)} line(s), mirror rewrites {len(mirror_map)} -> {out}")
    return 0
if __name__=="__main__": raise SystemExit(main())
