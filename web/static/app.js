// DocBones web UI: same flow as the Gradio app (summon a document, pick a costume, run a task).
(() => {
  "use strict";
  const $ = (sel) => document.querySelector(sel);
  const state = { docId: "", last: {} }; // last result JSON per costume, for *_check tasks

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const human = (s) => s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

  async function call(url, options) {
    const res = await fetch(url, options);
    let data = null;
    try { data = await res.json(); } catch { /* not JSON */ }
    if (!res.ok) throw new Error((data && data.detail) || `HTTP ${res.status}`);
    return data;
  }
  const postJSON = (url, body) => call(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const errorCard = (title, detail) =>
    `<div class="db-result db-error"><h4>${esc(title)}</h4><p>${esc(detail)}</p></div>`;
  const reading = (title, hint) =>
    `<div class="db-result"><div class="db-reading"><div><p><b>${esc(title)}</b></p>` +
    `<p class="db-hint">${esc(hint)}</p></div></div></div>`;

  // ------------------------------------------------------------------ documents
  async function ingest(promise, label) {
    const card = $("#doc-card");
    card.innerHTML = reading(`Summoning ${label}…`, "Reading, OCR and indexing the pages.");
    document.querySelectorAll(".db-samples .db-btn").forEach((b) => (b.disabled = true));
    try {
      const data = await promise;
      state.docId = data.doc_id || "";
      card.innerHTML = data.html;
    } catch (err) {
      state.docId = "";
      card.innerHTML = errorCard(`Could not read ${label}`, err.message);
    } finally {
      document.querySelectorAll(".db-samples .db-btn").forEach((b) => (b.disabled = false));
    }
  }

  function uploadFile(file) {
    if (!file) return;
    if (file.size > 4 * 1024 * 1024) {
      $("#doc-card").innerHTML = errorCard("File too large", "The online demo accepts files up to 4 MB.");
      return;
    }
    const form = new FormData();
    form.append("file", file);
    ingest(call("/api/ui/upload", { method: "POST", body: form }), file.name);
  }

  const drop = $("#drop");
  $("#file").addEventListener("change", (e) => uploadFile(e.target.files[0]));
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, () => drop.classList.add("over")));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));

  // ------------------------------------------------------------------ ask
  $("#ask-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const out = $("#ask-out");
    const question = $("#ask-box").value.trim();
    if (!state.docId) { out.innerHTML = errorCard("No document yet", "Upload a file or pick a sample first."); return; }
    if (!question) { out.innerHTML = errorCard("Type a question", "For example: how long does the contract last?"); return; }
    out.innerHTML = reading("Searching the document…", "Answers cite the page they come from.");
    try { out.innerHTML = (await postJSON("/api/ui/ask", { doc_id: state.docId, question })).html; }
    catch (err) { out.innerHTML = errorCard("Could not answer", err.message); }
  });

  // ------------------------------------------------------------------ costumes
  function costumePanel(pack, index) {
    const panel = document.createElement("div");
    panel.id = `panel-${pack.name}`;
    panel.setAttribute("role", "tabpanel");
    panel.style.setProperty("--costume", pack.color);
    panel.hidden = index !== 0;
    const buttons = pack.tasks.map((t, i) =>
      `<button class="db-btn ${i === 0 ? "primary" : ""}" data-task="${esc(t)}">${esc(human(t))}</button>`).join("");
    panel.innerHTML =
      `<div class="db-costume"><h3>${esc(pack.display_name)}</h3><p>${esc(pack.description)}</p></div>` +
      `<label class="db-label" for="q-${pack.name}">Question or instructions (optional)</label>` +
      `<textarea id="q-${pack.name}" placeholder="Leave empty to run on the whole document"></textarea>` +
      `<div class="db-tasks">${buttons}</div>` +
      `<div class="db-out" aria-live="polite"><div class="db-result"><p class="db-hint">` +
      `Pick a task above. Results cite the page they come from.</p></div></div>` +
      `<details class="db-panel db-raw" style="margin-top:10px"><summary>Raw JSON</summary><pre>{}</pre></details>`;
    panel.querySelectorAll("[data-task]").forEach((btn) =>
      btn.addEventListener("click", () => runTask(pack, btn.dataset.task, panel)));
    return panel;
  }

  async function runTask(pack, task, panel) {
    const out = panel.querySelector(".db-out");
    const raw = panel.querySelector(".db-raw pre");
    if (!state.docId) { out.innerHTML = errorCard("No document yet", "Upload a file or pick a sample first."); return; }
    let question = panel.querySelector("textarea").value.trim();
    if (task.endsWith("_check") && !question) question = state.last[pack.name] || "";
    const buttons = panel.querySelectorAll("[data-task]");
    buttons.forEach((b) => (b.disabled = true));
    out.innerHTML = reading(`${pack.display_name} is summoning ${task.replace(/_/g, " ")}…`,
      "The spirits are reading the pages: this takes a few seconds.");
    try {
      const data = await postJSON("/api/ui/task", { app: pack.name, task, doc_id: state.docId, question });
      out.innerHTML = data.html;
      if (data.raw) {
        raw.textContent = JSON.stringify(data.raw, null, 2);
        state.last[pack.name] = JSON.stringify(data.raw.result);
      }
    } catch (err) {
      out.innerHTML = errorCard(`${human(task)} failed`, err.message);
    } finally {
      buttons.forEach((b) => (b.disabled = false));
    }
  }

  function selectTab(name) {
    document.querySelectorAll(".db-tab").forEach((t) => {
      const on = t.dataset.pack === name;
      t.setAttribute("aria-selected", on);
      t.tabIndex = on ? 0 : -1;
    });
    document.querySelectorAll("[role=tabpanel]").forEach((p) => (p.hidden = p.id !== `panel-${name}`));
  }

  async function init() {
    let config;
    try { config = await call("/api/ui/config"); }
    catch (err) { $("#panels").innerHTML = errorCard("The engine did not start", err.message); return; }
    const samples = $("#samples");
    config.samples.forEach((s) => {
      const b = document.createElement("button");
      b.className = "db-btn small";
      b.textContent = s.label;
      b.addEventListener("click", () =>
        ingest(postJSON(`/api/ui/sample/${encodeURIComponent(s.key)}`, {}), s.label.toLowerCase()));
      samples.appendChild(b);
    });
    const tabs = $("#tabs");
    const panels = $("#panels");
    config.packs.forEach((pack, i) => {
      const tab = document.createElement("button");
      tab.className = "db-tab";
      tab.setAttribute("role", "tab");
      tab.dataset.pack = pack.name;
      tab.style.setProperty("--costume", pack.color);
      tab.textContent = pack.display_name;
      tab.addEventListener("click", () => selectTab(pack.name));
      tabs.appendChild(tab);
      panels.appendChild(costumePanel(pack, i));
    });
    tabs.addEventListener("keydown", (e) => {
      if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      const all = [...tabs.children];
      const at = all.indexOf(document.activeElement);
      const next = all[(at + (e.key === "ArrowRight" ? 1 : all.length - 1)) % all.length];
      selectTab(next.dataset.pack);
      next.focus();
    });
    if (config.packs.length) selectTab(config.packs[0].name);
  }

  init();
})();
