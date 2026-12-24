import assert from 'node:assert/strict';
import fs from 'node:fs';
const { chromium } = await import(process.env.FOCUS_PLAYWRIGHT_MODULE || 'playwright');
const output = process.env.FOCUS_BROWSER_OUTPUT || '.scratch/upload-dialog-controls';
fs.mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: process.env.FOCUS_CHROMIUM_EXECUTABLE });
const page = await browser.newPage({ viewport: { width: 1366, height: 900 } });
page.setDefaultTimeout(10000);
const errors = [], staged = [], batches = [];
const links = [];
let activeTransfer, releaseLink;
const checked = new Promise(resolve => { releaseLink = resolve; });
page.on('pageerror', error => errors.push(error.message));
const empty = { status: 'empty', current: null, history: [], conversation: [], source: { sourceId: '', title: '', topicId: null }, sessionId: 'upload-test' };
const topics = [{ topicId: 'architecture', title: '架构探索', sourceIds: [] }, { topicId: 'compiler', title: '编译', sourceIds: [] }];
// Isolated HTTP responses: verify UI and request scope without parsing or generating real content.
await page.route(/\/(reader|library)\//, async route => {
  const request = route.request(), url = new URL(request.url());
  const json = value => route.fulfill({ json: { ok: true, value } });
  if (url.pathname === '/reader/workspace') return json({ bound: true });
  if (url.pathname === '/reader/events') return route.fulfill({ contentType: 'text/event-stream', body: `event: snapshot\ndata: ${JSON.stringify({ ok: true, value: empty })}\n\n` });
  if (url.pathname.startsWith('/reader/')) return json(empty);
  if (url.pathname === '/library/topics') return json(topics);
  if (request.method() === 'POST' && url.pathname === '/library/inbox/link') {
    const payload = request.postDataJSON();
    links.push(payload);
    if (payload.url.endsWith('/login')) {
      return route.fulfill({ status: 422, json: { ok: false, error: { code: 'link_login',
        message: '需要登录或订阅才能访问全文，未导入。', retryable: false } } });
    }
    activeTransfer = request.headers()['x-focus-transfer'];
    await checked;
    return json({ item_id: 'verified', file_name: 'Go maps in action.html', source_kind: 'article_html',
      link: { title: 'Go maps in action', url: payload.url }, status: 'awaiting_confirmation',
      topic_title: payload.topicTitle, topic_id: null, source_id: null, document_status: 'not_started', topic_status: 'not_started' });
  }
  if (url.pathname === '/library/inbox/transfer') {
    return json(activeTransfer && activeTransfer === request.headers()['x-focus-transfer']
      ? { stage: 'model', completed: 0, total: 0 } : null);
  }
  if (request.method() === 'POST' && url.pathname === '/library/inbox') {
    staged.push(url.searchParams.get('topic'));
    return json({ item_id: `item-${staged.length}`, file_name: url.searchParams.get('name'), status: 'awaiting_confirmation', topic_title: staged.at(-1), topic_id: null, source_id: null, document_status: 'not_started', topic_status: 'not_started' });
  }
  if (request.method() === 'POST' && url.pathname === '/library/batches') {
    batches.push(request.postDataJSON());
    return json({ batchId: `batch-${batches.length}`, topicId: null, status: 'confirmed', items: [] });
  }
  return json([]);
});
try {
  await page.goto(`${process.env.FOCUS_TEST_URL || 'http://127.0.0.1:5178'}/library`);
  // Refresh after the development StrictMode mount/cleanup cycle.
  await page.getByRole('link', { name: '设置', exact: true }).click();
  await page.getByRole('link', { name: '知识库', exact: true }).click();
  await page.getByRole('button', { name: /^架构探索/ }).waitFor();
  await page.getByRole('button', { name: '上传', exact: true }).first().click();
  const dialog = page.locator('.workspace-upload'), topic = dialog.getByRole('combobox', { name: '专题', exact: true });
  const checkbox = dialog.getByRole('checkbox', { name: '仅解析入库', exact: true });
  assert.equal(await checkbox.count(), 0);
  await dialog.getByRole('button', { name: '展开已有专题' }).click();
  assert.equal(await dialog.getByRole('option').count(), 3);
  await page.screenshot({ path: `${output}/upload-desktop-options.png` });
  await dialog.getByRole('option', { name: '架构探索', exact: true }).click();
  assert.equal(await topic.inputValue(), '架构探索');
  await dialog.getByLabel('上传材料').setInputFiles({ name: 'paper.html', mimeType: 'text/html', buffer: Buffer.from('<html>test</html>') });
  await page.screenshot({ path: `${output}/upload-desktop.png` });
  await dialog.getByRole('button', { name: '开始解析并生成博客', exact: true }).click();
  await dialog.waitFor({ state: 'hidden' });
  assert.equal(staged.at(-1), '架构探索');
  assert.equal(batches.at(-1).generateBlog, true);

  await page.getByRole('group', { name: '专题', exact: true }).getByRole('button', { name: /^架构探索/ }).click();
  await page.getByRole('button', { name: '上传', exact: true }).first().click();
  assert.equal(await topic.inputValue(), '架构探索');
  await dialog.getByRole('button', { name: '取消', exact: true }).click();
  await page.getByRole('group', { name: '专题', exact: true }).getByRole('button', { name: /^全部/ }).click();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: '上传', exact: true }).first().click();
  assert.equal(await checkbox.count(), 0);
  await dialog.getByRole('button', { name: '展开已有专题' }).click();
  await topic.press('ArrowDown'); await topic.press('ArrowDown'); await topic.press('ArrowDown'); await topic.press('Enter');
  assert.equal(await topic.inputValue(), '编译');
  await topic.fill('新专题');
  await topic.press('Escape');
  assert.equal(await dialog.isVisible(), true);
  await dialog.getByRole('button', { name: '展开已有专题' }).click();
  assert.equal(await dialog.getByRole('option').count(), 3);
  await dialog.getByRole('option', { name: '不关联专题' }).click();
  const narrow = await dialog.boundingBox();
  assert.ok(narrow.x >= 0 && narrow.x + narrow.width <= 390);
  assert.equal(await dialog.evaluate(el => el.scrollWidth > el.clientWidth), false);
  const field = await topic.boundingBox();
  const toggle = await dialog.getByRole('button', { name: '展开已有专题' }).boundingBox();
  assert.ok(toggle.height >= 44 && toggle.width >= 44);
  assert.ok(toggle.y >= field.y && toggle.y + toggle.height <= field.y + field.height);
  assert.equal(toggle.y + toggle.height / 2, field.y + field.height / 2);
  await dialog.getByLabel('上传材料').setInputFiles({ name: 'with-blog.html', mimeType: 'text/html', buffer: Buffer.from('<html>test</html>') });
  await page.screenshot({ path: `${output}/upload-mobile.png` });
  await dialog.getByRole('button', { name: '开始解析并生成博客', exact: true }).click();
  await dialog.waitFor({ state: 'hidden' });
  assert.equal(staged.at(-1), null);
  assert.equal(batches.at(-1).generateBlog, true);
  const previous = batches.length;
  await page.getByRole('button', { name: '上传', exact: true }).first().click();
  await topic.fill('原文');
  const link = dialog.getByPlaceholder('粘贴 arXiv、文章或博客链接');
  await link.fill('https://example.org/login');
  await dialog.getByRole('button', { name: '核验并导入' }).click();
  await dialog.getByRole('alert').filter({ hasText: '登录' }).waitFor();
  assert.equal(batches.length, previous);
  assert.equal(await dialog.locator('input[type=file]').count(), 0);
  assert.equal(await topic.inputValue(), '原文');
  await link.fill('https://go.dev/blog/maps');
  await link.press('Enter');
  await dialog.getByRole('status').filter({ hasText: '模型正在核验正文和标题' }).waitFor();
  assert.equal(batches.length, previous);
  assert.equal(await link.isDisabled(), true);
  assert.equal(await dialog.evaluate(el => el.scrollWidth > el.clientWidth), false);
  await page.screenshot({ path: `${output}/upload-mobile-link.png` });
  releaseLink();
  await dialog.waitFor({ state: 'hidden' });
  assert.deepEqual(links, ['https://example.org/login', 'https://go.dev/blog/maps'].map(url => ({ url, topicTitle: '原文' })));
  assert.equal(batches.length, previous + 1);
  assert.deepEqual(batches.at(-1).itemIds, ['verified']);
  assert.equal(batches.at(-1).prepareReading, true);
  assert.deepEqual(errors, []);
  console.log('PASS desktop and mobile uploads, topic selection, keyboard controls, link rejection and verified batch scope');
} catch (error) {
  console.log(await page.locator('body').innerText());
  console.log(errors);
  throw error;
} finally { releaseLink(); await browser.close(); }
