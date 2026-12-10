// The engine runs in this worker so a statement never blocks the page.
// Boot: load the WebAssembly build, open an in-memory store.
// The page then sends a script (the seed) once, and statements after that.

import init, { RelateDb } from "./wasm/relate.js";

let db = null;
const ready = (async () => {
  await init();
  db = new RelateDb();
  return db;
})();

self.onmessage = async (event) => {
  const { id, type, statement, params, script } = event.data;
  try {
    const handle = await ready;
    if (type === "boot") {
      const envelope = JSON.parse(handle.execute("RETURN 1 AS ok", null));
      self.postMessage({ id, ok: true, payload: envelope });
      return;
    }
    if (type === "script") {
      const envelopes = handle.executeScript(script, null);
      const failed = envelopes.find((text) => JSON.parse(text).error);
      if (failed) throw new Error(JSON.parse(failed).error);
      self.postMessage({ id, ok: true, payload: { statements: envelopes.length } });
      return;
    }
    const envelope = JSON.parse(handle.execute(statement, params ? JSON.stringify(params) : null));
    self.postMessage({ id, ok: true, payload: envelope });
  } catch (error) {
    self.postMessage({ id, ok: false, error: String((error && error.message) || error) });
  }
};
