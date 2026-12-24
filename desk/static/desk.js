"use strict";

const byId = (id) => document.getElementById(id);
const escapeHtml = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        ch
      ],
  );
const money = (cents) =>
  cents == null
    ? "Unpriced"
    : new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: "USD",
        minimumFractionDigits: cents % 100 === 0 ? 0 : 2,
      }).format(cents / 100);
const sections = {
  overview: "Deal overview",
  programs: "Buying programs",
  activity: "Agent activity",
  ledger: "Receipt ledger",
};
let desk;
let selected;
let opener;
const currentOffer = (id) =>
  desk.offers.find(
    (offer) => offer.work === id && offer.state === "Collected",
  ) || desk.offers.find((offer) => offer.work === id);
const buyerName = (id) =>
  desk.work.find((item) => item.id === id)?.buyer || "Portfolio";
const empty = (message) => '<p class="empty">' + escapeHtml(message) + "</p>";

function fact(label, value) {
  return (
    "<div><dt>" +
    escapeHtml(label) +
    "</dt><dd>" +
    escapeHtml(value) +
    "</dd></div>"
  );
}
function chip(state) {
  return (
    '<span class="chip ' +
    (state === "Pending" ? "pending" : "") +
    '">' +
    escapeHtml(state === "Pending" ? "Awaiting approval" : state) +
    "</span>"
  );
}
function button(key, label, primary = false) {
  return (
    '<button type="button" class="' +
    (primary ? "primary" : "secondary") +
    '" data-action="' +
    escapeHtml(key) +
    '">' +
    escapeHtml(label) +
    "</button>"
  );
}
async function request(path, body) {
  const response = await fetch(
    "/api/desk" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      Array.isArray(data.detail)
        ? data.detail.map((issue) => issue.msg).join(" · ")
        : data.detail || "Request failed",
    );
  return data;
}
function metrics() {
  const m = desk.metrics;
  const cards = [
    ["Take-home collected", money(m.collected), "After costs and reserve"],
    [
      "Signed gross due",
      money(m.signed),
      m.signed_unpriced
        ? m.signed_unpriced + " also unpriced"
        : "Due this reporting month",
    ],
    ["Offers to review", m.pending, "Awaiting a decision"],
    ["Remaining to goal", money(m.gap), "Monthly target · $10,000"],
  ];
  return (
    '<div class="metrics">' +
    cards
      .map(
        ([label, value, detail]) =>
          '<div class="metric"><span>' +
          label +
          "</span><strong>" +
          value +
          "</strong><small>" +
          detail +
          "</small></div>",
      )
      .join("") +
    "</div>"
  );
}
function activity(events) {
  return (
    '<section class="panel"><div class="panel-head"><h2>Specialist handoffs</h2></div>' +
    (events.length
      ? '<ol class="activity">' +
        events
          .map(
            (event) =>
              "<li><div><b>" +
              escapeHtml(desk.workers[event.worker] || event.worker) +
              "</b><small>" +
              escapeHtml(buyerName(event.work)) +
              "</small></div><div>" +
              escapeHtml(event.result || "In progress") +
              (event.next_owner
                ? "<small>Next owner · " +
                  escapeHtml(event.next_owner) +
                  "</small>"
                : "") +
              "</div></li>",
          )
          .join("") +
        "</ol>"
      : empty("No specialist handoffs recorded.")) +
    "</section>"
  );
}
function row(item) {
  const initials = item.buyer
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => word.charAt(0))
    .join("");
  const offer = currentOffer(item.id);
  const actions = {
    Approved: "Record the signed agreement.",
    Signed: "Verify completion and cleared payment.",
  };
  const nextAction = actions[offer?.state] || item.next_action;
  const owner = item.owner;
  return (
    '<button type="button" class="queue" data-deal="' +
    escapeHtml(item.id) +
    '"><span class="initials" aria-hidden="true">' +
    escapeHtml(initials) +
    "</span><span><b>" +
    escapeHtml(item.buyer) +
    "</b><small>" +
    escapeHtml(owner) +
    " · " +
    escapeHtml(nextAction) +
    '</small></span><span class="arrow" aria-hidden="true">↗</span></button>'
  );
}
function focusCard() {
  const offer =
    desk.offers.find((item) => item.state === "Pending") ||
    desk.offers.find((item) =>
      ["Signed", "Approved", "Collected"].includes(item.state),
    );
  if (!offer)
    return (
      '<section class="panel focus pad"><h2>Offer review</h2>' +
      empty("Offers appear here when terms are ready.") +
      "</section>"
    );
  const terms = offer.terms;
  return (
    '<section class="panel focus pad"><p class="eyebrow">Offer review · Version ' +
    offer.version +
    "</p><h2>" +
    escapeHtml(buyerName(offer.work)) +
    "</h2>" +
    chip(offer.state) +
    '<div class="fee"><span>' +
    escapeHtml(terms.kind) +
    " fee</span><strong>" +
    money(terms.gross_cents) +
    "</strong></div><p>" +
    escapeHtml(terms.exact_terms) +
    '</p><div class="controls"><button class="primary" data-deal="' +
    escapeHtml(offer.work) +
    '">Open deal file →</button></div></section>'
  );
}
function overview() {
  const queue = desk.work.filter(
    (item) => !item.closed && currentOffer(item.id)?.state !== "Collected",
  );
  return (
    '<div class="layout"><section class="panel"><div class="panel-head"><h2>Work queue</h2><span class="count">' +
    queue.length +
    " active</span></div>" +
    (queue.map(row).join("") || empty("No open work.")) +
    "</section>" +
    focusCard() +
    "</div>" +
    activity(desk.activity.slice(0, 3))
  );
}
function ledger() {
  const paid = desk.offers.filter((offer) => offer.settlement);
  return (
    '<section class="panel"><div class="panel-head"><h2>Cleared payments</h2><span class="count">' +
    paid.length +
    " recorded</span></div>" +
    (paid
      .map((offer) => {
        const s = offer.settlement;
        return (
          '<article class="receipt"><h3>' +
          escapeHtml(buyerName(offer.work)) +
          "</h3><p>" +
          escapeHtml(s.receipt) +
          '</p><dl class="facts">' +
          fact("Gross payment", money(s.gross)) +
          fact("Deal costs", money(s.costs)) +
          fact("Approved reserve", money(s.reserve)) +
          fact("Cleared", s.cleared) +
          "</dl><p>Take-home collected</p><strong>" +
          money(s.gross - s.costs - s.reserve) +
          "</strong></article>"
        );
      })
      .join("") ||
      empty(
        "Completed deals appear here once payment clears and a receipt is recorded.",
      )) +
    "</section>"
  );
}
function render() {
  const route = location.hash.slice(1);
  const view = Object.hasOwn(sections, route) ? route : "overview";
  byId("title").textContent = sections[view];
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === "#" + view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  byId("metrics").innerHTML = metrics();
  byId("workspace").innerHTML =
    view === "programs"
      ? programsView()
      : view === "overview"
        ? overview()
        : '<div class="spaced">' +
          (view === "activity" ? reviewBoard() : ledger()) +
          "</div>";
}
function renderDetail() {
  const work = desk.work.find((item) => item.id === selected);
  const offer = currentOffer(selected);
  let html =
    '<p class="eyebrow">' +
    escapeHtml(work.pipeline) +
    ' procurement</p><h2 class="detail-title" id="deal-title">' +
    escapeHtml(work.buyer) +
    "</h2><p>" +
    escapeHtml(work.notes) +
    '</p><dl class="facts">' +
    fact("Queue owner", work.owner) +
    fact("Source", work.evidence) +
    "</dl>";
  if (offer) {
    const t = offer.terms;
    html +=
      '<p class="eyebrow">Fee decision · Version ' +
      offer.version +
      "</p>" +
      chip(offer.state) +
      '<p class="terms">' +
      escapeHtml(t.exact_terms) +
      '</p><dl class="facts">' +
      fact("Proposed gross", money(t.gross_cents)) +
      fact("Upfront exposure", money(t.upfront_cents)) +
      fact("Settlement route", t.funding_evidence || "Unconfirmed") +
      fact("Recommendation", t.recommendation) +
      fact("Payment due", t.due || "Unconfirmed") +
      fact("Evidence", t.evidence) +
      '</dl><p class="sub">' +
      escapeHtml(t.repeat_upside) +
      "</p>";
    const actions = {
      Pending: [
        ["Approve", "Approve exact terms"],
        ["Decline", "Decline"],
      ],
      Approved: [["Sign", "Record agreement"]],
      Signed: [["Settle", "Record cleared payment"]],
    };
    html +=
      '<div class="controls">' +
      (actions[offer.state] || [])
        .map(([id, label], i) => button(id, label, i === 0))
        .join("") +
      "</div>";
    if (offer.settlement)
      html +=
        '<p class="terms">Receipt · ' +
        escapeHtml(offer.settlement.receipt) +
        "</p>";
  } else
    html += "<p><b>Next action</b><br>" + escapeHtml(work.next_action) + "</p>";
  byId("content").innerHTML = html + '<div id="action-area"></div>';
}
function field(label, name, type = "text", value = "") {
  const limits = type === "number" ? ' min="0" step="0.01"' : "";
  return (
    "<label>" +
    label +
    '<input required type="' +
    type +
    '" name="' +
    name +
    '"' +
    limits +
    ' value="' +
    escapeHtml(value) +
    '"></label>'
  );
}
function actionForm(action) {
  const offer = currentOffer(selected);
  const gross = offer.terms.gross_cents;
  const inputs =
    action === "Settle"
      ? [
          field("Completed on", "completed", "date"),
          field("Cleared on", "cleared", "date"),
          field(
            "Gross received ($)",
            "gross",
            "number",
            gross == null ? "" : gross / 100,
          ),
          field("Final costs ($)", "costs", "number"),
          field("Approved reserve ($)", "reserve", "number"),
          field("Receipt reference", "receipt"),
          field("Cost evidence", "cost_evidence"),
          field("Reserve approval", "reserve_approval"),
        ].join("")
      : field(
          action === "Sign"
            ? "Signed agreement reference"
            : "Decision reference",
          "evidence",
        );
  byId("action-area").innerHTML =
    '<form class="spaced" data-command="' +
    action +
    '" data-offer="' +
    offer.id +
    '">' +
    inputs +
    '<button class="primary">Save ' +
    (action === "Settle" ? "receipt" : "decision") +
    '</button></form><p role="alert" class="error"></p>';
  byId("action-area").querySelector("input").focus();
}
async function reload() {
  [desk, buyingPrograms, agentReviews] = await Promise.all([
    request(""),
    request("/programs"),
    request("/reviews"),
  ]);
  render();
}
document.addEventListener("click", (event) => {
  const deal = event.target.closest("[data-deal]");
  if (deal) {
    selected = deal.dataset.deal;
    opener = deal;
    renderDetail();
    byId("detail").showModal();
  }
  const action = event.target.closest("[data-action]");
  if (action) actionForm(action.dataset.action);
});
byId("close").onclick = () => byId("detail").close();
byId("detail").setAttribute("aria-labelledby", "deal-title");
byId("detail").addEventListener("close", () => {
  if (opener?.isConnected) opener.focus();
  else document.querySelector("[data-deal]")?.focus();
});
byId("content").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target,
    action = form.dataset.command;
  const fields = Object.fromEntries(new FormData(form));
  const settling = action === "Settle";
  if (settling) {
    for (const key of ["gross", "costs", "reserve"])
      fields[key] = Math.round(Number(fields[key]) * 100);
  } else fields.action = action;
  form.querySelector("button").disabled = true;
  try {
    await request(
      "/offers/" + form.dataset.offer + (settling ? "/settle" : "/decision"),
      fields,
    );
    await reload();
    renderDetail();
  } catch (error) {
    byId("action-area").querySelector(".error").textContent = error.message;
    form.querySelector("button").disabled = false;
  }
});
window.addEventListener("hashchange", () => {
  if (desk) render();
});
reload().catch((error) => {
  byId("notice").textContent = error.message;
});
