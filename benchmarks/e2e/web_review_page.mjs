// Copyright (C) 2026 CARROLAGGI Xavier
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// The JavaScript of the web review pages, run in Chromium (D-092): the REAL
// pages main.py serves (render_review_pages.py), the server mocked at the
// network level. The whole web generation depends on it since D-092 (fetch,
// message above the review, review kept on an error), and the term tool and
// the keyboard access live in it.
//
// No dependency: the Chromium of the pinned Playwright image, driven through
// the DevTools protocol with Node's own WebSocket and fetch. Run by
// web_review_page.sh. Exit code 1 on any failure. Synthetic values only.

import { spawn } from "node:child_process";
import fs from "node:fs";

const PAGES = process.argv[2];
const CHROME = process.env.CHROME ?? "/ms-playwright/chromium-1243/chrome-linux64/chrome";
const PORT = 9333;
const failures = [];
const ok = (cond, what) => {
  console.log(`${cond ? "[OK]" : "[ÉCHEC]"} ${what}`);
  if (!cond) failures.push(what);
};
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// --- a minimal DevTools client ----------------------------------------------------------------

const chrome = spawn(
  CHROME,
  [
    "--headless=new",
    "--no-sandbox",
    "--disable-gpu",
    "--no-first-run",
    `--remote-debugging-port=${PORT}`,
    "--user-data-dir=/tmp/chrome-profile",
    "about:blank",
  ],
  { stdio: "ignore" },
);
let target = null;
for (let i = 0; i < 100 && target === null; i++) {
  try {
    const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
    target = list.find((t) => t.type === "page") ?? null;
  } catch {
    await sleep(100);
  }
}
if (target === null) throw new Error("Chromium did not start");
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  socket.onopen = resolve;
  socket.onerror = reject;
});
let nextId = 0;
const pending = new Map();
const listeners = new Map();
socket.onmessage = (message) => {
  const data = JSON.parse(message.data);
  if (data.id !== undefined) {
    const { resolve, reject } = pending.get(data.id);
    pending.delete(data.id);
    if (data.error) reject(new Error(`${data.error.message}`));
    else resolve(data.result);
  } else (listeners.get(data.method) ?? []).forEach((listener) => listener(data.params));
};
const send = (method, params = {}) =>
  new Promise((resolve, reject) => {
    const id = ++nextId;
    pending.set(id, { resolve, reject });
    socket.send(JSON.stringify({ id, method, params }));
  });
const on = (method, listener) => listeners.set(method, [...(listeners.get(method) ?? []), listener]);

/** Evaluates an expression in the page (awaited), its value returned. */
async function page(expression) {
  const { result, exceptionDetails } = await send("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (exceptionDetails) throw new Error(`${exceptionDetails.text} ${exceptionDetails.exception?.description ?? ""}`);
  return result.value;
}
/** Waits for an expression to be true (failed once by hand before being trusted). */
async function until(expression, what, timeoutMs = 5000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    if (await page(expression)) return true;
    await sleep(50);
  }
  ok(false, `attente : ${what}`);
  return false;
}
/** A real key press (keyDown, keyUp) on the focused element. */
async function key(name) {
  const keys = { Enter: ["Enter", "Enter", 13, "\r"], Space: [" ", "Space", 32, " "] };
  const [keyValue, code, keyCode, text] = keys[name];
  await send("Input.dispatchKeyEvent", { type: "keyDown", key: keyValue, code, windowsVirtualKeyCode: keyCode, text });
  await send("Input.dispatchKeyEvent", { type: "keyUp", key: keyValue, code, windowsVirtualKeyCode: keyCode });
}

// --- the mocked server ---------------------------------------------------------------------------

const BLOCKS = [
  "Patient Camille Martin, référence Kélorn Vexit.",
  "Rappel : KÉLORN VEXIT, vu par Camille Martin (Kélorn Vexit).",
];
const occurrences = (needles) =>
  BLOCKS.flatMap((text, block) =>
    needles.flatMap((needle) => {
      const out = [];
      for (let i = text.indexOf(needle); i !== -1; i = text.indexOf(needle, i + 1)) {
        const id = `${block}${String(i).padStart(11, "0")}`;
        out.push({ id, block, start: i, end: i + needle.length, start_utf16: i, end_utf16: i + needle.length });
      }
      return out;
    }),
  );
const TERMS = {
  "Kélorn Vexit": { term_id: "aaaaaaaaaaaa", count: 3, hidden: 0, objects: [0], occurrences: occurrences(["Kélorn Vexit", "KÉLORN VEXIT"]) },
  Martin: { term_id: "bbbbbbbbbbbb", count: 2, hidden: 0, objects: [], occurrences: occurrences(["Martin"]) },
};
const seen = { terms: [], finalize: [] };
let finalizeAnswers = [];
on("Fetch.requestPaused", async ({ requestId, request }) => {
  const url = new URL(request.url);
  const reply = (status, contentType, body) =>
    send("Fetch.fulfillRequest", {
      requestId,
      responseCode: status,
      responseHeaders: [{ name: "Content-Type", value: contentType }],
      body: Buffer.from(body).toString("base64"),
    });
  if (url.pathname.startsWith("/review-")) return reply(200, "text/html; charset=utf-8", fs.readFileSync(`${PAGES}${url.pathname}.html`));
  if (url.pathname.startsWith("/api/terms/")) {
    seen.terms.push({ url: request.url, body: request.postData, type: request.headers["Content-Type"] });
    const found = TERMS[JSON.parse(request.postData ?? "{}").term];
    if (found) return reply(200, "application/json", JSON.stringify(found));
    return reply(400, "application/json", JSON.stringify({ detail: "Ce texte n'apparaît pas dans le document." }));
  }
  if (url.pathname === "/api/finalize") {
    seen.finalize.push(request.postData ?? "");
    const [status, body] = finalizeAnswers.shift() ?? [200, '<html><body><p id="result">RÉSULTAT</p></body></html>'];
    return reply(status, status === 200 ? "text/html" : "application/json", body);
  }
  if (url.pathname.startsWith("/api/preview_image/")) return reply(404, "text/plain", "");
  return reply(404, "text/plain", "");
});
await send("Fetch.enable", { patterns: [{ urlPattern: "https://app.test/*" }] });
await send("Runtime.enable");
on("Runtime.exceptionThrown", ({ exceptionDetails }) => ok(false, `exception dans la page : ${exceptionDetails.text}`));

async function open(kind) {
  await send("Page.navigate", { url: `https://app.test/review-${kind}` });
  await until("document.readyState === 'complete' && !!document.getElementById('finalize-form')", `page ${kind} chargée`);
}
const field = (body, name) => new RegExp(`name="${name}"\\r\\n\\r\\n([^\\r]*)`).exec(body)?.[1];
const select = (block, needle) =>
  page(`(() => {
    const walker = document.createTreeWalker(document.querySelector('[data-block="${block}"]'), NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode, at = node.data.indexOf(${JSON.stringify(needle)});
      if (at === -1) continue;
      const range = document.createRange();
      range.setStart(node, at); range.setEnd(node, at + ${needle.length});
      getSelection().removeAllRanges(); getSelection().addRange(range);
      return true;
    }
    return false;
  })()`);
const blockText = (block) =>
  page(`Array.from(document.querySelector('[data-block="${block}"]').childNodes)
          .filter(n => !(n.classList && n.classList.contains('doc-block-label'))).map(n => n.textContent).join('')`);
const count = (selector) => page(`document.querySelectorAll(${JSON.stringify(selector)}).length`);
const attr = (selector, name) => page(`document.querySelector(${JSON.stringify(selector)})?.getAttribute(${JSON.stringify(name)})`);
const focus = (selector) => page(`(document.querySelector(${JSON.stringify(selector)}).focus(), document.activeElement.matches(${JSON.stringify(selector)}))`);
const click = (selector) => page(`document.querySelector(${JSON.stringify(selector)}).click()`);

// --- DOCX review: the term tool (D-092) --------------------------------------------------------

await open("docx");
await click("#add-term");
ok((await page("document.getElementById('term-status').textContent")).includes("Sélectionnez"), "sans sélection : message");
ok(await select(0, "Kélorn Vexit"), "sélection du texte");
await click("#add-term");
await until("document.querySelectorAll('.term-occurrence').length === 3", "3 occurrences surlignées");
ok(
  JSON.parse(seen.terms[0].body).term === "Kélorn Vexit" && !seen.terms[0].url.includes("K") && seen.terms[0].type === "application/json",
  "terme dans le corps JSON, jamais dans l'URL",
);
const listed = await page("document.getElementById('term-list').textContent");
ok(listed.includes("3 occurrence"), "nombre affiché");
ok(listed.includes("graphique"), "rappel du graphique");
ok((await blockText(0)) === BLOCKS[0] && (await blockText(1)) === BLOCKS[1], "texte des blocs inchangé");
await click(".term-occurrence");
ok((await count(".term-occurrence.excluded")) === 1, "une occurrence décochée à la souris");
await click(".term-occurrence");

// Keyboard (RGAA): occurrences, detected zones.
ok((await attr(".term-occurrence", "role")) === "checkbox", "occurrence : case à cocher");
ok(await focus(".term-occurrence"), "occurrence : focus");
await key("Space");
ok((await attr(".term-occurrence", "aria-checked")) === "false", "occurrence : Espace la décoche, état annoncé");
await key("Enter");
ok((await attr(".term-occurrence", "aria-checked")) === "true", "occurrence : Entrée la recoche");
ok(await focus(".text-detection"), "zone détectée : focus");
await key("Space");
ok(
  (await attr(".text-detection", "aria-checked")) === "false" && (await count(".text-detection.excluded")) === 2,
  "zone détectée : Espace la décoche, avec son groupe",
);
await key("Enter");
ok((await count(".text-detection.excluded")) === 0, "zone détectée : Entrée la recoche");

// A term inside a detection: the click toggles the occurrence, not the zone; the keyboard toggles both.
await select(0, "Martin");
await click("#add-term");
await until('document.querySelectorAll(\'.term-occurrence[data-term="bbbbbbbbbbbb"]\').length === 2', "occurrence dans une zone");
const inner = '.text-detection .term-occurrence[data-term="bbbbbbbbbbbb"]';
ok((await count(inner)) === 2 && (await attr(inner, "tabindex")) === null, "occurrence dans une zone : sans focus propre");
await click(inner);
ok((await count(".text-detection.excluded")) === 0, "le clic sur l'occurrence ne décoche pas la zone");
await click(inner);
await focus(".text-detection");
await key("Space");
ok((await count(`${inner}.excluded`)) === 2, "au clavier, l'occurrence suit sa zone");
await key("Space");
ok((await count(`${inner}.excluded`)) === 0, "et revient avec elle");
await page("document.querySelectorAll('#term-list li')[1].querySelector('button').click()");
ok((await count('.term-occurrence[data-term="bbbbbbbbbbbb"]')) === 0 && (await blockText(0)) === BLOCKS[0], "terme annulé, texte rétabli");
await select(1, "vu par");
await click("#add-term");
await until("document.getElementById('term-status').textContent.includes('apparaît')", "texte introuvable : message du serveur");

// The chart: kept, it asks for the confirmation because of the term.
await click(".docx-object-remove");
ok(await page("!document.querySelector('.docx-object-confirm[data-term-only=\"1\"]').hidden"), "graphique conservé : confirmation demandée");
await click("#finalize-form button");
await sleep(200);
ok(seen.finalize.length === 0, "sans confirmation : rien n'est envoyé");
await click(".docx-object-confirm input");
await click(".term-occurrence");

// A 500: message above the review, the review kept, then a second try.
finalizeAnswers = [[500, JSON.stringify({ detail: "MESSAGE-500" })]];
await click("#finalize-form button");
await until("!document.getElementById('finalize-error').hidden", "erreur 500 affichée");
ok((await page("document.getElementById('finalize-error').textContent")) === "MESSAGE-500", "erreur 500 : message du serveur");
ok((await count(".term-occurrence")) === 3 && (await count(".term-occurrence.excluded")) === 1, "révision conservée après l'erreur");
ok(await page("document.querySelector('.docx-object-confirm input').checked"), "confirmation conservée");
ok(!(await page("document.querySelector('#finalize-form button').disabled")), "bouton de nouveau utilisable");
await click("#finalize-form button");
await until("!!document.getElementById('result')", "seconde tentative : page de résultat");
const sent = seen.finalize[1] ?? "";
ok(field(sent, "manual_term_ids") === "aaaaaaaaaaaa", "identifiant du terme envoyé");
ok(field(sent, "kept_object_ids") === "0" && field(sent, "confirmed_object_ids") === "0", "objet conservé et confirmé");
ok((field(sent, "excluded_term_occurrence_ids") ?? "").split(",").length === 1, "une occurrence exclue envoyée");
ok(!sent.includes("Kélorn") && !sent.includes("KÉLORN"), "le terme n'est pas renvoyé à la génération");

// --- PDF review: zones and drawn zones at the keyboard, errors kept ---------------------------

seen.finalize = [];
await open("pdf");
ok((await attr(".detection", "role")) === "checkbox" && (await attr(".detection", "aria-label")) === "PERSON", "zone PDF : case nommée");
ok(await focus(".detection"), "zone PDF : focus");
await key("Enter");
ok((await attr(".detection", "aria-checked")) === "false", "zone PDF : Entrée la décoche, état annoncé");
await key("Space");
ok((await attr(".detection", "aria-checked")) === "true", "zone PDF : Espace la recoche");
await page("toggleManualMode()");
await page(`(() => {
  const container = document.querySelector('.page-container');
  const box = container.getBoundingClientRect();
  const at = (type, x, y) => container.dispatchEvent(new MouseEvent(type, {bubbles: true, clientX: box.left + x, clientY: box.top + y}));
  at('mousedown', 300, 400); at('mousemove', 380, 440); at('mouseup', 380, 440);
})()`);
ok((await count(".manual-zone")) === 1 && (await attr(".manual-zone", "role")) === "button", "zone tracée : bouton");
ok(await focus(".manual-zone"), "zone tracée : focus");
await key("Enter");
ok((await count(".manual-zone")) === 0, "zone tracée : Entrée la retire");
finalizeAnswers = [[400, JSON.stringify({ detail: "MESSAGE-400" })]];
await page("document.querySelector('.detection').click()");
await click("#finalize-form button");
await until("!document.getElementById('finalize-error').hidden", "refus affiché sur la page PDF");
ok((await count(".detection.excluded")) === 1, "page PDF : révision conservée après un refus");

socket.close();
chrome.kill();
console.log(`${failures.length} échec(s)`);
process.exit(failures.length ? 1 : 0);
