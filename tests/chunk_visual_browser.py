"""Check the built standalone close-reading page at desktop and phone widths.

Run after pnpm reader:build with Python Playwright and Chromium installed.
FOCUS_CHROMIUM_EXECUTABLE optionally selects the local browser binary.
"""
import os
import threading
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_chunk_visual import ChunkVisualTests
from host.server import Server


def main():
    fixture = ChunkVisualTests()
    fixture.setUp()
    try:
        progress = (fixture.workspace / 'state.json').read_bytes()
        with Server(('127.0.0.1', 0), fixture.host) as server, sync_playwright() as playwright:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            browser = playwright.chromium.launch(executable_path=os.getenv('FOCUS_CHROMIUM_EXECUTABLE'))
            try:
                for width in (1280, 320):
                    page = browser.new_page(viewport={'width': width, 'height': 900})
                    page.add_init_script("localStorage.setItem('focus.readingMode', 'chunks')")
                    page.route('**/reader/workspace', lambda route: route.fulfill(json={'ok': True, 'value': {'bound': True}}))
                    errors = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.goto(f'http://127.0.0.1:{server.server_port}/reading')
                    body = page.locator('article[data-chunk-key]').first
                    body.wait_for()
                    assert '已完成译文' in body.inner_text()
                    svg = body.locator('svg.visual-flow')
                    if width == 1280:
                        body_top = body.evaluate('el => el.getBoundingClientRect().top')
                        assert fixture.ready.wait(5) and svg.count() == 0
                        fixture.submit()
                    svg.wait_for()
                    if width == 1280:
                        assert abs(body.evaluate('el => el.getBoundingClientRect().top') - body_top) <= 1
                    assert svg.locator('tspan').all_text_contents() == ['addition', 'second nonlinearity']
                    assert svg.locator('path[marker-end]').count() == 1
                    bounds = svg.evaluate('''svg => ({
                        width: svg.getBoundingClientRect().width,
                        labelsFit: [...svg.querySelectorAll("text")].every(text => {
                            const label = text.getBBox(), box = text.parentElement.querySelector("rect").getBBox();
                            return label.x >= box.x && label.x + label.width <= box.x + box.width;
                        }),
                        overflow: svg.closest("figure").scrollWidth > svg.closest("figure").clientWidth
                    })''')
                    assert bounds['width'] > 170 and bounds['labelsFit'] and not bounds['overflow'], bounds
                    body.get_by_role('button', name='查看原文').click()
                    assert svg.is_visible()
                    citation = body.get_by_role('button', name='[1]')
                    target = citation.bounding_box()
                    assert target['width'] >= 44 and target['height'] >= 44, target
                    citation.click()
                    assert 'We adopt the second nonlinearity after the addition.' in body.locator('blockquote').inner_text()
                    assert (fixture.workspace / 'state.json').read_bytes() == progress
                    assert not errors, errors
                    print(width, bounds, flush=True)
                    page.close()
                assert len(fixture.prompts) == 1
            finally:
                browser.close()
                server.shutdown()
                thread.join()
    finally:
        fixture.tearDown()


if __name__ == '__main__':
    main()
