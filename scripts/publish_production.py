#!/usr/bin/env python3
"""Production publish step for tvbox-integration (runs on the tv server).

Inserted into the daily chain after cleanup_filter and before backend sync:
reads the current production duocang.json, rebuilds every listed line through
pipeline.py into a staging dir, validates the staged output against
production (same line count/names/urls/order, same per-line site counts,
no empty lives, mirrored files really present), and only then publishes
line files + mirror files + duocang.json atomically (tmp + rename).
Any failure exits nonzero and leaves production untouched, so the daily
chain simply keeps the cleanup_filter output. Python 3.8 compatible.
Config generated here may contain upstream URLs with credentials; it is
written with 600 permissions and never committed.
"""
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

ROOT = Path("/www/wwwroot/tv.xigeer.xyz")
APP = ROOT / "app"
BASE = Path("/opt/tvbox-integration")
STAGE = BASE / "build" / "prod_stage"
CONFIG = BASE / "config" / "upstreams.production.json"
PIPELINE = BASE / "scripts" / "pipeline.py"
BASE_URL = "https://tv.xigeer.xyz/app"


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def fail(msg):
    print("ABORT publish:", msg)
    sys.exit(1)


def main():
    prod = load(APP / "duocang.json")
    entries = prod.get("storeHouse") or []
    if len(entries) < 10:
        fail("duocang entries too few: %d" % len(entries))

    upstreams = []
    for i, e in enumerate(entries):
        name = e.get("sourceName") or e.get("name") or ""
        url = e.get("sourceUrl") or e.get("url") or ""
        if not name or not url:
            fail("entry %d missing name/url" % i)
        if url.startswith(BASE_URL + "/lines/"):
            fname = urllib.parse.urlparse(url).path.rsplit("/", 1)[-1]
            source = str(APP / "lines" / fname)
            lid = fname[:-5] if fname.endswith(".json") else fname
        else:
            source = url
            lid = "external_%d" % (i + 1)
        upstreams.append({
            "id": lid, "name": name, "kind": "line", "enabled": True,
            "pinned_position": i + 1, "source": source, "publish_url": url,
            "store_entry": e,
            "urls_entry": (prod.get("urls") or [e] * len(entries))[i],
        })
    cfg = {"publish": {"base_url": BASE_URL, "mirror_dir": "lines/mirror",
                       "mirror_download": True},
           "upstreams": upstreams}
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(CONFIG), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False)
    os.chmod(str(CONFIG), 0o600)

    if STAGE.exists():
        shutil.rmtree(str(STAGE))
    r = subprocess.run([sys.executable, str(PIPELINE), "--config", str(CONFIG),
                        "--out-dir", str(STAGE)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        fail("pipeline failed: " + (r.stderr or r.stdout)[-500:])

    staged = load(STAGE / "duocang.json")
    s_entries = staged.get("storeHouse") or []
    if s_entries != entries:
        fail("staged duocang entries differ from production")
    if (staged.get("urls") or []) != (prod.get("urls") or []):
        fail("staged duocang urls differ from production")

    # per-line validation before touching production
    publish_lines = []
    total_sites = 0
    for up in upstreams:
        if up["id"].startswith("external_"):
            continue
        fname = up["id"] + ".json"
        old = load(APP / "lines" / fname)
        new = load(STAGE / "lines" / fname)
        if len(new.get("sites", [])) != len(old.get("sites", [])):
            fail("%s site count %d != production %d" % (
                fname, len(new.get("sites", [])), len(old.get("sites", []))))
        if new.get("lives") == []:
            fail("%s still has empty lives" % fname)
        total_sites += len(new.get("sites", []))
        publish_lines.append(fname)

    mirror_src = STAGE / "lines" / "mirror"
    mirror_files = sorted(p.name for p in mirror_src.iterdir()) if mirror_src.is_dir() else []
    for name in mirror_files:
        if (mirror_src / name).stat().st_size == 0:
            fail("mirror file empty: " + name)

    # publish: mirror first, then lines, duocang last; each tmp+rename
    mirror_dst = APP / "lines" / "mirror"
    mirror_dst.mkdir(parents=True, exist_ok=True)
    for name in mirror_files:
        tmp = mirror_dst / (name + ".tmp")
        shutil.copyfile(str(mirror_src / name), str(tmp))
        os.chmod(str(tmp), 0o644)
        os.rename(str(tmp), str(mirror_dst / name))
    for fname in publish_lines:
        tmp = APP / "lines" / (fname + ".tmp")
        shutil.copyfile(str(STAGE / "lines" / fname), str(tmp))
        os.chmod(str(tmp), 0o644)
        os.rename(str(tmp), str(APP / "lines" / fname))
    tmp = APP / "duocang.json.tmp"
    shutil.copyfile(str(STAGE / "duocang.json"), str(tmp))
    os.chmod(str(tmp), 0o644)
    os.rename(str(tmp), str(APP / "duocang.json"))
    try:
        import pwd
        uid = pwd.getpwnam("www-data").pw_uid
        gid = pwd.getpwnam("www-data").pw_gid
        for p in [APP / "duocang.json"] + [APP / "lines" / f for f in publish_lines] + \
                 [mirror_dst / n for n in mirror_files]:
            os.chown(str(p), uid, gid)
    except Exception:
        pass
    print("published lines=%d local_lines=%d sites_local=%d mirror_files=%d"
          % (len(entries), len(publish_lines), total_sites, len(mirror_files)))


if __name__ == "__main__":
    main()
