#!/usr/bin/env python3
"""Build duocang.json from a lines directory.

Each line_*.json becomes one warehouse entry; display name comes from
--names mapping file (JSON: {"line_example.json": "示例线"}) or filename.
Station count is appended from sites length when name has no count suffix.
"""
import argparse
import json
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lines", default="lines", help="directory containing line_*.json")
    ap.add_argument("--base-url", default="https://example.com/app", help="publish base URL")
    ap.add_argument("--names", help="optional JSON mapping filename -> display name")
    ap.add_argument("--out", default="duocang.json")
    args = ap.parse_args()

    names = json.loads(Path(args.names).read_text(encoding="utf-8")) if args.names else {}
    entries = []
    for line_file in sorted(Path(args.lines).glob("line_*.json")):
        data = json.loads(line_file.read_text(encoding="utf-8"))
        count = len(data.get("sites", []))
        name = names.get(line_file.name, line_file.stem)
        if "站）" not in name:
            name = f"{name}（{count}站）"
        url = f"{args.base_url.rstrip('/')}/lines/{line_file.name}"
        entries.append({"name": name, "url": url, "sourceName": name, "sourceUrl": url})
    Path(args.out).write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {len(entries)} line(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
