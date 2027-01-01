import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import upstream_sync as u

def test_parse():
    tvapp = "## 接口源\n单仓：\n https://a.example/x.json # 甲接口\n多仓：\n https://b.example/dc # 乙多仓\n## 直播源\n https://c.example/live.m3u\n"
    c = u.parse_tvapp(tvapp)
    assert [x["kind"] for x in c] == ["single", "warehouse"], c
    qist = "## 配置文件\n| `jsm.json` | 合集 |\n## 客户端\n"
    c = u.parse_qist(qist)
    assert c[0]["url"].endswith("/qist/tvbox/master/jsm.json"), c
    assert u.classify({"type": 1, "api": "https://x"}) == "cms"
    assert u.classify({"api": "csp_X"}) == "csp"
    print("upstream sync parse test ok")

if __name__ == "__main__":
    test_parse()
