"""从 docs/film.html 的章节表推导口播时间轴，写 docs/vo/timeline.json。

页面与音频共用同一份时长来源，避免两边漂移。
"""
import json
import re
from pathlib import Path

GAP, VO_LEAD, CARD = 0.9, 0.45, 6.4
FILM = Path("docs/film.html")


def build():
    html = FILM.read_text()
    entries = re.findall(r"\{id:'(\w+)',[^}]*?vo:([\d.]+)", html)
    t, starts = 0.0, []
    for i, (cid, vo) in enumerate(entries):
        vo = float(vo)
        if vo <= 0:
            continue
        starts.append({"name": f"s{i:02d}", "chapter": cid, "at": round(t + VO_LEAD, 3), "dur": vo})
        t += vo + GAP
    return {"total": round(t + CARD, 3), "starts": starts}


def main():
    data = build()
    Path("docs/vo/timeline.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))
    print(data["total"], len(data["starts"]))


if __name__ == "__main__":
    main()
