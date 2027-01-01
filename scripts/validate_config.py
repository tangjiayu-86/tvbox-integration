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
import sys
from pathlib import Path


def check(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return [f"{path}: JSON parse failed: {e}"]
    text = path.read_text(encoding="utf-8")
    if "raw.githubusercontent.com" in text:
        errors.append(f"{path}: raw.githubusercontent.com reference not mirrored")
    if isinstance(data, list):  # duocang
        for i, item in enumerate(data):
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


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    all_errors: list[str] = []
    for arg in argv:
        all_errors.extend(check(Path(arg)))
    for err in all_errors:
        print("ERROR", err)
    print(f"checked {len(argv)} file(s), {len(all_errors)} error(s)")
    return 1 if all_errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
