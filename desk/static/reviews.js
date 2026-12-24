"use strict";

let agentReviews = [];
const reviewRoles = {
  "Buyer research": "buyer_research",
  "Supplier sourcing": "supplier_sourcing",
  "Deal review": "deal_review",
};
function reviewBoard() {
  const sampleStarted = agentReviews.some(
    (r) => r.reference === "AD-026-C" && r.buyer === "Alder Distribution",
  );
  const start = sampleStarted
    ? ""
    : '<button class="primary" data-start-review>Start sample handoff</button>';
  const cases = agentReviews
    .map((r) => {
      const label = escapeHtml;
      const offer = currentOffer(r.work);
      const status = offer?.state || r.stage;
      const timeline = r.history
        .map(
          (event) =>
            "<li><div><b>" +
            label(event.worker === "buyer_research" ? "Buyer research" : desk.workers[event.worker]) +
            "</b><small>To " +
            label(event.next_owner) +
            "</small></div><div>" +
            label(event.result) +
            "<small>Evidence · " +
            label(event.evidence) +
            "</small></div></li>",
        )
        .join("");
      const decision = offer?.approval
        ? "<li><div><b>Principal</b><small>Version " +
          label(offer.version) +
          "</small></div><div>" +
          (offer.state === "Declined" ? "Declined" : "Approved") +
          " the exact terms.<small>Decision reference · " +
          label(offer.approval) +
          "</small></div></li>"
        : "";
      const button =
        r.stage === "Principal"
          ? '<button class="primary" data-deal="' +
            label(r.work) +
            '">' +
            (offer?.state === "Pending"
              ? "Review exact terms"
              : "Open deal file") +
            "</button>"
          : '<button class="primary" data-advance="' +
            label(r.work) +
            '" data-worker="' +
            reviewRoles[r.stage] +
            '">Run ' +
            label(r.stage.toLowerCase()) +
            "</button>";
      return (
        '<article class="panel spaced"><div class="panel-head"><div><p class="eyebrow">Release ' +
        label(r.reference) +
        "</p><h2>" +
        label(r.buyer) +
        "</h2></div>" +
        chip(status) +
        '</div><ol class="activity">' +
        timeline +
        decision +
        '</ol><div class="pad"><p class="sub">Current owner · ' +
        label(r.stage) +
        '</p><div class="controls">' +
        button +
        "</div>" +
        (r.stage === "Supplier sourcing" ? quoteForm(r.work) : "") +
        "</div></article>"
      );
    })
    .join("");
  return (
    '<div class="program-toolbar"><p>Follow one recurring release from buyer confirmation to your approval.</p>' +
    start +
    "</div>" +
    cases +
    '<div class="spaced">' +
    activity(desk.activity) +
    "</div>"
  );
}
document.addEventListener("click", async (event) => {
  const btn = event.target.closest("[data-start-review],[data-advance]");
  if (!btn) return;
  btn.disabled = true;
  try {
    if (btn.hasAttribute("data-start-review")) {
      const response = await fetch("/assets/sample-intake.json");
      if (!response.ok) throw new Error("Sample intake unavailable.");
      await request("/reviews", await response.json());
    } else {
      await request(
        "/reviews/" + btn.dataset.advance + "/advance/" + btn.dataset.worker,
        {},
      );
    }
    await reload();
    byId("notice").textContent = "";
  } catch (err) {
    byId("notice").textContent = err.message;
    btn.disabled = false;
  }
});

function quoteForm(work) {
  return (
    '<details><summary>Add written quote</summary><form data-quote-work="' +
    escapeHtml(work) +
    '">' +
    programInput("Supplier", "supplier", "text") +
    programInput("Specification as quoted", "specification", "text") +
    programInput(
      "Units available",
      "units",
      "number",
      'min="1" max="1000000" step="1"',
    ) +
    programInput("Available from", "available", "date") +
    programInput("Valid through", "valid_through", "date") +
    programInput(
      "Finder upfront cost ($)",
      "upfront",
      "number",
      'min="0" step="0.01"',
    ) +
    programInput("Written quote reference", "reference", "text") +
    '<button class="secondary">Save quote</button></form></details>'
  );
}
document.addEventListener("submit", async (event) => {
  const form = event.target.closest("[data-quote-work]");
  if (!form) return;
  event.preventDefault();
  const bid = Object.fromEntries(new FormData(form));
  bid.units = Number(bid.units);
  bid.upfront_cents = Math.round(Number(bid.upfront) * 100);
  delete bid.upfront;
  const submit = form.querySelector("button");
  submit.disabled = true;
  try {
    await request("/reviews/" + form.dataset.quoteWork + "/quotes", bid);
    await reload();
    byId("notice").textContent =
      "Quote saved. Run supplier sourcing to check the match.";
  } catch (err) {
    byId("notice").textContent = err.message;
    submit.disabled = false;
  }
});
