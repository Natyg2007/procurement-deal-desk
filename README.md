# Procurement Deal Desk

A buyer-first workspace for recurring procurement. Each deal has a buyer, an owner, a next action and a record of the terms that someone actually approved. The monthly ledger counts take-home only after the work is complete and payment clears.

[Follow the agents](#how-agents-hand-off-a-recurring-deal) · [Walk through a deal](#one-pallet-order-from-request-to-receipt) · [Recurring pickups](#recurring-pickups) · [Run locally](#run-locally) · [Architecture](#architecture)

## How agents hand off a recurring deal

Alder’s weekly program calls for 240 pallets. For December 26, its fictional release **AD-026-C** confirms only 120. Three local, rule-based specialists take turns on that release. The coordinator reads the current owner and runs one step per click. Each completed step saves the finding, evidence reference and next owner together. The sample runs offline with supplied records.

| Owner | Decision on this release | What the next owner receives |
| --- | --- | --- |
| Buyer research | Reads the written release against the weekly schedule and specification. | Supplier sourcing receives 120 grade A pallets, 48 × 40 inches, a December 26 pickup and the buyer references. |
| Supplier sourcing | Checks quotes in order for specification, units, pickup window and upfront cash. Elm Quay has only 80. Willow Yard can cover 120 with no cash advance. | Deal review receives Willow’s quote **WY-150** and the reason the first quote failed. If every quote fails, the task stays with sourcing until new evidence arrives. |
| Deal review | Computes **120 × $1.50 = $180**, checks the direct-payment terms, and creates version 1 for this pickup, due December 30. | The principal receives the exact terms and both evidence references. The offer is pending and collected cash is $0. |
| Principal (you) | Opens **Review exact terms** and records an approval reference or declines the version. | An approval applies to this release and version. Signing and recording cleared payment are separate actions. Next Friday’s release needs its own decision. |

![Recorded agent handoffs for the December 26 pallet release, including the rejected quote and the offer awaiting the principal](docs/images/05-agent-handoff.png)

**Replay it locally.** Open **Agent activity → Start sample handoff**. Run buyer research, supplier sourcing and deal review in turn. Then open the deal file to make the approval decision yourself. For another program, select **Specialist handoffs** when adding a release. In the sourcing step, use **Add written quote** to supply evidence.

<details>
<summary>See the same release after the principal approves version 1</summary>

The decision reference appears beside the specialist handoffs. The $180 is still a proposed fee until an agreement is signed, the work is complete and payment clears.

![Sample principal approval on the December 26 release timeline](docs/images/06-principal-decision.png)

</details>

**Under the hood.** Each step checks the expected role, claims the work, executes the specialist and hands off in one SQLite transaction. A failed match rolls back the claim, leaving the release available for another attempt. Repeating a completed step cannot advance the next specialist. The coordinator stops at the principal. The local app uses a single trusted operator. Worker names route tasks within that session.

[Specialists and coordinator](desk/agents.py) · [Sample buyer and supplier evidence](desk/static/sample-intake.json) · [Handoff and approval tests](tests/test_agents.py)

## One pallet order, from request to receipt

**1 · Confirm the demand.** Alder Distribution needs 240 grade A pallets every Friday. Buyer research confirms size and volume before sourcing looks for a yard. The overview shows who owns the next action. The first release already has a revised offer waiting for review.

![Deal overview with four work items, one offer awaiting approval and zero collected](docs/images/01-overview.png)

**2 · Review the exact fee.** The proposed fee changed from $480 to $360. Open **Alder Distribution → Approve exact terms** to record a decision on version 2. The buyer pays the yard directly. Approving leaves collected cash at $0. Recording a signed agreement moves $360 into signed gross due. Later weekly pickups need separate releases.

![Deal file showing version 2, a 360 dollar fee, zero upfront exposure and the approval controls](docs/images/02-terms.png)

**3 · Reconcile the receipt.** After the pickup and payment, record $360 received, $0 costs and a $108 approved reserve. The ledger recognizes **$252 take-home** and reduces the $10,000 goal gap to $9,748. The three images show the same fictional release at different points.

![Cleared receipt showing gross, costs, reserve and 252 dollars collected](docs/images/03-receipt.png)

## Recurring pickups

A weekly requirement of 240 pallets is a purchasing target. An individual pickup becomes work only when the buyer confirms a quantity and supplies a release reference. Open **Buying programs** to see the four Fridays in Alder’s sample schedule. The first pickup links back to the original deal.

![Weekly pickup schedule showing a partial 120-pallet allocation and its pending fee](docs/images/04-programs.png)

**Try a split pickup.** On December 19, add a release for 120 pallets at $1.50 per pallet, due December 23. Use a fictional buyer reference and direct-payment evidence. The schedule now has 120 pallets open and one $180 proposal awaiting approval. Open the release to approve its exact terms, record the signed agreement and reconcile its eventual receipt. Each pickup has independent capacity, and each release has its own fee history.

### How scheduling stays consistent

- **Calendar rules.** Weekly programs advance seven days. Monthly programs retain the original day when possible: a January 31 start moves to February’s last day and then March 31.
- **Concurrent allocations.** A SQLite write transaction checks remaining capacity and creates the allocation, deal file and audit entry together. Direct review also creates the first offer immediately. With specialist handoffs, deal review creates it after sourcing confirms a match. If two workers request the last units, only a request that still fits can commit.
- **Safe retries.** Replaying the same release with the same buyer reference and payload returns the existing deal. Reusing that reference with different terms is rejected. Fee revisions use the offer-version workflow.
- **Financial reporting.** The schedule reports allocated units independently of fee status. A release can be pending while its units are fully allocated. The fixed December 2025 portfolio recognizes cash in its reporting period; the schedule can also show later pickups.

[Scheduling API and calendar logic](desk/programs.py) · [Concurrency, retry and calendar tests](tests/test_programs.py)

## Run locally

Use Python 3.11 or newer. From a macOS or Linux terminal:

```sh
git clone https://github.com/Natyg2007/procurement-deal-desk.git
cd procurement-deal-desk
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn desk.app:app --host 127.0.0.1 --port 8000
```

Open [the local desk](http://127.0.0.1:8000). First startup seeds four fictional buyers in a December 2025 reporting period. Decisions persist in `.runtime/desk.sqlite3`. To repeat the walkthrough from the start, stop the server and move the `.runtime` folder aside before restarting. On Windows, activate the environment with `.venv\Scripts\Activate.ps1` in PowerShell.

For the receipt step, use December 19, 2025 for both dates, the amounts above, and short sample references for the receipt, costs and reserve approval. No account or API key is required. This single-user local edition includes the deal workflow and worker API. External research, scheduled agents and mailbox integrations belong to the operator's environment.

## Architecture

| Step | How it works | Source |
| --- | --- | --- |
| Assign | Dispatch groups due work by specialist. A transactional claim lets one worker take a task. A handoff records evidence, the next owner and a check time. | [Worker routing and handoffs](desk/workflow.py) |
| Decide | Each offer revision points to its predecessor. A changed fee goes back for approval. Signing requires approval on the current version. | [Offer and decision API](desk/workflow.py) |
| Collect | A receipt belongs to one signed release. The desk stores integer cents and computes take-home from gross, final costs and the approved reserve. | [SQLite schema](desk/workflow.sql) |
| Present | A FastAPI app serves the local API and an accessible HTML dashboard. The browser fetches decisions and receipts from the same ledger. | [App](desk/app.py) · [Dashboard](desk/static/desk.js) · [Fictional fixture](desk/sample.py) |

Explore the interactive [API reference](http://127.0.0.1:8000/docs) with the local server running. Start with `GET /api/desk/dispatch` to see due work by specialist. For entries with `handler: specialist_review`, post to `/api/desk/reviews/{work}/advance/{worker}` to run the assigned step. Read `GET /api/desk/reviews` for the release histories.

## Verify the workflow

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

The [workflow tests](tests/test_workflow.py) cover competing worker claims, duplicate outreach reservations, revised terms, the zero-upfront funding rule, the resale margin floor, settlement timing and duplicate receipts.
