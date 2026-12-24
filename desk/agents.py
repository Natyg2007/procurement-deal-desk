"""Local, deterministic specialists that operate on supplied purchase and quote evidence."""
from datetime import date, datetime
import json

from fastapi import APIRouter
from pydantic import Field

from .programs import Quantity, Release, allocate, pickup, release_terms
from .store import audit, database, one, rows
from .workflow import (
    EASTERN, Cents, Handoff, Input, Revision, Text, Worker, acquire, assigned_worker,
    check_terms, finish_handoff, record_revision,
)

router = APIRouter(prefix="/api/desk/reviews", tags=["Specialist reviews"])


class Quote(Input):
    supplier: Text
    specification: Text
    units: Quantity
    available: date
    valid_through: date
    upfront_cents: Cents
    reference: Text


class Intake(Input):
    program: Text
    release: Release
    quotes: list[Quote] = Field(max_length=50)


def serialize_quotes(quotes):
    return json.dumps([q.model_dump(mode="json") for q in quotes])


@router.post("")
def start(item: Intake):
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        work, created = allocate(con, item.program, item.release, "Buyer research",
                                 "Verify the buyer release against the recurring schedule.")
        bids = serialize_quotes(item.quotes)
        if created:
            con.execute("INSERT INTO release_reviews(work,stage,bids,intake_bids) VALUES(?,'Buyer research',?,?)", (work, bids, bids))
        else:
            review = one(con, "SELECT * FROM release_reviews WHERE work=?", (work,))
            # New quotes can only be added through the sourcing lane.
            if review["intake_bids"] != bids:
                raise ValueError("That release already has different quote evidence.")
        return {"work": work}


@router.post("/{work}/quotes")
def add_quote(work: str, item: Quote):
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        review = one(con, "SELECT stage,bids FROM release_reviews WHERE work=?", (work,))
        if review["stage"] != "Supplier sourcing":
            raise ValueError("Quote evidence can be added during supplier sourcing.")
        bids = json.loads(review["bids"])
        if item.model_dump(mode="json") not in bids:
            if len(bids) >= 100:
                raise ValueError("This review has reached its quote limit.")
            bids.append(item.model_dump(mode="json"))
            con.execute("UPDATE release_reviews SET bids=? WHERE work=?", (json.dumps(bids), work))
            audit(con, "Quote evidence added", work, item.reference)
        return {"saved": True}


def buyer_research(program, release, day):
    result = (f"{release.reference} confirms {release.quantity} {program['unit']} on {day} "
              f"against a {program['cadence'].lower()} target of {program['target']}. "
              f"Required: {program['specification']}.")
    return "Supplier sourcing", result, program["evidence"] + " / " + release.reference


def supplier_sourcing(con, work, review, program, release, day):
    reasons = []
    for data in json.loads(review["bids"]):
        bid = Quote.model_validate(data)
        failures = []
        if bid.specification.casefold() != program["specification"].casefold():
            failures.append("specification mismatch")
        if bid.units < release.quantity:
            failures.append("insufficient quantity")
        if not bid.available <= day <= bid.valid_through:
            failures.append("pickup outside quote window")
        if bid.upfront_cents:
            failures.append("requires upfront cash")
        if failures:
            reasons.append(f"{bid.reference}: {', '.join(failures)}")
            continue
        con.execute("UPDATE release_reviews SET selected_bid=? WHERE work=?", (bid.model_dump_json(), work))
        result = f"{bid.supplier} covers {release.quantity} units on {day} with zero upfront cash."
        if reasons:
            result += " Skipped " + "; ".join(reasons) + "."
        return "Deal review", result, bid.reference
    raise ValueError("Sourcing paused. Add a qualifying written quote. " + " • ".join(reasons))


def deal_review(con, work, review, program, release, day):
    bid = Quote.model_validate_json(review["selected_bid"])
    terms = release_terms(release, f"{release.quantity} {program['unit']} supplied by {bid.supplier} on {day}.")
    terms.evidence = f"{release.reference} / {bid.reference}"
    check_terms(terms)
    offer = record_revision(con, work, Revision(terms=terms))
    result = (f"Version {offer['version']}: ${terms.gross_cents/100:,.2f} proposed, payable {terms.due}. "
              "Zero upfront cash. Only this pickup is in scope.")
    return "Principal", result, terms.evidence


NEXT = {
    "Supplier sourcing": "Match the specification, quantity, pickup date and cash terms.",
    "Deal review": "Verify the fee, zero upfront exposure and payment date.",
    "Principal": "Review the exact offer version and record your decision.",
}


@router.post("/{work}/advance/{worker}")
def advance(work: str, worker: Worker):
    """Compare the requested role with the current owner before running a single step."""
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        review = one(con, "SELECT * FROM release_reviews WHERE work=?", (work,))
        if assigned_worker(review["stage"], "Private") != worker:
            raise ValueError("This role does not own the next step. Reload the review.")
        token = acquire(con, work, worker)["claim"]
        program = one(con, """SELECT p.*, r.request_json FROM buying_programs p
              JOIN program_releases r ON r.program=p.id WHERE r.work=?""", (work,))
        release = Release.model_validate_json(program["request_json"])
        day = pickup(date.fromisoformat(program["first_pickup"]), program["cadence"], release.period)
        if worker == "buyer_research":
            owner, result, evidence = buyer_research(program, release, day)
        elif worker == "supplier_sourcing":
            owner, result, evidence = supplier_sourcing(con, work, review, program, release, day)
        else:
            owner, result, evidence = deal_review(con, work, review, program, release, day)
        finish_handoff(con, work, Handoff(claim=token, owner=owner, result=result, evidence=evidence,
                       check_at=datetime.now(EASTERN), next_action=NEXT[owner]))
        con.execute("UPDATE release_reviews SET stage=? WHERE work=?", (owner, work))
        return {"owner": owner, "result": result, "evidence": evidence}


@router.get("")
def reviews():
    with database() as con:
        con.execute("BEGIN")
        cases = rows(con, """SELECT r.work,r.stage,w.buyer,p.reference FROM release_reviews r
            JOIN deal_work w ON w.id=r.work JOIN program_releases p ON p.work=r.work
            ORDER BY r.rowid DESC""")
        history = rows(con, """SELECT a.work,a.worker,a.next_owner,a.result,a.evidence
            FROM desk_agent_activity a JOIN release_reviews r ON r.work=a.work
            WHERE a.finished IS NOT NULL ORDER BY a.id""")
    by_work = {case["work"]: case for case in cases}
    for case in cases:
        case["history"] = []
    for event in history:
        by_work[event["work"]]["history"].append(event)
    return cases
