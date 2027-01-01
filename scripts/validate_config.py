#!/usr/bin/env python3
"""Static validation for duocang / line configs.

Checks (from production lessons):
- JSON parseable
- duocang entries carry name/url/sourceName/sourceUrl and they agree
- line configs must not contain empty "lives": [] (some shells crash on lives[0])
- no raw.githubusercontent.com references left (must be mirrored to own host)
- site keys unique within a line
"""
import json
import re
import sys
from pathlib import Path
from typing import List


def check(path: Path) -> List[str]:
    errors: List[str] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return [f"{path}: JSON parse failed: {e}"]
    text = path.read_text(encoding="utf-8")
    # direct or proxy-prefixed raw fetch URLs must be mirrored;
    # bare "raw.githubusercontent.com" in hosts/proxy domain lists is not a fetch URL
    if re.search(r"https://(?:[^\s\"\'/]+/(?:https?:/+)?)?raw\.githubusercontent\.com/", text):
        errors.append(f"{path}: raw.githubusercontent.com reference not mirrored")
    entries = None
    if isinstance(data, list):  # legacy bare-array duocang
        entries = data
    elif isinstance(data, dict) and "storeHouse" in data:
        entries = []
        for section in ("storeHouse", "urls"):
            sec = data.get(section)
            if not isinstance(sec, list) or not sec:
                errors.append(f"{path}: {section} missing or empty")
            else:
                entries.extend(sec)
    if entries is not None:
        for i, item in enumerate(entries):
            for field in ("name", "url", "sourceName", "sourceUrl"):
                if not item.get(field):
                    errors.append(f"{path}[{i}]: missing {field}")
            if item.get("name") != item.get("sourceName") or item.get("url") != item.get("sourceUrl"):
                errors.append(f"{path}[{i}]: dual fields disagree")
    elif isinstance(data, dict):  # line config
        if data.get("lives") == []:
            errors.append(f"{path}: empty lives [] must be removed")
        keys = [s.get("key") for s in data.get("sites", [])]
        if len(keys) != len(set(keys)):
            errors.append(f"{path}: duplicate site keys")
    return errors


def main(argv: List[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    all_errors: List[str] = []
    for arg in argv:
        all_errors.extend(check(Path(arg)))
    for err in all_errors:
        print("ERROR", err)
    print(f"checked {len(argv)} file(s), {len(all_errors)} error(s)")
    return 1 if all_errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
