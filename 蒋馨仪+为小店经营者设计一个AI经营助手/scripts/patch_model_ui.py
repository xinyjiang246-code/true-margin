"""把「模型可见」三处改动幂等打到前端：下拉已有，补结果行与说明。

并行改同一份 investigation.js 时会被覆盖，需要时可重复执行。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "frontend/src/investigation.html"
JS = ROOT / "frontend/src/investigation.js"


def patch_html(text):
    if "activity-model-line" not in text:
        text = text.replace(
            '      <p class="why" id="activity-reason"></p>\n',
            '      <p class="why" id="activity-reason"></p>\n'
            '      <p class="footnote model-line" id="activity-model-line" hidden></p>\n', 1)
    if ".model-line{" not in text:
        anchor = ".model-uses{margin:8px 0 0;padding-left:18px;font-size:12px;color:var(--sub);display:grid;gap:3px}"
        text = text.replace(anchor, anchor + "\n.model-line{margin:6px 0 0;font-size:12px;color:var(--sub)}", 1)
    return text


def patch_js(text):
    if "byId('activity-model-line').hidden = true;" not in text:
        text = text.replace(
            "  byId('activity-note').textContent = '';",
            "  byId('activity-note').textContent = '';\n"
            "  byId('activity-model-line').hidden = true;\n"
            "  byId('activity-model-line').textContent = '';", 1)
    if "renderModelLine(d);" not in text:
        text = text.replace(
            "  const cards = d.answer.cards || [];",
            "  const cards = d.answer.cards || [];\n  renderModelLine(d);", 1)
    if "function renderModelLine" not in text:
        text = text.replace("function activePanel() {", '''function renderModelLine(d) {
  // 评委要能看见这一句是谁读的：单个模型读，或一个读草稿一个复核。
  const line = byId('activity-model-line');
  const chain = Array.isArray(d.model_chain) ? d.model_chain : [];
  if (d.model_error) {
    line.hidden = false;
    line.textContent = d.model_error;
    return;
  }
  if (!chain.length) {
    line.hidden = true;
    line.textContent = '';
    return;
  }
  line.hidden = false;
  line.textContent = chain.length > 1
    ? `这几个数：${chain[0]} 读，${chain[chain.length - 1]} 复核。`
    : `这几个数由 ${chain[0]} 读出。`;
}

function activePanel() {''', 1)
    return text


def main():
    html = HTML.read_text(encoding="utf-8")
    js = JS.read_text(encoding="utf-8")
    new_html, new_js = patch_html(html), patch_js(js)
    changed = []
    if new_html != html:
        HTML.write_text(new_html, encoding="utf-8")
        changed.append("investigation.html")
    if new_js != js:
        JS.write_text(new_js, encoding="utf-8")
        changed.append("investigation.js")
    print("patched:", ", ".join(changed) or "nothing to do")
    ok = ("activity-model-line" in new_html and "renderModelLine" in new_js
          and "renderModelLine(d);" in new_js)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
