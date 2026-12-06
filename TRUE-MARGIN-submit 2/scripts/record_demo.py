"""Record the real investigation flow against a running local server.

Usage: python3 -m scripts.record_demo http://127.0.0.1:8779 docs/demo.mp4
The server must hold model credentials when the run should call DeepSeek.
"""

import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


TARGET = '1fed6df7b405432dd6dc44693a35b86c'


def wait_status(page, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        text = page.inner_text("#status")
        if any(word in text for word in ("完成", "中断", "不采纳", "失败")):
            return text
        page.wait_for_timeout(500)
    raise RuntimeError("模型未在预期时间内结束")


def record(url, output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = output.parent / "frames"
    for stale in frames.glob("*.webm"):
        stale.unlink()
    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 960},
                                      record_video_dir=str(frames),
                                      record_video_size={"width": 1280, "height": 960})
        page = context.new_page()
        config = page.request.get(url.rstrip('/') + '/api/investigation').json()
        if config.get('model_mode') != 'live':
            raise RuntimeError('新版录屏需要真实模型服务，本次未录制脚本演示')
        page.goto(url.rstrip("/") + "/investigation", wait_until="domcontentloaded")
        page.wait_for_function("document.querySelector('#status').textContent.includes('完成')")
        if page.locator('#welcome').evaluate('(dialog) => dialog.open'):
            page.click('#welcome-skip')
        page.locator('#consent').check(force=True)
        page.fill('#question', '最近生意怎么变差了？')
        page.click('#ask')
        page.wait_for_function("document.querySelector('#clarify').textContent.includes('查看本次理解')")
        page.wait_for_timeout(2500)
        # This reply is an input to the running model; no answer is injected into the page.
        page.fill('#question', '我想查当前所选商品2018年6月1日至8月31日的晚到订单，该找谁核对？')
        page.click('#ask')
        page.get_by_role('button', name='确认范围并查询', exact=True).wait_for(timeout=45000)
        page.wait_for_timeout(1800)
        page.get_by_role('button', name='确认范围并查询', exact=True).click()
        page.wait_for_function("document.querySelector('#status').textContent !== '模型正在逐单读取时间线…'")
        if '模型核查完成' not in page.inner_text('#status'):
            raise RuntimeError('真实模型未成功完成核查，本次录像不作为完成证据')
        page.wait_for_timeout(2500)
        page.get_by_role('link', name='运行记录', exact=True).click()
        page.wait_for_timeout(3000)
        page.get_by_role('link', name='补充凭证', exact=True).click()
        page.select_option('#order', TARGET)
        page.fill('#tracking-text', f'订单号：{TARGET}\n2018-07-30 16:30:00 picked up by carrier\n2018-07-30 14:00:00 label created\n2018-07-30 15:30:00 承运商已接收（演示记录）')
        page.locator('#tracking-consent').check(force=True)
        page.click('#tracking-extract')
        page.wait_for_function("!document.querySelector('#tracking-confirm').disabled", timeout=45000)
        page.wait_for_timeout(2500)
        page.click('#tracking-confirm')
        page.wait_for_function("document.querySelector('#status').textContent.includes('已登记')")
        page.wait_for_timeout(3000)
        page.get_by_role('link', name='开始核查', exact=True).click()
        page.fill('#question', '已补充首扫，使用当前商品和日期重新核对，解释下一步还要追什么。')
        page.click('#ask')
        page.get_by_role('button', name='确认范围并查询', exact=True).wait_for(timeout=45000)
        page.get_by_role('button', name='确认范围并查询', exact=True).click()
        page.wait_for_function("document.querySelector('#status').textContent !== '模型正在逐单读取时间线…'")
        if '模型核查完成' not in page.inner_text('#status'):
            raise RuntimeError('复查未成功完成，本次录像不作为完成证据')
        page.wait_for_timeout(5000)
        context.close()
        browser.close()
    time.sleep(2)
    produced = max(frames.glob("*.webm"), key=lambda item: item.stat().st_mtime)
    output.write_bytes(produced.read_bytes())
    print(output)


if __name__ == "__main__":
    record(sys.argv[1], sys.argv[2])
