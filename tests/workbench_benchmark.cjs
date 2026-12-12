// Called by workbench_benchmark.py with a loopback-only disposable Workbench.
const { chromium } = require("playwright");

async function measure() {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH });
  try {
    for (let pair = 0; pair < Number(process.argv[3]); pair++) {
      const context = await browser.newContext();
      const page = await context.newPage();
      const cdp = await context.newCDPSession(page);
      await cdp.send("Performance.enable");
      await page.addInitScript(() => {
        window.longTasks = [];
        new PerformanceObserver(list => {
          for (const entry of list.getEntries()) window.longTasks.push(Math.round(entry.duration));
        }).observe({ type: "longtask", buffered: true });
      });
      for (const cache of ["fresh", "repeat"]) {
        await page.goto("http://127.0.0.1:" + process.argv[2] + "/reading", { waitUntil: "domcontentloaded" });
        await page.waitForFunction(() => {
          const el = document.querySelector(".source-original");
          return el && el.innerText.length > 500 && el.getBoundingClientRect().height > 0;
        }, null, { timeout: 15000 });
        const visible = await page.evaluate(() => Math.round(performance.now()));
        const { metrics: counters } = await cdp.send("Performance.getMetrics");
        const durations = Object.fromEntries(counters
          .filter(c => ["ScriptDuration", "LayoutDuration", "RecalcStyleDuration", "TaskDuration"].includes(c.name))
          .map(c => [c.name, Math.round(1000 * c.value)]));
        await page.waitForTimeout(1200);
        const metrics = await page.evaluate(() => {
          const entries = performance.getEntriesByType("resource");
          const lists = ["/library/sources", "/library/topics", "/library/inbox", "/library/batches"];
          const response = entries.find(e => new URL(e.name).pathname.endsWith("/document"));
          const article = document.querySelector(".source-original article");
          return {
            document_ms: Math.round(response?.duration ?? 0),
            document_end_ms: response ? Math.round(response.responseEnd) : null,
            source_blocks: article?.querySelectorAll("[data-source-line]").length,
            math: article?.querySelectorAll(".katex").length,
            list_calls: entries.filter(e => lists.includes(new URL(e.name).pathname)).length,
            js_bytes: entries.filter(e => e.name.endsWith(".js") && e.transferSize)
              .reduce((total, e) => total + e.encodedBodySize, 0),
            longest_task_ms: Math.max(0, ...window.longTasks),
          };
        });
        console.log(JSON.stringify({ pair, cache, visible_ms: visible, ...metrics, ...durations }));
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
}

measure().catch(error => { console.error(error); process.exitCode = 1; });
