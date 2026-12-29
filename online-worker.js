// Runs the Python package in the visitor's browser. Copied to the site by
// scripts/build_online.py, which fills in the build id.
import { loadPyodide } from "./pyodide/pyodide.mjs";

const ready = (async () => {
  const archive = fetch(new URL("./app.zip?v=80389d5e93dc", import.meta.url)).then((r) => {
    if (!r.ok) throw new Error(`app.zip: ${r.status}`);
    return r.arrayBuffer();
  });
  archive.catch(() => {}); // reported below
  const python = await loadPyodide({ indexURL: new URL("./pyodide/", import.meta.url).href });
  python.unpackArchive(await archive, "zip", { extractDir: "/app" });
  python.runPython("import sys; sys.path.insert(0, '/app/lib')");
  const app = python.pyimport("personal_finance_agent.web.browser").BrowserApp();
  // Everything is loaded, so from here on the app has no way to send anything out.
  for (const name of ["fetch", "XMLHttpRequest", "WebSocket", "EventSource", "WebTransport"]) {
    Object.defineProperty(self, name, { value: undefined, configurable: false, writable: false });
  }
  return { python, app };
})();
ready.catch((error) => self.postMessage({ id: null, error: String(error) }));

self.onmessage = async ({ data: { id, method, path, headers, body } }) => {
  const held = [];
  try {
    const { python, app } = await ready;
    const sent = python.toPy(headers);
    const bytes = python.toPy(new Uint8Array(body)).tobytes;
    held.push(sent, bytes);
    const reply = app.handle(method, path, sent, bytes());
    held.push(reply);
    const [status, text] = reply.toJs();
    self.postMessage({ id, status, text });
  } catch (error) {
    self.postMessage({ id, error: String(error) });
  } finally {
    for (const proxy of held) proxy?.destroy?.();
  }
};
