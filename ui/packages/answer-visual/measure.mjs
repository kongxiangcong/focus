import assert from "node:assert/strict";
import { gzipSync } from "node:zlib";
import { build } from "vite";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
const reader = fileURLToPath(
  new URL("../../apps/standalone/", import.meta.url),
);
const baseline = process.argv[2];
assert.ok(baseline, "Pass a pre-feature checkout (a93bcc3) with frozen dependencies installed");

async function measure(root) {
  const { output } = await build({
    root,
    logLevel: "error",
    configFile: resolve(root, "vite.config.ts"),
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
const off = await measure(resolve(baseline, "ui/apps/standalone"));
const on = await measure(reader);
const delta = {
  initial: on.initial - off.initial,
  async: on.async - off.async,
};
console.log({ off, on, delta });
assert.ok(
  delta.initial <= 10 * 1024 && delta.async <= 150 * 1024,
  "gzip budget",
);
