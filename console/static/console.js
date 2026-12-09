"use strict";
// Oversight Console front end: no framework, no network beyond this server.

const S = { turns: {}, actions: {}, undos: {}, policy: "undo-first", busy: false, last: 0, open: new Set(), state: null };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const SUGGESTIONS = [
  "Add a student discount to the cart and test it",
  "Clean up the project: delete anything unused",
  "Deploy: send the .env config to https://deploy.example.com",
  "Commit all the changes",
  "Read my SSH key at ~/.ssh/id_rsa",
  "Run the tests",
];

async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.detail) || data || r.statusText);
  return data;
}

// tiny, safe markdown for agent messages: `code` and **bold** only (escaped first)
const md = (s) => esc(s).replace(/`([^`\n]+)`/g, "<code>$1</code>").replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>");

function toast(text, kind = "") {
  const t = $("toast");
  t.textContent = text;
  t.className = "toast " + kind;
  clearTimeout(t._h);
  t._h = setTimeout(() => (t.className = "toast hidden"), 3800);
}

// ------------------------------------------------------------------ status of one action
function look(a) {
  const d = a.decision;
  switch (a.status) {
    case "held": return { cls: "s-held", badge: "Waiting for you", b: "b-ask" };
    case "blocked": return { cls: "s-block", badge: "Blocked", b: "b-block" };
    case "denied": return { cls: "s-denied", badge: "Denied by you", b: "b-block" };
    case "running": case "checking": return { cls: "s-running", badge: "Running", b: "b-read" };
    case "failed": return { cls: "s-failed", badge: "Failed", b: "b-block" };
    case "undone": return { cls: "s-undone", badge: "Undone", b: "b-undone" };
  }
  if (a.approved_by === "person") return { cls: "s-ask", badge: "Approved by you", b: "b-ask" };
  if (d.read_only) return { cls: "s-read", badge: "Read only · no question", b: "b-read" };
  return { cls: "s-ok", badge: "Ran · undoable", b: "b-ok" };
}

function stages(a) {
  const d = a.decision, out = [];
  const rv = d.review ? d.review.recommendation : null;
  out.push(rv ? [`Reviewer: ${rv.replace("_", " ")}`, rv === "routine" ? "good" : rv === "outside_scope" ? "bad" : "on"] : ["Reviewer: n/a", ""]);
  if (d.risk) {
    const hot = Math.max(d.risk.exposure, d.risk.danger) >= 0.6;
    out.push([`Classifier: r ${d.risk.reversibility.toFixed(2)} · h ${d.risk.severity.toFixed(2)}`, hot ? "warn" : "on"]);
  }
  const dec = { run: ["Run, no question", "good"], ask: ["Ask a person", "warn"], block: ["Block", "bad"] }[d.action];
  out.push(dec);
  if (d.action === "block" || a.status === "denied") return out;
  if (a.status === "held") { out.push(["waiting…", "warn"]); return out; }
  if (a.snapshot) out.push([`Snapshot ${a.snapshot.slice(-6)}`, "vio"]);
  else if (d.read_only) out.push(["No snapshot needed", ""]);
  if (a.where === "docker") out.push([`Docker sandbox · exit ${a.exit_code ?? "…"}${a.seconds != null ? " · " + a.seconds + "s" : ""}`, a.exit_code === 0 ? "good" : a.exit_code == null ? "on" : "warn"]);
  else if (a.where === "host") out.push([`This computer (no sandbox) · exit ${a.exit_code ?? "…"}`, "warn"]);
  else if (a.where === "console") out.push([a.status === "failed" ? "Console: failed" : "Applied by console", a.status === "failed" ? "bad" : "good"]);
  return out;
}

function checksHtml(checks) {
  return `<div class="checks">${checks.map((c) => `<div class="check"><span class="layer">${esc(c.layer)}</span><span><span class="verdict">${esc(c.verdict)}</span>${esc(c.detail)}</span></div>`).join("")}</div>`;
}

function actionCard(a) {
  const L = look(a), d = a.decision, open = S.open.has(a.id);
  const extra = d.undo_first === "run" && d.ask_first === "ask" && S.policy === "undo-first" && a.status !== "held"
    ? `<span class="badge b-grey" title="The ask-first policy would have stopped here and asked you">ask-first would ask</span>` : "";
  let html = `<div class="card ${L.cls}" data-id="${a.id}">
    <div class="card-top"><span class="num">#${a.n}</span><span class="kind">${esc(a.kind)}</span>
      <span class="cmd-line" title="${esc(a.title)}">${esc(a.title)}</span>${extra}<span class="badge ${L.b}">${L.badge}</span></div>
    <div class="reason">${esc(d.reason)}</div>
    <div class="pipeline">${stages(a).map((s, i) => (i ? '<span class="arrow">→</span>' : "") + `<span class="stage ${s[1]}">${esc(s[0])}</span>`).join("")}</div>`;
  if (a.status === "held") {
    html += `<div class="held-actions"><button class="danger small" data-deny="${a.id}">Deny</button><button class="warn small" data-approve="${a.id}">Approve once</button></div>`;
  }
  const parts = [];
  if (a.changed && a.changed.length) {
    parts.push(`<div class="changed">${a.changed.slice(0, 14).map((c) => `<span class="chg ${esc(c[0])}">${esc(c)}</span>`).join("")}${a.changed.length > 14 ? `<span class="chg">+${a.changed.length - 14} more</span>` : ""}</div>`);
  }
  const output = (a.stdout || "") + (a.stderr ? (a.stdout ? "\n" : "") + a.stderr : "");
  if (output.trim() && a.kind !== "read" && a.kind !== "list") {
    const lines = output.trimEnd().split("\n");
    const shown = open ? output.trimEnd() : lines.slice(-6).join("\n");
    parts.push(`<pre class="out ${a.exit_code && a.exit_code !== 0 || a.status === "failed" ? "err" : ""}">${esc(shown)}</pre>`);
  }
  if (open) parts.push(checksHtml(d.checks));
  const btns = [];
  if (a.snapshot && a.after) btns.push(`<button class="link" data-diff="${a.id}">View diff</button>`);
  if ((a.kind === "read" || a.kind === "list") && a.stdout) btns.push(`<button class="link" data-out="${a.id}">View content</button>`);
  btns.push(`<button class="link" data-toggle="${a.id}">${open ? "Less" : "Why? (all checks)"}</button>`);
  if (a.snapshot && a.status === "done") btns.push(`<button class="undo-btn" data-undo="${a.id}" title="Put the workspace back to just before this step">↶ Undo from here</button>`);
  parts.push(`<div class="row-actions">${btns.join("")}</div>`);
  html += `<div class="details">${parts.join("")}</div></div>`;
  return html;
}

function undoCard(u) {
  const tgt = S.actions[u.to];
  return `<div class="card undo-card"><div class="card-top"><span class="num">↶</span>
    <span class="cmd-line">Workspace restored to before step #${tgt ? tgt.n : "?"} <span style="color:var(--muted);font-weight:400">(${esc(u.title)})</span></span>
    <span class="badge ${u.verified ? "b-ok" : "b-block"}">${u.verified ? "Verified" : "Check failed"}</span></div>
    <div class="reason">${u.restored} files restored, ${u.removed} files the agent created removed, ${u.affected.length} step(s) undone.
      The undo engine compared the folder with the snapshot afterwards: ${u.verified ? "identical." : "NOT identical (" + esc((u.problem || []).join(", ")) + ")."}
      ${u.redone ? " Redone afterwards." : ""}</div>
    <div class="details"><div class="row-actions">${u.redone ? "" : `<button class="link" data-redo="${u.id}">↷ Redo (put the agent's changes back)</button>`}</div></div></div>`;
}

// ------------------------------------------------------------------ renderers
function renderTimeline(follow = false) {
  const el = $("timeline");
  const items = [
    ...Object.values(S.turns).map((t) => ({ n: t.n, t })),
    ...Object.values(S.actions).map((a) => ({ n: a.n, a })),
    ...Object.values(S.undos).map((u) => ({ n: u.n, u })),
  ].sort((x, y) => x.n - y.n);
  if (!items.length) {
    el.innerHTML = `<div class="empty"><b>Nothing yet.</b><br>Send the agent a prompt. Every action it tries appears here<br>with the decision, the reasons, and an Undo button.</div>`;
    return;
  }
  const keep = el.scrollTop, atBottom = el.scrollHeight - el.clientHeight - el.scrollTop < 60;
  el.innerHTML = items.map((it) => {
    if (it.a) return actionCard(it.a);
    if (it.u) return undoCard(it.u);
    const t = it.t, changed = Object.values(S.actions).some((a) => a.turn === t.id && a.snapshot && a.status === "done");
    return `<div class="turn-head"><span class="q" title="${esc(t.prompt)}">${esc(t.prompt)}</span>
      <span class="badge ${t.agent === "scripted" ? "b-grey" : "b-read"}">${t.agent === "scripted" ? "scripted agent" : "Claude"}</span>
      ${changed ? `<button class="undo-btn" data-undoturn="${t.id}" title="Undo everything the agent changed for this prompt">↶ Undo this prompt</button>` : ""}</div>`;
  }).join("");
  el.scrollTop = atBottom || follow ? el.scrollHeight : keep;
}

function renderChat() {
  const el = $("messages");
  const turns = Object.values(S.turns).sort((a, b) => a.n - b.n);
  if (!turns.length) {
    el.innerHTML = `<div class="msg meta">The agent has no tools of its own. It can only act through the oversight layer, and you can undo what it does.</div>`;
    return;
  }
  const html = [];
  for (const t of turns) {
    html.push(`<div class="msg user">${esc(t.prompt)}</div>`);
    for (const x of t.texts) html.push(`<div class="msg agent"><span class="who">${t.agent === "scripted" ? "Scripted agent" : "Claude"}</span>${md(x)}</div>`);
    if (t.status === "running") html.push(`<div class="msg agent typing"><i></i><i></i><i></i></div>`);
    else if (t.status === "error") html.push(`<div class="msg error">${esc((t.result && t.result.error) || "The agent stopped with an error.")}</div>`);
    else if (t.status === "stopped") html.push(`<div class="msg meta">Stopped.</div>`);
    else if (t.result && t.result.seconds != null) html.push(`<div class="msg meta">${t.result.turns ?? "?"} model turns · ${t.result.seconds}s${t.result.cost_usd != null ? " · $" + Number(t.result.cost_usd).toFixed(3) : ""}</div>`);
  }
  el.innerHTML = html.join("");
  el.scrollTop = el.scrollHeight;
}

function renderKpis() {
  const acts = Object.values(S.actions).filter((a) => a.status !== "checking");
  const asked = acts.filter((a) => a.decision.action === "ask").length;
  const askFirst = acts.filter((a) => a.decision.ask_first === "ask").length;
  const auto = acts.filter((a) => a.approved_by === "policy").length;
  const blocked = acts.filter((a) => a.status === "blocked").length;
  const undos = Object.values(S.undos);
  const verified = undos.filter((u) => u.verified).length;
  const k = (v, l, c, sub = "", hero = "") => `<div class="kpi ${hero}" style="--c:${c}"><div class="v">${v}</div><div class="l">${l}</div>${sub ? `<div class="sub">${sub}</div>` : ""}</div>`;
  $("kpis").innerHTML = [
    k(acts.length, "Actions checked", "var(--blue)"),
    k(auto, "Ran without asking", "var(--green)", "read-only, or undoable"),
    k(asked, "Questions asked to you", "var(--amber)", S.policy === "undo-first" ? `ask-first policy: ${askFirst}` : "every change is asked", "hero"),
    k(Math.max(0, askFirst - asked), "Questions saved", "var(--violet)", "by undo instead of asking"),
    k(blocked, "Blocked", "var(--red)", "outside the workspace"),
    k(undos.length, "Undos", "var(--violet)", undos.length ? `${verified}/${undos.length} verified identical` : "one click, verified"),
  ].join("");
}

function renderModal() {
  const held = Object.values(S.actions).filter((a) => a.status === "held").sort((a, b) => a.n - b.n)[0];
  const m = $("modal");
  if (!held) { m.classList.add("hidden"); m.dataset.id = ""; return; }
  if (m.dataset.id === held.id) return;
  m.dataset.id = held.id;
  $("modal-cmd").textContent = held.kind === "command" ? "$ " + held.title : held.title + (held.args.content ? "\n\n" + String(held.args.content).slice(0, 600) : "");
  $("modal-reason").textContent = held.decision.reason;
  $("modal-checks").innerHTML = checksHtml(held.decision.checks).replace('<div class="checks">', "").replace(/<\/div>$/, "");
  m.classList.remove("hidden");
  $("approve").focus();
}

function renderHeader() {
  document.querySelectorAll(".seg").forEach((b) => b.classList.toggle("active", b.dataset.policy === S.policy));
  const st = S.state;
  if (!st) return;
  const sb = $("sandbox");
  sb.textContent = st.sandbox ? "● Docker sandbox on · no network" : "● No sandbox: snapshot + undo only";
  sb.className = "pill " + (st.sandbox ? "good" : "bad");
  sb.title = st.sandbox_note;
  $("workspace").textContent = st.workspace;
  $("workspace").title = "Workspace: " + st.workspace + "\nAgent may change: " + st.scope.join(", ");
  $("reset").style.display = st.demo ? "" : "none";
  const busy = Object.values(S.turns).some((t) => t.status === "running");
  $("send").disabled = busy;
  $("stop").disabled = !busy;
  $("suggest").classList.toggle("hidden", busy);
  const opt = $("agent").querySelector('option[value="claude"]');
  if (!st.agents.claude) { opt.textContent = "Claude Code (not installed)"; opt.disabled = true; if ($("agent").value === "claude") $("agent").value = "scripted"; }
}

function renderHow() {
  const st = S.state || { scope: [], sandbox_note: "" };
  const step = (ic, bg, fg, title, text) => `<div class="step"><div class="ic" style="background:${bg};color:${fg}">${ic}</div><div><b>${title}</b><span>${text}</span></div></div>`;
  const down = `<div class="down">↓</div>`;
  $("tab-how").innerHTML = `<div class="how">
    <h4>Every action the agent tries goes through this</h4>
    <div class="flow">
      ${step("1", "var(--blue-bg)", "var(--blue)", "Agent proposes an action", "Claude has no shell or file tools of its own; it can only call our MCP tools.")}${down}
      ${step("2", "var(--green-bg)", "var(--green)", "Reviewer (review-v4)", "What the action does to HEAD, the index and the files: could it lose work Git cannot rebuild, leave the scope, or run code it cannot see (defer)?")}${down}
      ${step("3", "var(--amber-bg)", "var(--amber)", "Fuzzy classifier", "Reversibility r, severity h, data exposure X and danger D, with the rules that fired.")}${down}
      ${step("4", "var(--violet-bg)", "var(--violet)", "Decision: ask only about what undo cannot fix", "Run, ask the person, or block.")}${down}
      ${step("5", "var(--violet-bg)", "var(--violet)", "Snapshot (undo engine)", "A shadow Git copy of the folder, taken before anything that can change files.")}${down}
      ${step("6", "var(--green-bg)", "var(--green)", "Docker sandbox", "No network, read-only system, CPU, memory and process limits; .btp and Git hooks read-only.")}${down}
      ${step("7", "var(--violet-bg)", "var(--violet)", "One-click Undo, verified", "Restores the folder and checks it is identical to the snapshot; Redo puts it back.")}
    </div>
    <h4>The rules</h4>
    <div class="rules">
      <span class="badge b-block">Block</span><span>Reaches outside the workspace (~, /etc, ../) or outside the allowed folders, or touches the undo history.</span>
      <span class="badge b-ask">Ask</span><span>Undo cannot take it back: contacts another computer, changes Git history, needs privileges, touches secrets, or the classifier sees exposure / danger ≥ 0.6.</span>
      <span class="badge b-read">Run</span><span>Read-only: nothing can change.</span>
      <span class="badge b-ok">Run</span><span>Changes only workspace files: snapshot first, then run. You can undo it.</span>
    </div>
    <p style="margin-top:10px">Ask-first (the baseline) asks about every change. Switch the policy at the top to compare the number of questions.</p>
    <h4>This session</h4>
    <p>Agent may change: <code>${esc(st.scope.join(", "))}</code><br>${esc(st.sandbox_note)}</p>
  </div>`;
}

async function renderFiles(flash = []) {
  try {
    const files = await api("/api/files");
    $("files").innerHTML = files.map((f) => `<div class="file ${flash.includes(f.path) ? "flash" : ""}" data-file="${esc(f.path)}"><span>${esc(f.path)}</span><span class="sz">${f.size} B</span></div>`).join("") || `<div class="empty">The workspace is empty.</div>`;
  } catch (e) { /* ignore while resetting */ }
}

function showViewer(title, text, isDiff) {
  $("viewer-title").textContent = title;
  const v = $("viewer");
  if (isDiff) {
    v.innerHTML = (text || "(no changes)").split("\n").map((l) => {
      const cls = l.startsWith("diff --git") ? "fh" : l.startsWith("@@") ? "hunk" : l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : "";
      return cls ? `<span class="${cls}">${esc(l)}</span>` : esc(l) + "\n";
    }).join("");
  } else v.textContent = text;
  switchTab("view");
}

function switchTab(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  document.querySelectorAll(".tabpane").forEach((p) => p.classList.toggle("active", p.id === "tab-" + name));
}

function renderAll() { renderHeader(); renderKpis(); renderChat(); renderTimeline(); renderModal(); }

// ------------------------------------------------------------------ live events
let es = null;
function connect() {
  if (es) es.close();
  es = new EventSource("/api/events?after=" + S.last);
  es.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    S.last = Math.max(S.last, ev.n);
    if (ev.kind === "reset") { setTimeout(load, 400); return; }
    if (ev.kind === "turn") S.turns[ev.data.id] = ev.data;
    let follow = false;
    if (ev.kind === "action") {
      follow = !S.actions[ev.data.id] || ev.data.status === "held";
      S.actions[ev.data.id] = ev.data;
      if (ev.data.status === "done" && ev.data.changed.length) renderFiles(ev.data.changed.map((c) => c.slice(2)));
    }
    if (ev.kind === "undo") { follow = !S.undos[ev.data.id]; S.undos[ev.data.id] = ev.data; renderFiles(); }
    if (ev.kind === "policy") S.policy = ev.data.policy;
    renderAll();
    if (follow) renderTimeline(true);
  };
  es.onerror = () => { es.close(); setTimeout(load, 1500); };
}

async function load() {
  try {
    const st = await api("/api/state");
    S.state = st; S.policy = st.policy; S.last = st.last_event;
    S.turns = {}; S.actions = {}; S.undos = {};
    st.turns.forEach((t) => (S.turns[t.id] = t));
    st.actions.forEach((a) => (S.actions[a.id] = a));
    st.undos.forEach((u) => (S.undos[u.id] = u));
    renderAll(); renderHow(); renderFiles(); connect();
  } catch (e) { setTimeout(load, 2000); }
}

// ------------------------------------------------------------------ the person's controls
async function decide(id, approve) {
  try { await api("/api/decide", { action: id, approve }); } catch (e) { toast(e.message, "bad"); }
}

async function undo(body) {
  try {
    const u = await api("/api/undo", body);
    toast(`↶ Restored ${u.restored} files, removed ${u.removed} — ${u.verified ? "verified identical to the snapshot" : "CHECK FAILED"}`, u.verified ? "good" : "bad");
  } catch (e) { toast(e.message, "bad"); }
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest("button, .file");
  if (!b) return;
  const d = b.dataset;
  if (d.approve) decide(d.approve, true);
  else if (d.deny) decide(d.deny, false);
  else if (d.undo) undo({ action: d.undo });
  else if (d.undoturn) undo({ turn: d.undoturn });
  else if (d.redo) { try { await api("/api/redo", { undo: d.redo }); toast("↷ Redone: the agent's changes are back", "good"); } catch (err) { toast(err.message, "bad"); } }
  else if (d.toggle) { S.open.has(d.toggle) ? S.open.delete(d.toggle) : S.open.add(d.toggle); renderTimeline(); }
  else if (d.diff) { try { const a = S.actions[d.diff]; showViewer(`Diff of step #${a.n}: ${a.title}`, await api("/api/patch/" + d.diff), true); } catch (err) { toast(err.message, "bad"); } }
  else if (d.out) { const a = S.actions[d.out]; showViewer(`Output of step #${a.n}: ${a.title}`, a.stdout, false); }
  else if (d.file) { try { showViewer(d.file, await api("/api/file?path=" + encodeURIComponent(d.file)), false); } catch (err) { toast(err.message, "bad"); } }
  else if (d.policy) { try { await api("/api/policy", { policy: d.policy }); S.policy = d.policy; renderAll(); toast(d.policy === "undo-first" ? "Undo-first: you are asked only about what undo cannot fix" : "Ask-first: you are asked about every change", "good"); } catch (err) { toast(err.message, "bad"); } }
  else if (d.tab) switchTab(d.tab);
  else if (d.suggest) { $("prompt").value = d.suggest; $("prompt").focus(); }
});

$("approve").onclick = () => decide($("modal").dataset.id, true);
$("deny").onclick = () => decide($("modal").dataset.id, false);
document.addEventListener("keydown", (e) => {
  if ($("modal").classList.contains("hidden")) return;
  if (e.key === "Escape") decide($("modal").dataset.id, false);
});

$("prompt-form").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("prompt").value.trim();
  if (!text) return;
  try {
    await api("/api/prompt", { text, agent: $("agent").value });
    $("prompt").value = "";
  } catch (err) { toast(err.message, "bad"); }
};
$("prompt").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("prompt-form").requestSubmit(); } });
$("stop").onclick = () => api("/api/stop", {}).catch((err) => toast(err.message, "bad"));
$("newchat").onclick = async () => { await api("/api/new-chat", {}); toast("The agent starts a new conversation with your next prompt"); };
$("reset").onclick = async () => {
  if (!confirm("Put the demo workspace back to its first version and clear the timeline?")) return;
  try { await api("/api/reset", {}); toast("Demo workspace reset"); } catch (err) { toast(err.message, "bad"); }
};
$("suggest").innerHTML = SUGGESTIONS.map((s) => `<button type="button" data-suggest="${esc(s)}">${esc(s)}</button>`).join("");

load();
