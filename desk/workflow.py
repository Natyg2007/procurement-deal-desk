"""December deal queue. All dollar values in storage and JSON are integer US cents."""
from datetime import date, datetime
import json
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from .store import audit, database, now, one, rows

router = APIRouter(prefix="/api/desk")
EASTERN = ZoneInfo("America/New_York")
GOAL = 1_000_000
FIRST, LAST = "2025-12-01", "2025-12-31"
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
Cents = Annotated[int, Field(strict=True, ge=0, le=10**13)]
Owner = Literal["Coordinator", "Buyer research", "Supplier sourcing", "Deal review", "Principal"]
Worker = Literal["buyer_research", "public_notices", "supplier_sourcing", "deal_review"]
WORKERS = {"buyer_research": "Private buyers", "public_notices": "Public notices",
           "supplier_sourcing": "Supplier sourcing", "deal_review": "Deal review"}


def assigned_worker(owner, pipeline):
    if owner == "Buyer research":
        return "public_notices" if pipeline == "Public" else "buyer_research"
    return {"Supplier sourcing": "supplier_sourcing", "Deal review": "deal_review"}.get(owner)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Work(Input):
    id: Text
    buyer: Text
    pipeline: Literal["Private", "Public"]
    owner: Owner
    next_action: Text
    check_at: AwareDatetime
    deadline: AwareDatetime | None = None
    evidence: Text
    notes: str = ""
    priority: int = Field(default=3, ge=1, le=9)


class Handoff(Input):
    claim: Text
    owner: Owner
    next_action: Text
    check_at: AwareDatetime
    evidence: Text
    result: Text
    closed: bool = False


class ReviewResult(Input):
    result: Text
    evidence: Text


class Terms(Input):
    kind: Literal["Referral", "Resale"]
    exact_terms: Text
    evidence: Text
    recommendation: Text
    repeat_upside: Text
    due: date | None = None
    gross_cents: Cents | None = None
    direct_costs_cents: Cents | None = None
    other_costs_cents: Cents | None = None
    upfront_cents: Cents | None = None
    funding_evidence: str = ""


class Revision(Input):
    previous: int | None = None
    terms: Terms


class Decision(Input):
    action: Literal["Approve", "Decline", "Sign"]
    evidence: Text


class Settlement(Input):
    cleared: date
    completed: date
    gross: Cents
    costs: Cents
    reserve: Cents
    receipt: Text
    cost_evidence: Text
    reserve_approval: Text


class Outreach(Input):
    claim: Text
    recipient: Text
    purpose: Text
    approval: Text


def setup(con):
    con.executescript(Path(__file__).with_suffix(".sql").read_text())


def date_time(value):
    return value.astimezone(EASTERN).isoformat(timespec="seconds")


def insert_work(con, item):
    values = item.model_dump()
    values["check_at"] = date_time(item.check_at)
    values["deadline"] = date_time(item.deadline) if item.deadline else None
    return con.execute("""INSERT INTO deal_work
        (id,buyer,pipeline,owner,next_action,check_at,deadline,evidence,notes,priority)
        VALUES (:id,:buyer,:pipeline,:owner,:next_action,:check_at,:deadline,:evidence,:notes,:priority)
        ON CONFLICT(id) DO NOTHING""", values).rowcount


@router.post("/work")
def add_work(item: Work):
    with database() as con:
        if not insert_work(con, item):
            raise ValueError("This deal is already in the queue.")
        audit(con, "Work added", item.id, item.next_action)
    return {"id": item.id}


@router.post("/work/{key}/claim")
def claim_work(key: str, worker: Worker | None = None):
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        ensure_manual_work(con, key)
        return acquire(con, key, worker)


def ensure_manual_work(con, key):
    if con.execute("SELECT 1 FROM release_reviews WHERE work=? AND stage!='Principal'", (key,)).fetchone():
        raise ValueError("Advance this release through its specialist review.")


def acquire(con, key, worker):
    token = uuid4().hex
    started = datetime.now(EASTERN).isoformat()
    if worker:
        task = one(con, "SELECT owner,pipeline,check_at FROM deal_work WHERE id=?", (key,))
        if assigned_worker(task["owner"], task["pipeline"]) != worker:
            raise ValueError("This task belongs to a different owner.")
        if datetime.fromisoformat(task["check_at"]) > datetime.fromisoformat(started):
            raise ValueError("The scheduled review time has not arrived.")
    if not con.execute("""UPDATE deal_work SET claim=?,claimed_at=?
           WHERE id=? AND closed=0 AND claim IS NULL""", (token, started, key)).rowcount:
        raise ValueError("Work is closed, missing, or already claimed.")
    if worker:
        con.execute("INSERT INTO desk_agent_activity(worker,work,started) VALUES(?,?,?)",
                    (worker, key, started))
    return {"claim": token}


@router.get("/dispatch")
def dispatch():
    with database() as con:
        due = rows(con, """SELECT w.id,w.buyer,w.pipeline,w.owner,w.next_action,w.evidence,
               CASE WHEN r.stage IS NOT NULL THEN 'specialist_review' ELSE 'claim' END AS handler
               FROM deal_work w LEFT JOIN release_reviews r ON r.work=w.id
               WHERE w.closed=0 AND claim IS NULL AND julianday(check_at)<=julianday('now')
               ORDER BY priority,deadline IS NULL,julianday(deadline),julianday(check_at),id""")
    groups = {worker: [] for worker in WORKERS}
    for task in due:
        worker = assigned_worker(task["owner"], task["pipeline"])
        if worker:
            groups[worker].append(task)
    return groups


@router.post("/portfolio-review")
def portfolio_review(item: ReviewResult):
    stamp = now()
    with database() as con:
        con.execute("""INSERT INTO desk_agent_activity(worker,started,finished,result,evidence)
                       VALUES('deal_review',?,?,?,?)""", (stamp, stamp, item.result, item.evidence))
    return {"saved": True}


def assert_claim(con, key, token):
    if not con.execute("SELECT 1 FROM deal_work WHERE id=? AND claim=? AND closed=0", (key, token)).fetchone():
        raise ValueError("The run no longer holds this task.")


@router.post("/work/{key}/handoff")
def handoff(key: str, item: Handoff):
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        ensure_manual_work(con, key)
        return finish_handoff(con, key, item)


def finish_handoff(con, key, item):
    assert_claim(con, key, item.claim)
    con.execute("""UPDATE deal_work SET owner=?,next_action=?,check_at=?,notes=?,evidence=?,
                closed=?,claim=NULL,claimed_at=NULL WHERE id=?""",
                (item.owner, item.next_action, date_time(item.check_at), item.result,
                 item.evidence, item.closed, key))
    audit(con, "Work handed off", key, item.result + " · " + item.evidence)
    con.execute("""UPDATE desk_agent_activity SET finished=?,result=?,next_owner=?,evidence=?
                   WHERE work=? AND finished IS NULL""", (now(), item.result, item.owner, item.evidence, key))
    return {"saved": True}


@router.post("/work/{key}/outreach")
def reserve_outreach(key: str, item: Outreach):
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        assert_claim(con, key, item.claim)
        con.execute("INSERT INTO deal_outreach VALUES(?,?,?,?,?,NULL)",
                    (item.recipient.casefold(), item.purpose.casefold(), key, item.approval, now()))
        audit(con, "Outreach reserved", key, item.purpose)
    return {"reserved": True}


class Recovery(Input):
    claimed_at: Text
    evidence: Text


@router.post("/work/{key}/recover")
def recover(key: str, item: Recovery):
    with database() as con:
        if not con.execute("""UPDATE deal_work SET claim=NULL,claimed_at=NULL
            WHERE id=? AND claimed_at=? AND claim IS NOT NULL""", (key, item.claimed_at)).rowcount:
            raise ValueError("The claim changed. Inspect the queue again.")
        audit(con, "Interrupted claim released", key, item.evidence)
        con.execute("""UPDATE desk_agent_activity SET finished=?,result=?,evidence=?
                       WHERE work=? AND finished IS NULL""", (now(), "Interrupted claim released", item.evidence, key))
    return {"released": True}


class Sent(Input):
    recipient: Text
    purpose: Text
    sent_reference: Text


@router.post("/work/{key}/sent")
def record_sent(key: str, item: Sent):
    with database() as con:
        if not con.execute("""UPDATE deal_outreach SET sent_reference=?
            WHERE work=? AND recipient=? AND purpose=? AND sent_reference IS NULL""",
            (item.sent_reference, key, item.recipient.casefold(), item.purpose.casefold())).rowcount:
            raise ValueError("No outstanding send reservation for this message.")
        audit(con, "Sent evidence", key, item.sent_reference)
    return {"saved": True}


def latest(con, key):
    return con.execute("SELECT * FROM deal_offers WHERE work=? ORDER BY version DESC LIMIT 1", (key,)).fetchone()


@router.post("/work/{key}/offers")
def revise(key: str, item: Revision):
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        ensure_manual_work(con, key)
        return record_revision(con, key, item)


def record_revision(con, key, item):
    current = latest(con, key)
    if (current["id"] if current else None) != item.previous:
        raise ValueError("Reload the latest offer before recording a revision.")
    if con.execute("SELECT 1 FROM deal_offers WHERE work=? AND state='Collected'", (key,)).fetchone():
        raise ValueError("Create a new deal for a repeat purchase.")
    if current and current["state"] in ("Pending", "Approved", "With buyer"):
        con.execute("UPDATE deal_offers SET state='Superseded' WHERE id=?", (current["id"],))
    version = current["version"] + 1 if current else 1
    result = con.execute("INSERT INTO deal_offers(work,version,terms,state) VALUES(?,?,?,'Pending')",
                         (key, version, item.terms.model_dump_json()))
    audit(con, "Offer for decision", key, f"Version {version} · {item.terms.evidence}")
    return {"id": result.lastrowid, "version": version}


def check_terms(terms):
    if terms.upfront_cents != 0 or not terms.funding_evidence.strip():
        raise ValueError("Document how the transaction uses zero upfront trading cash.")
    if terms.kind == "Resale":
        if None in (terms.gross_cents, terms.direct_costs_cents, terms.other_costs_cents):
            raise ValueError("Document resale revenue and full costs before approval.")
        if (terms.gross_cents <= 0 or terms.direct_costs_cents * 100 > terms.gross_cents * 85
                or terms.gross_cents <= terms.direct_costs_cents + terms.other_costs_cents):
            raise ValueError("Resale requires 15% gross margin and positive contribution.")


@router.post("/offers/{offer_id}/decision")
def decide(offer_id: int, item: Decision):
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        offer = one(con, "SELECT * FROM deal_offers WHERE id=?", (offer_id,))
        if latest(con, offer["work"])["id"] != offer_id:
            raise ValueError("Only the current version can receive a decision.")
        if item.action == "Sign":
            if offer["state"] != "Approved":
                raise ValueError("Principal must approve these exact terms before recording an agreement.")
            con.execute("UPDATE deal_offers SET state='Superseded' WHERE work=? AND state='Signed'", (offer["work"],))
            con.execute("UPDATE deal_offers SET state='Signed',agreement=? WHERE id=?", (item.evidence, offer_id))
        else:
            if offer["state"] != "Pending":
                raise ValueError("This version already received a decision.")
            if item.action == "Approve":
                check_terms(Terms.model_validate_json(offer["terms"]))
            state = "Approved" if item.action == "Approve" else "Declined"
            con.execute("UPDATE deal_offers SET state=?,approval=? WHERE id=?", (state, item.evidence, offer_id))
        audit(con, "Offer " + item.action, offer["work"], f"Version {offer['version']} · {item.evidence}")
    return {"saved": True}


@router.post("/offers/{offer_id}/settle")
def settle(offer_id: int, item: Settlement):
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        offer = one(con, "SELECT * FROM deal_offers WHERE id=?", (offer_id,))
        if offer["state"] != "Signed":
            raise ValueError("An actual signed agreement is required.")
        terms = Terms.model_validate_json(offer["terms"])
        if terms.gross_cents is not None and terms.gross_cents != item.gross:
            raise ValueError("Reconcile the actual full payment against the signed amount.")
        if item.gross == 0:
            raise ValueError("A positive cleared receipt is required.")
        if max(item.completed, item.cleared) > datetime.now(EASTERN).date():
            raise ValueError("Record the actual completion and clearance dates.")
        con.execute("""INSERT INTO deal_settlements VALUES
           (:offer,:cleared,:completed,:gross,:costs,:reserve,:receipt,:cost_evidence,:reserve_approval)""",
                    dict(offer=offer_id, **item.model_dump(mode="json")))
        con.execute("UPDATE deal_offers SET state='Collected' WHERE id=?", (offer_id,))
        con.execute("""UPDATE deal_offers SET state='Superseded' WHERE work=? AND state IN ('Approved','Pending')""",
                    (offer["work"],))
        audit(con, "Settlement", offer["work"], item.receipt)
    return {"saved": True}


def summary(con):
    work = rows(con, """SELECT id,buyer,pipeline,owner,next_action,check_at,deadline,evidence,notes,
                      priority,closed,claimed_at FROM deal_work ORDER BY closed,priority,julianday(check_at),buyer""")
    for task in work:
        task["worker"] = assigned_worker(task["owner"], task["pipeline"])
    offers = rows(con, "SELECT * FROM deal_offers ORDER BY id DESC")
    collected = 0
    signed = 0
    unpriced = 0
    pending = 0
    for offer in offers:
        terms = json.loads(offer["terms"])
        offer["terms"] = terms
        paid = con.execute("SELECT * FROM deal_settlements WHERE offer=?", (offer["id"],)).fetchone()
        offer["settlement"] = dict(paid) if paid else None
        recognized = max(paid["cleared"], paid["completed"]) if paid else None
        if recognized and FIRST <= recognized <= LAST:
            collected += paid["gross"] - paid["costs"] - paid["reserve"]
        if offer["state"] in ("Signed","Collected") and FIRST <= (terms["due"] or "") <= LAST:
            if not paid or paid["cleared"] > LAST:
                if terms["gross_cents"] is None:
                    unpriced += 1
                else:
                    signed += terms["gross_cents"]
        if offer["state"] == "Pending":
            pending += 1
    activity = rows(con, """SELECT a.worker,a.work,w.buyer,a.started,a.finished,a.result,a.next_owner,a.evidence
                       FROM desk_agent_activity a LEFT JOIN deal_work w ON w.id=a.work
                       ORDER BY a.finished IS NULL DESC,julianday(COALESCE(a.finished,a.started)) DESC,a.id DESC
                       LIMIT 20""")
    return dict(work=work, offers=offers, workers=WORKERS, activity=activity, metrics=dict(collected=collected, signed=signed,
                signed_unpriced=unpriced, pending=pending, gap=max(0, GOAL-collected)))


@router.get("")
def state():
    with database() as con:
        con.execute("BEGIN")
        return summary(con)
