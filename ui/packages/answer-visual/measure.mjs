import assert from "node:assert/strict";
import { gzipSync } from "node:zlib";
import { build } from "vite";
import { fileURLToPath } from "node:url";
const reader = fileURLToPath(
  new URL("../../apps/standalone/", import.meta.url),
);
const component = fileURLToPath(
  new URL("./src/AnswerVisual.tsx", import.meta.url),
);

async function measure(enabled) {
  const { output } = await build({
    root: reader,
    logLevel: "error",
    configFile: reader + "vite.config.ts",
    plugins: enabled
      ? [
          {
            name: "measure-answer-visual",
            enforce: "pre",
            transform(code, id) {
              if (id !== reader + "src/main.tsx") return;
              const marker = "<App />";
              assert.ok(code.includes(marker), "reader entry mount");
              return (
                "import {AnswerVisual} from " +
                JSON.stringify(component) +
                ";\n" +
                code.replace(
                  marker,
                  "<AnswerVisual {...window.__answerVisualProbe}><App /></AnswerVisual>",
                )
              );
            },
          },
        ]
      : [],
    build: { write: false },
  });
  const chunks = output.filter((file) => file.type === "chunk");
  const byName = new Map(chunks.map((chunk) => [chunk.fileName, chunk]));
  const initial = new Set();
  function visit(chunk) {
    if (initial.has(chunk)) return;
    initial.add(chunk);
    for (const name of chunk.imports) visit(byName.get(name));
  }
  visit(chunks.find((chunk) => chunk.isEntry));
  const size = (list) =>
    list.reduce((sum, chunk) => sum + gzipSync(chunk.code).length, 0);
  return {
    initial: size([...initial]),
    async: size(chunks.filter((c) => !initial.has(c))),
  };
}
const off = await measure(false);
const on = await measure(true);
const delta = {
  initial: on.initial - off.initial,
  async: on.async - off.async,
};
console.log({ off, on, delta });
assert.ok(
  delta.initial <= 10 * 1024 && delta.async <= 150 * 1024,
  "gzip budget",
);
