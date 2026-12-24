"use strict";

let buyingPrograms = [];
let selectedProgram;
let selectedSlot;

function programsView() {
  const add =
    '<button type="button" class="primary" data-program-new>New buying program</button>';
  const cards = buyingPrograms
    .map((program) => {
      const slots = program.schedule
        .map((slot) => {
          const entries = slot.releases
            .map(
              (release) =>
                '<button type="button" class="release-link" data-deal="' +
                escapeHtml(release.work) +
                '">' +
                escapeHtml(release.reference) +
                " · " +
                release.quantity +
                " · " +
                escapeHtml(release.state || "In specialist review") +
                (release.take_home == null
                  ? ""
                  : " · " + money(release.take_home) + " take-home") +
                " ↗</button>",
            )
            .join("");
          const allocate = slot.remaining
            ? '<button class="secondary" data-release-program="' +
              escapeHtml(program.id) +
              '" data-period="' +
              slot.period +
              '">Add release</button>'
            : "";
          return (
            '<li class="slot"><div><time>' +
            escapeHtml(slot.pickup) +
            "</time><strong>" +
            slot.remaining +
            ' open</strong><progress aria-label="Allocated quantity" max="' +
            program.target +
            '" value="' +
            slot.allocated +
            '"></progress><small>' +
            slot.allocated +
            " of " +
            program.target +
            " " +
            escapeHtml(program.unit) +
            ' allocated</small></div><div class="release-actions">' +
            entries +
            allocate +
            "</div></li>"
          );
        })
        .join("");
      return (
        '<article class="panel spaced"><div class="pad"><p class="eyebrow">' +
        escapeHtml(program.cadence) +
        " pickups</p><h2>" +
        escapeHtml(program.buyer) +
        '</h2><p class="terms">' +
        escapeHtml(program.specification) +
        '</p><p class="sub">Buyer evidence · ' +
        escapeHtml(program.evidence) +
        '</p></div><ol class="schedule">' +
        slots +
        "</ol></article>"
      );
    })
    .join("");
  return (
    '<div class="program-toolbar"><p>Allocate confirmed pickups against each buyer’s recurring requirement.</p>' +
    add +
    "</div>" +
    (cards || empty("No buying programs yet."))
  );
}

function programInput(label, name, type, attrs = "") {
  return (
    "<label>" +
    label +
    '<input required name="' +
    name +
    '" type="' +
    type +
    '" ' +
    attrs +
    "></label>"
  );
}
function programForm(program, slot) {
  selectedProgram = program;
  selectedSlot = slot;
  const number = (label, name, max) =>
    programInput(label, name, "number", 'min="1" max="' + max + '" step="1"');
  const text = (label, name) =>
    programInput(label, name, "text", 'maxlength="1000"');
  const fields = program
    ? [
        "<p>" +
          escapeHtml(program.buyer) +
          " · " +
          escapeHtml(slot.pickup) +
          " · " +
          slot.remaining +
          " " +
          escapeHtml(program.unit) +
          " open</p>",
        number("Confirmed quantity", "quantity", slot.remaining),
        programInput(
          "Proposed fee per unit ($)",
          "rate",
          "number",
          'min="0.01" max="100000" step="0.01"',
        ),
        '<output id="fee-preview" aria-live="polite">Proposed gross · $0</output>',
        programInput("Fee due on", "due", "date", 'min="' + slot.pickup + '"'),
        text("Written buyer release reference", "reference"),
        text(
          "Evidence of direct buyer payment to supplier",
          "funding_evidence",
        ),
        '<label>Review route<select name="route"><option value="direct">Direct to principal</option><option value="agents">Specialist handoffs</option></select></label>',
      ]
    : [
        text("Buyer", "buyer"),
        text("Required item and specification", "specification"),
        text("Unit (e.g. pallets)", "unit"),
        '<label>Pickup cadence<select name="cadence"><option>Weekly</option><option>Monthly</option></select></label>',
        programInput("First pickup", "first_pickup", "date"),
        number("Number of pickups", "periods", 24),
        number("Target units per pickup", "target", 1000000),
        text("Buyer requirement reference", "evidence"),
      ];
  document.getElementById("program-title").textContent = program
    ? "Allocate pickup release"
    : "New buying program";
  document.getElementById("program-form").innerHTML =
    fields.join("") +
    '<button class="primary">' +
    (program ? "Create release for review" : "Save buying program") +
    "</button>";
  document.getElementById("program-error").textContent = "";
  document.getElementById("program-dialog").showModal();
}
document.addEventListener("click", (event) => {
  if (event.target.closest("[data-program-new]")) programForm(null, null);
  const trigger = event.target.closest("[data-release-program]");
  if (trigger) {
    const program = buyingPrograms.find(
      (p) => p.id === trigger.dataset.releaseProgram,
    );
    programForm(program, program.schedule[Number(trigger.dataset.period)]);
  }
});
document.getElementById("program-close").onclick = () =>
  document.getElementById("program-dialog").close();
document.getElementById("program-form").addEventListener("input", (event) => {
  if (!selectedProgram) return;
  const fields = event.currentTarget.elements;
  const total =
    Number(fields.quantity.value) * Math.round(Number(fields.rate.value) * 100);
  document.getElementById("fee-preview").textContent =
    "Proposed gross · " + money(total);
});
document
  .getElementById("program-form")
  .addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const payload = Object.fromEntries(new FormData(form));
    const submit = form.querySelector("button");
    submit.disabled = true;
    const viaAgents = payload.route === "agents";
    delete payload.route;
    let path = "/programs";
    if (selectedProgram) {
      path += "/" + selectedProgram.id + "/releases";
      payload.period = selectedSlot.period;
      payload.quantity = Number(payload.quantity);
      payload.fee_per_unit_cents = Math.round(Number(payload.rate) * 100);
      delete payload.rate;
    } else {
      payload.periods = Number(payload.periods);
      payload.target = Number(payload.target);
    }
    try {
      if (viaAgents)
        await request("/reviews", {
          program: selectedProgram.id,
          release: payload,
          quotes: [],
        });
      else await request(path, payload);
      document.getElementById("program-dialog").close();
      await reload();
      if (viaAgents) location.hash = "activity";
      byId("notice").textContent = viaAgents
        ? "Pickup allocated to buyer research."
        : selectedProgram
          ? "Pickup allocated. The fee is awaiting approval."
          : "Buying program created.";
    } catch (err) {
      const target = document.getElementById("program-dialog").open
        ? "program-error"
        : "notice";
      document.getElementById(target).textContent = err.message;
    } finally {
      submit.disabled = false;
    }
  });
