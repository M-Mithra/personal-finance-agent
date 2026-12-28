#!/usr/bin/env node
// Drive the web UI like a user and screenshot the key states.
//
// Uses the locally installed Google Chrome through the DevTools protocol
// (Node's built-in WebSocket; no Playwright or other packages). Start the
// server first, then:
//
//   uv run personal-finance-agent serve --port 8765 &
//   node scripts/ui_screenshots.mjs [--url http://localhost:8765] [--out dir] [--only spending|tax]
//
// States captured (synthetic sample data only):
//   1-desktop-answer.png     sample data, a question asked, "Show the work" open
//   2-desktop-statement-dark.png  reconciled PDF statement loaded, dark theme
//   3-desktop-failure.png    a statement that doesn't reconcile, uploaded via the file picker
//   4-phone.png              390px phone emulation, full page
//   5-tax-desktop.png        Tax tab: India example loaded via the button, a tax question asked
//   6-tax-full-dark.png      the whole tax review, dark theme, full page
//   7-tax-phone.png          the tax review at 390px, full page
// The server is reset to the sample data afterwards.

import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync, mkdirSync, existsSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, arg, i, all) =>
  arg.startsWith("--") ? [...acc, [arg.slice(2), all[i + 1]]] : acc, []));
const BASE = (args.url ?? "http://localhost:8765").replace(/\/$/, "");
const OUT = resolve(args.out ?? "ui-screenshots");
const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const CHROME = process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(path, init) {
  const response = await fetch(BASE + path, init);
  if (!response.ok && response.status !== 422) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

async function launchChrome() {
  const profile = mkdtempSync(join(tmpdir(), "pfa-chrome-"));
  const chrome = spawn(CHROME, ["--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
    "--no-default-browser-check", `--user-data-dir=${profile}`, "--remote-debugging-port=0", "about:blank"],
  { stdio: "ignore" });
  const portFile = join(profile, "DevToolsActivePort");
  for (let i = 0; i < 100 && !existsSync(portFile); i++) await sleep(100);
  const [port] = readFileSync(portFile, "utf8").split("\n");
  const target = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" })).json();
  return { chrome, profile, wsUrl: target.webSocketDebuggerUrl };
}

function connect(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      const { resolve, reject } = pending.get(message.id);
      pending.delete(message.id);
      message.error ? reject(new Error(message.error.message)) : resolve(message.result);
    }
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const messageId = ++id;
    pending.set(messageId, { resolve, reject });
    ws.send(JSON.stringify({ id: messageId, method, params }));
  });
  return new Promise((resolve) => { ws.onopen = () => resolve({ send, close: () => ws.close() }); });
}

async function main() {
  mkdirSync(OUT, { recursive: true });
  await api("/api/health");
  const { chrome, profile, wsUrl } = await launchChrome();
  const cdp = await connect(wsUrl);
  const { send } = cdp;
  await send("Page.enable");
  await send("DOM.enable");
  await send("Runtime.enable");

  const evaluate = async (expression) =>
    (await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true })).result.value;
  const waitFor = async (expression, label, timeout = 15000) => {
    for (const start = Date.now(); Date.now() - start < timeout; await sleep(100)) {
      if (await evaluate(`Boolean(${expression})`)) return;
    }
    throw new Error(`timed out waiting for ${label}`);
  };
  const viewport = (width, height, mobile = false) => send("Emulation.setDeviceMetricsOverride",
    { width, height, deviceScaleFactor: mobile ? 2 : 1, mobile });
  const open = async (query = "") => {
    await send("Page.navigate", { url: `${BASE}/${query}` });
    await waitFor(`document.querySelector('.kpi-hero .kpi-value') && !document.querySelector('.kpi-hero .skeleton')`, "overview");
    await sleep(300);
  };
  const shot = async (name, fullPage = false) => {
    const params = { format: "png" };
    if (fullPage) {
      const { cssContentSize } = await send("Page.getLayoutMetrics");
      params.captureBeyondViewport = true;
      params.clip = { x: 0, y: 0, width: cssContentSize.width, height: cssContentSize.height, scale: 1 };
    }
    const { data } = await send("Page.captureScreenshot", params);
    writeFileSync(join(OUT, name), Buffer.from(data, "base64"));
    console.log(`wrote ${join(OUT, name)}`);
  };

  const askByTyping = async (question) => {
    await evaluate(`(() => {
      const box = document.querySelector('#question');
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      setter.call(box, ${JSON.stringify(question)});
      box.dispatchEvent(new Event('input', { bubbles: true }));
      box.form.requestSubmit();
    })()`);
    await waitFor(`document.querySelector('.answer')`, "answer");
  };
  const openTax = async (query) => {
    await send("Page.navigate", { url: `${BASE}/?view=tax&${query}` });
    await waitFor(`document.querySelector('.tax-sheet') || document.querySelector('.empty .button-primary')`, "tax view");
    await sleep(300);
  };

  try {
    if (args.only !== "tax") await spendingStates();
    if (args.only !== "spending") await taxStates();
  } finally {
    await api("/api/dataset/sample", { method: "POST" }).catch(() => {});
    cdp.close();
    chrome.kill();
    await sleep(300);
    rmSync(profile, { recursive: true, force: true });
  }

  async function taxStates() {
    // 5. Press "Try the India example" like a user, then ask a tax question.
    await api("/api/dataset/sample", { method: "POST" });
    await viewport(1440, 1000);
    await openTax("theme=light");
    await evaluate(`[...document.querySelectorAll('button')].find((b) => b.textContent.includes('Try the India example')).click()`);
    await waitFor(`document.querySelector('.tax-sheet')`, "tax review");
    await askByTyping("Which ITR should I file?");
    await sleep(400);
    await shot("5-tax-desktop.png");

    // 6. The whole review, dark.
    await openTax("theme=dark");
    await waitFor(`document.querySelector('.tax-sheet')`, "tax review");
    await shot("6-tax-full-dark.png", true);

    // 7. Phone.
    await viewport(390, 844, true);
    await openTax("theme=light");
    await waitFor(`document.querySelector('.tax-sheet')`, "tax review");
    await shot("7-tax-phone.png", true);
  }

  async function spendingStates() {
    // 1. Ask a question by typing it, then open "Show the work".
    await api("/api/dataset/sample", { method: "POST" });
    await viewport(1440, 1000);
    await open("?theme=light");
    await evaluate(`(() => {
      const box = document.querySelector('#question');
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      setter.call(box, 'Why did my September spending change?');
      box.dispatchEvent(new Event('input', { bubbles: true }));
      box.form.requestSubmit();
    })()`);
    await waitFor(`document.querySelector('.answer details.work')`, "answer");
    await evaluate(`document.querySelector('.answer details.work').open = true`);
    await sleep(300);
    await shot("1-desktop-answer.png");

    // 2. A reconciled PDF statement, dark theme.
    await api("/api/dataset/upload", { method: "POST", headers: { "X-Filename": "statement.pdf" },
      body: readFileSync(join(REPO, "data/sample/statement.pdf")) });
    await open("?theme=dark&month=2025-08");
    await shot("2-desktop-statement-dark.png");

    // 3. Upload a broken statement through the file picker, like a user.
    await open("?theme=light");
    const { root } = await send("DOM.getDocument");
    const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: "input[type=file]" });
    await send("DOM.setFileInputFiles", { nodeId, files: [join(REPO, "data/sample/statement_broken.pdf")] });
    await waitFor(`document.querySelector('.alert-bad')`, "failure panel");
    await evaluate(`document.querySelector('.alert-bad').scrollIntoView({ block: 'center' })`);
    await sleep(300);
    await shot("3-desktop-failure.png");

    // 4. Phone.
    await api("/api/dataset/sample", { method: "POST" });
    await viewport(390, 844, true);
    await open("?theme=light");
    await shot("4-phone.png", true);
  }
}

main().catch((error) => { console.error(error.message); process.exit(1); });
