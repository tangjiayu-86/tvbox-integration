#!/usr/bin/env python3
"""Per-site health check skeleton.

Verdict rules (see docs/architecture.md):
- playable: the stream itself was fetched (playlist + segment / mp4 range)
- dead: two rounds failed definitively -> prune
- uncertain: 403 / timeout / auth / geo -> keep, labelled

This skeleton validates reachability of line configs and site APIs;
full playback probing (CMS detail->stream, drpy-node js execution,
pyhost execution, csp jar/class/ext) plugs in per site type.
"""
import argparse
import json
import urllib.request
from pathlib import Path


def fetch_status(url: str, timeout: float = 10.0) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": "tvbox-integration-healthcheck"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (operator-configured URLs)
            resp.read(1024)
            return resp.status
    except Exception:  # noqa: BLE001
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="config/upstreams.json")
    ap.add_argument("--out", default="report.json")
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    report = []
    for up in cfg.get("upstreams", []):
        if not up.get("enabled", True):
            continue
        status = fetch_status(up["source"]) if up["source"].startswith("http") else 0
        verdict = "reachable" if status == 200 else "uncertain"
        report.append({"id": up["id"], "source": up["source"], "http": status, "verdict": verdict})
        print(up["id"], status, verdict)
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
