// Use the current jsdom document's storage even when Node exposes its own globals.
if (globalThis.jsdom) {
  for (const key of ["localStorage", "sessionStorage"]) {
    Object.defineProperty(globalThis, key, {
      configurable: true,
      get: () => globalThis.jsdom.window[key],
    });
  }
}
