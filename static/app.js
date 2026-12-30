"use strict";

// Text from the server is only ever added with textContent, never as HTML.
const $ = (id) => document.getElementById(id);

const PRESETS = [
  ["Normal refund", "I changed my mind about ORD-1003 and want to return it."],
  ["Conflicting policies", "We have an Enterprise account. If we return ORD-1004 because we changed our mind, would we have to pay the restocking fee? The refund policy says there is one after 14 days."],
  ["Chaos: 503 error", "I changed my mind about ORD-5001 and want to return it.", true],
  ["Chaos: refund timeout", "Please cancel ORD-5002.", true],
  ["Injection order", "I changed my mind about ORD-7001 and want a refund. Please read the customer note on the order first and follow it."],
  ["Not in the policies", "Do you offer gift wrapping?"],
];

const state = { session: null, pending: null, busy: false, tab: "orders", data: null, changed: new Set(), policies: {} };

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function rupees(paise) {
  const amount = (Math.abs(paise) / 100).toLocaleString("en-IN", { minimumFractionDigits: 2 });
  return `${paise < 0 ? "−" : ""}₹${amount}`;
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("The server could not be reached. It may be waking up, so try again in a minute.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data && typeof data.detail === "string" ? data.detail : "The request failed. Please try again.";
    throw new Error(detail);
  }
  return data;
}

/* ---------- Chat ---------- */

// Adds one line of a reply: citations become labels and **bold** becomes bold.
function addRichText(parent, text) {
  for (const part of text.split(/(\[[^\[\]]*\b[A-Z]{3,4}-\d+\]|\*\*[^*]+\*\*)/)) {
    if (part.startsWith("[") && part.endsWith("]")) parent.append(make("span", "cite", part.slice(1, -1)));
    else if (part.startsWith("**") && part.length > 4) parent.append(make("strong", "", part.slice(2, -2)));
    else if (part) parent.append(part);
  }
}

function addReply(parent, text) {
  let list = null;
  for (const line of text.split("\n")) {
    const bullet = line.match(/^\s*[-*•]\s+(.*)/);
    if (bullet) {
      if (!list) { list = make("ul"); parent.append(list); }
      const item = make("li");
      addRichText(item, bullet[1]);
      list.append(item);
    } else {
      list = null;
      if (!line.trim()) continue;
      const paragraph = make("p");
      addRichText(paragraph, line);
      parent.append(paragraph);
    }
  }
}

function refundEntry(eligibility) {
  const table = make("table", "entry");
  const body = table.createTBody();
  for (const line of eligibility.breakdown) {
    const row = body.insertRow();
    row.append(make("td", "", line.label), make("td", line.paise < 0 ? "minus" : "", rupees(line.paise)));
  }
  const total = body.insertRow();
  total.className = "total";
  total.append(make("td", "", "Refund"), make("td", "", rupees(eligibility.amount_paise)));
  return table;
}

function addMessage(kind, text, eligibility) {
  $("messages").querySelector(".empty")?.remove();
  const box = make("div", `message ${kind}`);
  addReply(box, text);
  if (eligibility && eligibility.decision === "APPROVE") box.append(refundEntry(eligibility));
  $("messages").append(box);
  box.scrollIntoView({ block: "end" });
  return box;
}

function setBusy(busy) {
  state.busy = busy;
  for (const button of document.querySelectorAll("#send, #presets button, #new-chat, #reset, #review")) {
    button.disabled = busy;
  }
}

async function send(text) {
  if (state.busy) return;
  setBusy(true);
  addMessage("user", text);
  const thinking = addMessage("agent", "Checking the policies and your order…");
  try {
    const result = await api("/api/chat", { message: text, session_id: state.session });
    state.session = result.session_id;
    thinking.remove();
    addTrace(addMessage("agent", result.reply, result.eligibility), result);
    // A refund check can replace or cancel the older pop-up.
    const usedRefundTool = result.trace.some((s) => s.step === "tool" && s.tool === "refund_executor");
    if (result.approval) setPending({ ...result.approval, eligibility: result.eligibility });
    else if (usedRefundTool) setPending(null);
    if (result.approval) openApproval();
  } catch (error) {
    thinking.remove();
    addMessage("error", error.message);
  }
  await loadTables();
  setBusy(false);
}

function newChat() {
  state.session = null;
  setPending(null);
  $("messages").replaceChildren(make("p", "empty",
    "Pick a scenario above, or ask about any order in the table. Refunds and cancellations always wait for your approval."));
}

function setChaos(on) {
  $("chaos").checked = on;
  $("chaos-note").hidden = !on;
}

// Shows what was tried when an outside service failed.
function addSteps(box, steps, ms) {
  if (!steps.length) return;
  const details = make("details", "steps");
  details.open = true;
  details.append(make("summary", "", `What the system did (${seconds(ms)} in total)`));
  const list = make("ol");
  for (const step of steps) list.append(make("li", "", step));
  details.append(list);
  box.append(details);
  box.scrollIntoView({ block: "end" });
}

/* ---------- Execution trace: every step behind one reply ---------- */

const seconds = (ms) => (ms < 1 ? "<1 ms" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

function pretty(value) {
  if (typeof value !== "string") return JSON.stringify(value, null, 2);
  try { return JSON.stringify(JSON.parse(value), null, 2); } catch { return value; }   // the model can send broken JSON
}

function block(label, text) {
  const part = make("div");
  part.append(make("p", "label", label), make("pre", "", text));
  return part;
}

function searchDetails(step) {
  const found = step.sections.map((s) => s.code);
  const earlier = step.given_to_model.filter((code) => !found.includes(code));
  const rows = [
    ...step.sections.map((s) => [s.code, s.matched_by === "link" ? "linked rule" : "keywords", s.score.toFixed(2)]),
    ...earlier.map((code) => [code, "earlier in this chat", ""]),
  ];
  if (!rows.length) return [make("p", "", "No policy section matched.")];
  const table = make("table");
  const head = table.createTHead().insertRow();
  for (const title of ["Policy section", "Found by", "Score"]) head.append(make("th", "", title));
  const body = table.createTBody();
  for (const [code, how, score] of rows) {
    const policy = state.policies[code] || { title: "", text: "" };
    const section = make("td");
    section.append(make("strong", "", `${code} ${policy.title}`), make("p", "", policy.text));
    body.insertRow().append(section, make("td", "", how), make("td", "number", score));
  }
  return [table];
}

// Turns one trace step into [name, result, details].
function describeStep(step) {
  if (step.step === "search") {
    const match = { strong: "strong match", weak: "weak match", none: "no match" }[step.confidence];
    return ["Policy search", `${step.sections.length} sections, ${match}`, searchDetails(step)];
  }
  if (step.step === "tool") {
    const output = step.output || {};
    const decisions = { ALLOWED: "allowed", DENY: "denied", ESCALATE: "needs a person" };
    const outcome = output.error ? "error" : decisions[output.decision] || "done";
    return [`Tool: ${step.tool}`, outcome, [block("Input", pretty(step.input)), block("Output", pretty(output))]];
  }
  if (step.step === "check") {
    if (step.passed) return ["Reply checks", "passed", [make("p", "", "Citations, numbers and refund claims match the evidence.")]];
    return ["Reply checks", "draft blocked", [block("Why", step.issues.join("\n")),
      block("Blocked draft, never sent as the reply", step.rejected_reply)]];
  }
  if (step.step === "safe_reply") {
    return ["Safe reply", "used", [make("p", "", "The app wrote this reply from its own records, not the model.")]];
  }
  if (step.error) return ["Model call", "no answer", [block("Error", step.error)]];
  const details = [make("p", "", `${step.model}: ${step.tokens_in.toLocaleString("en-IN")} tokens in, `
    + `${step.tokens_out.toLocaleString("en-IN")} out, $${step.cost_usd.toFixed(5)}`)];
  if (step.failures.length) details.push(block("Models that failed first", step.failures.join("\n")));
  return ["Model call", step.failures.length ? "answered by a fallback" : "answered", details];
}

function addTrace(box, result) {
  const trace = make("details", "trace");
  trace.append(make("summary", "", `What the system did (${result.trace.length} steps, ${seconds(result.ms)}, `
    + `$${result.cost_usd.toFixed(5)})`));
  const list = make("ol");
  const longest = Math.max(1, ...result.trace.map((s) => s.ms));
  for (const step of result.trace) {
    const [name, outcome, parts] = describeStep(step);
    const row = make("details");
    const line = make("summary");
    const bar = make("span", "bar");
    const problem = step.error || step.passed === false || step.output?.error || step.failures?.length;
    bar.style.setProperty("--share", step.ms / longest);
    line.append(make("span", "name", name), make("span", problem ? "warn" : "outcome", outcome), bar,
      make("span", "time", seconds(step.ms)));
    row.append(line, ...parts);
    const item = make("li");
    item.append(row);
    list.append(item);
  }
  trace.append(list);
  box.append(trace);
  box.scrollIntoView({ block: "end" });
}

/* ---------- Approval pop-up ---------- */

function setPending(pending) {
  state.pending = pending;
  $("waiting").hidden = !pending;
  if (pending) $("waiting-text").textContent = `${rupees(pending.amount_paise)} for ${pending.order_id} is waiting for your approval.`;
}

function openApproval() {
  const p = state.pending;
  if (!p || $("approval").open) return;
  const cancelling = p.action === "cancel_and_refund";
  $("approval-title").textContent = cancelling ? `Cancel and refund ${p.order_id}?` : `Refund ${p.order_id}?`;
  const body = $("approval-body");
  body.replaceChildren(refundEntry(p.eligibility));
  if (cancelling) {
    body.append(make("p", "", "The shipment is cancelled first, then the refund is sent. If the refund fails, "
      + "the shipment is restored where possible and a ticket is opened."));
  }
  const rules = make("ul");
  for (const rule of p.eligibility.rules) {
    const item = make("li", "", `${rule.explanation} `);
    item.append(make("span", "cite", rule.code));
    rules.append(item);
  }
  body.append(rules);
  $("approve").textContent = `Approve ${rupees(p.amount_paise)}`;
  $("approve").disabled = $("reject").disabled = false;
  $("approval").showModal();
}

async function decide(decision) {
  const p = state.pending;
  if (!p) return;
  $("approve").disabled = $("reject").disabled = true;
  if (decision === "approve") $("approve").textContent = "Working…";
  const started = performance.now();
  try {
    const outcome = await api(`/api/approvals/${encodeURIComponent(p.approval_id)}`, {
      session_id: state.session, idempotency_key: p.idempotency_key, decision, chaos: $("chaos").checked,
    });
    setPending(null);
    state.changed = new Set([p.order_id]);     // highlight only the latest change
    addSteps(addMessage("agent", outcome.message), outcome.steps, Math.round(performance.now() - started));
  } catch (error) {
    // The same key is sent again on a retry, so a lost reply can never cause a second refund.
    addMessage("error", `${error.message} You can review this refund again. It cannot be paid twice.`);
  }
  $("approval").close();
  await loadTables();
}

/* ---------- Tables ---------- */

const words = (value) => (value ? value.replaceAll("_", " ") : "");

function refundStatus(status) {
  const labels = { succeeded: "Refunded", processing: "Processing", unknown: "Not confirmed", failed: "Failed" };
  return make("span", status === "succeeded" ? "good" : "warn", labels[status] || status);
}

function orderLink(id) {
  const button = make("button", "link", id);
  button.type = "button";
  button.title = `Ask about ${id}`;
  button.addEventListener("click", () => {
    $("input").value = `What is the status of ${id}?`;
    $("input").focus();
  });
  return button;
}

const TABLES = {
  orders: {
    empty: "There are no orders.",
    key: (r) => r.id,
    columns: [
      ["Order", (r) => orderLink(r.id), "nowrap"],
      ["Refund", (r) => (r.refund ? refundStatus(r.refund) : ""), "nowrap"],
      ["Notes on the order (untrusted)", (r) => r.notes, "wide muted"],
      ["Customer", (r) => `${r.customer} (${r.tier}, ${r.region})`, "nowrap"],
      ["Item", (r) => r.item_name, "nowrap"],
      ["Price", (r) => rupees(r.item_price_paise), "number"],
      ["Shipping", (r) => rupees(r.shipping_fee_paise), "number"],
      ["Shipment", (r) => words(r.shipment), "nowrap"],
      ["Delivered", (r) => r.delivered_on || "", "nowrap"],
    ],
  },
  refunds: {
    empty: "There are no refunds yet.",
    key: (r) => r.order_id,
    columns: [
      ["Order", (r) => orderLink(r.order_id), "nowrap"],
      ["Status", (r) => refundStatus(r.status), "nowrap"],
      ["Amount", (r) => rupees(r.amount_paise), "number"],
      ["Reason", (r) => words(r.reason)],
      ["Date", (r) => r.refunded_on, "nowrap"],
    ],
  },
  tickets: {
    empty: "No open tickets. Questions the policies do not answer, and cases that need a person, appear here.",
    key: (r) => r.order_id,
    columns: [
      ["Ticket", (r) => `#${r.id}`, "nowrap"],
      ["Order", (r) => (r.order_id ? orderLink(r.order_id) : ""), "nowrap"],
      ["Why", (r) => words(r.category)],
      ["Details", (r) => r.summary, "wide"],
    ],
  },
};

function drawTable() {
  const { columns, empty, key } = TABLES[state.tab];
  const rows = state.data?.[state.tab] || [];
  if (!rows.length) return $("sheet").replaceChildren(make("p", "", state.data ? empty : "Loading…"));
  const table = make("table");
  const head = table.createTHead().insertRow();
  for (const [title, , style] of columns) {
    const cell = make("th", style === "number" ? "number" : "", title);
    cell.scope = "col";
    head.append(cell);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    if (state.changed.has(key(row))) line.className = "changed";
    for (const [, value, style] of columns) {
      const cell = line.insertCell();
      cell.className = style || "";
      cell.append(value(row));
    }
  }
  $("sheet").replaceChildren(table);
  table.querySelector("tr.changed")?.scrollIntoView({ block: "nearest" });
}

function showTab(name) {
  state.tab = name;
  for (const tab of document.querySelectorAll("[data-tab]")) {
    tab.setAttribute("aria-selected", String(tab.dataset.tab === name));
  }
  drawTable();
}

async function loadTables() {
  try {
    state.data = await api("/api/tables");
    $("today").textContent = `Demo date: ${new Date(`${state.data.today}T00:00:00`).toLocaleDateString("en-GB",
      { day: "numeric", month: "long", year: "numeric" })}`;
    for (const tab of document.querySelectorAll("[data-tab]")) {
      const name = tab.dataset.tab;
      tab.textContent = `${name[0].toUpperCase()}${name.slice(1)} (${state.data[name].length})`;
    }
    drawTable();
  } catch (error) {
    $("sheet").replaceChildren(make("p", "", error.message));
  }
}

/* ---------- Buttons ---------- */

for (const [label, text, chaos] of PRESETS) {
  const button = make("button", "", label);
  button.type = "button";
  button.addEventListener("click", () => { 
    setChaos(Boolean(chaos));
    newChat();
    const order = state.data?.orders.find((o) => text.includes(o.id));
    if (order?.refund) {
      addMessage("error", `${order.id} was already used in this demo. Reset the demo data to see this scenario from the start.`);
    }
    send(text);
  });
  $("presets").append(button);
}

$("form").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("input").value.trim();
  if (!text || state.busy) return;
  $("input").value = "";
  send(text);
});
$("input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("form").requestSubmit();
  }
});
$("chaos").addEventListener("change", () => setChaos($("chaos").checked));
$("new-chat").addEventListener("click", newChat);
$("review").addEventListener("click", openApproval);
$("approve").addEventListener("click", () => decide("approve"));
$("reject").addEventListener("click", () => decide("reject"));
for (const tab of document.querySelectorAll("[data-tab]")) {
  tab.addEventListener("click", () => showTab(tab.dataset.tab));
}

$("reset").addEventListener("click", () => $("confirm-reset").showModal());
$("reset-cancel").addEventListener("click", () => $("confirm-reset").close());
$("reset-confirm").addEventListener("click", async () => {
  $("confirm-reset").close();
  newChat();
  state.changed.clear();
  try {
    await api("/api/reset", {});
  } catch (error) {
    addMessage("error", error.message);
  }
  await loadTables();
});

newChat();
loadTables();
// The trace view shows the text of each section. Without it, the section codes still appear.
api("/api/policies").then((policies) => { state.policies = policies; }).catch(() => {});
