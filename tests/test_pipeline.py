import json, subprocess, sys
from pathlib import Path
root=Path(__file__).resolve().parent.parent
def test_pipeline(tmp_path=None):
    out=root/"build"/"test-app"
    subprocess.run([sys.executable,"scripts/pipeline.py","--config","config/upstreams.local.example.json","--out-dir",str(out)],cwd=root,check=True)
    line=json.loads((out/"lines/line_example.json").read_text(encoding="utf-8"))
    keys=[s["key"] for s in line["sites"]]
    assert keys==["cms_ok","csp_x"], keys          # dead js pruned
    assert "lives" not in line                     # empty lives removed
    assert "raw.githubusercontent.com" not in json.dumps(line)  # mirrored
    duo=json.loads((out/"duocang.json").read_text(encoding="utf-8"))
    assert duo[0]["name"]==duo[0]["sourceName"] and "2站" in duo[0]["name"]
    subprocess.run([sys.executable,"scripts/validate_config.py",str(out/"duocang.json"),str(out/"lines/line_example.json")],cwd=root,check=True)
    print("pipeline test ok")
if __name__=="__main__": test_pipeline()
