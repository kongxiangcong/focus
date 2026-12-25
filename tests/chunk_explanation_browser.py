"""Run against the rebuilt standalone UI, real Host/SSE and a controlled candidate."""
import json
import os
import threading
import uuid
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from test_chunk_explanation import CONTRACT, ExplanationHostTests
from host.server import Server


def select_text(locator):
    locator.evaluate("""el => {
        const range = document.createRange();
        const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        const text = walker.nextNode();
        range.setStart(text, 0);
        range.setEnd(text, text.length);
        const selection = getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        document.dispatchEvent(new Event('selectionchange'));
    }""")


def exercise(page, fixture, generate):
    article = page.locator('article[data-chunk-key]').first
    article.wait_for()
    original = article.locator(':scope > .focus-markdown')
    marks = original.locator('[data-anno-key]')
    marks.first.wait_for()
    keys = marks.evaluate_all('els => els.map(e => e.dataset.annoKey)')
    assert len(set(keys)) >= 2, keys
    article.get_by_role('button', name='梳理这段').click()
    drawer = article.locator('details.ce-drawer')
    if generate:
        candidate = fixture.backends.get(timeout=5)
        def emit(backend, value):
            backend.events.put(dict(method='message/delta', params=dict(itemId='answer',delta=json.dumps(value)+'\n')))
        emit(candidate, CONTRACT['valid'][0])
        drawer.locator('[data-block-id="lead"]').wait_for()
        assert not drawer.locator('.vg-svg').count()
        article.get_by_role('button', name='停止', exact=True).click()
        drawer.get_by_role('button', name='重试').click()
        candidate = fixture.backends.get(timeout=5)
        for b in CONTRACT['valid']:
            emit(candidate, b)
        drawer.locator('.vg-svg:visible, .vg-relations:visible').first.wait_for()
        assert article.get_by_role('button', name='停止', exact=True).is_visible()
        candidate.events.put(dict(method='turn/completed',params=dict(status='completed')))
    article.get_by_role('button', name='收起讲解').wait_for()
    boxes = drawer.locator('.vg-node-box').evaluate_all('nodes => nodes.map(n => n.getBBox().x)')
    assert len(boxes) == 3 and len(set(boxes)) == 1, boxes
    assert drawer.locator('.vg-edge-path.is-dashed').get_attribute('d').count('Q') == 2
    if drawer.locator('.vg-svg').first.is_visible():
        drawer.locator('.vg-node').first.click()
    else:
        drawer.locator('.vg-relations button').first.click()
    quote = drawer.locator('blockquote')
    assert 'The alias address keeps source order.' in quote.inner_text()
    assert '当前段 · L4–6' in quote.inner_text()
    quote.get_by_role('button').click()
    drawer.locator('.ce-ev-btn').first.click()
    assert quote.is_visible()
    select_text(drawer.locator('.focus-markdown p'))
    page.wait_for_timeout(300)
    assert not page.locator('.reader-anno-float:visible').count()
    page.evaluate('getSelection().removeAllRanges()')
    assert drawer.locator('[data-block-id]').count() == 6
    assert drawer.evaluate('el => el.scrollWidth <= el.clientWidth + 1'), drawer.bounding_box()
    article.get_by_role('button', name='收起讲解').click()
    assert not quote.is_visible()
    select_text(original.locator('p').first)
    page.locator('.reader-anno-float').first.wait_for()
    page.evaluate('getSelection().removeAllRanges()')
    assert keys == marks.evaluate_all('els => els.map(e => e.dataset.annoKey)')


def main():
    fixture = ExplanationHostTests()
    fixture.setUp()
    try:
        chunk = {k:fixture.chunk[k] for k in ('chunkId','planId')}
        def selection(start, end):
            text = fixture.chunk['translation']
            return dict(layer='translation',range=dict(start=start,end=end),
                        quote=dict(exact=text[start:end], prefix=text[:start], suffix=text[end:]))
        fixture.host.source_highlight_create(fixture.source,dict(requestId=uuid.uuid4().hex, chunk=chunk, **selection(0,4)))
        fixture.host.source_note_create(fixture.source,dict(requestId=uuid.uuid4().hex, chunk=chunk, content='句子备注',
                                             sentence=selection(4,6), kind='thought', origin='user'))
        before = fixture.host.snapshot()
        cursor = (fixture.workspace/'state.json').read_bytes()
        with Server(('127.0.0.1',0), fixture.host) as server, sync_playwright() as playwright:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            browser = playwright.chromium.launch(executable_path=os.getenv('FOCUS_CHROMIUM_EXECUTABLE'))
            try:
                for width in (1280,390):
                    for theme in ('light','dark'):
                        page = browser.new_page(viewport=dict(width=width,height=900))
                        page.set_default_timeout(10000)
                        page.add_init_script(f"localStorage.setItem('focus.readingMode','chunks');localStorage.setItem('focus.theme','{theme}')")
                        page.route('**/reader/workspace', lambda r:r.fulfill(json={'ok': True,'value':{'bound':True}}))
                        errors = []
                        page.on('pageerror',lambda err:errors.append(str(err)))
                        page.goto(f'http://127.0.0.1:{server.server_port}/reading')
                        assert page.locator('html').get_attribute('data-theme') == theme
                        exercise(page, fixture, width == 1280 and theme == 'light')
                        if width == 1280 and theme == 'light':
                            page.reload()
                            exercise(page, fixture, False)
                        assert not errors, errors
                        assert fixture.backends.empty()
                        assert cursor == (fixture.workspace/'state.json').read_bytes()
                        after = fixture.host.snapshot()
                        for field in ('sourceNotes','sourceHighlights','readingProgress','conversation'):
                            assert before[field] == after[field], field
                        print(f'{width}px {theme} passed',flush=True)
                        page.close()
            finally:
                browser.close()
                server.shutdown()
    finally:
        fixture.tearDown()


if __name__ == '__main__':
    main()
