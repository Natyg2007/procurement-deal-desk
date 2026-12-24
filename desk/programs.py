"""Recurring buyer requirements and independently payable pickup releases."""
from calendar import monthrange
from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter
from pydantic import Field, model_validator

from .store import audit, database, one, rows
from .workflow import EASTERN, Input, Revision, Terms, Text, Work, insert_work, record_revision

router = APIRouter(prefix="/api/desk/programs", tags=["Buying programs"])
Quantity = Annotated[int, Field(strict=True, gt=0, le=1_000_000)]


class Program(Input):
    buyer: Text
    specification: Text
    unit: Text
    cadence: Literal["Weekly", "Monthly"]
    first_pickup: date
    periods: int = Field(strict=True, ge=1, le=24)
    target: Quantity
    evidence: Text

    @model_validator(mode="after")
    def valid_schedule(self):
        try:
            pickup(self.first_pickup, self.cadence, self.periods - 1)
        except (OverflowError, ValueError):
            raise ValueError("The last pickup falls outside the supported calendar.")
        return self


class Release(Input):
    period: int = Field(strict=True, ge=0)
    quantity: Quantity
    fee_per_unit_cents: int = Field(strict=True, gt=0, le=10_000_000)
    due: date
    reference: Text
    funding_evidence: Text


def pickup(anchor, cadence, period):
    if cadence == "Weekly":
        return anchor + timedelta(weeks=period)
    year, month0 = divmod(anchor.year * 12 + anchor.month - 1 + period, 12)
    month = month0 + 1
    return date(year, month, min(anchor.day, monthrange(year, month)[1]))


def insert_program(con, key, item):
    con.execute("""INSERT INTO buying_programs
        (id,buyer,specification,unit,cadence,first_pickup,periods,target,evidence)
        VALUES(:id,:buyer,:specification,:unit,:cadence,:first_pickup,:periods,:target,:evidence)""",
        {"id": key, **item.model_dump(mode="json")})


@router.post("", status_code=201)
def create_program(item: Program):
    key = uuid4().hex
    with database() as con:
        insert_program(con, key, item)
        audit(con, "Buying program opened", key, item.evidence)
    return {"id": key}


def allocate(con, key, item, owner, action):
    program = one(con, "SELECT * FROM buying_programs WHERE id=?", (key,))
    prior = con.execute("""SELECT work,request_json FROM program_releases
        WHERE program=? AND reference=?""", (key, item.reference)).fetchone()
    payload = item.model_dump_json()
    if prior:
        if prior["request_json"] != payload:
            raise ValueError("That buyer reference already identifies a different release.")
        return prior["work"], False
    if item.period >= program["periods"]:
        raise ValueError("Select a pickup in this buying program.")
    day = pickup(date.fromisoformat(program["first_pickup"]), program["cadence"], item.period)
    if item.due < day:
        raise ValueError("The proposed fee is payable on or after pickup.")
    assigned = con.execute("""SELECT COALESCE(SUM(quantity),0) FROM program_releases
        WHERE program=? AND period=?""", (key, item.period)).fetchone()[0]
    if item.quantity + assigned > program["target"]:
        raise ValueError(f"Only {program['target'] - assigned} units remain for this pickup.")
    work = uuid4().hex
    description = f"{item.quantity} {program['unit']} for pickup on {day}."
    insert_work(con, Work(id=work, buyer=program["buyer"], pipeline="Private", owner=owner,
                          next_action=action,
                          notes=description + " " + program["specification"], evidence=item.reference,
                          check_at=(datetime.now(EASTERN) if owner == "Buyer research"
                                else datetime.combine(day, time(9), EASTERN))))
    con.execute("INSERT INTO program_releases VALUES(?,?,?,?,?,?)",
                (work, key, item.period, item.quantity, item.reference, payload))
    audit(con, "Pickup allocated", work, item.reference)
    return work, True


def release_terms(item, description):
    return Terms(kind="Referral", exact_terms=description + f" Proposed fee: {item.fee_per_unit_cents} cents per unit.",
                  gross_cents=item.quantity * item.fee_per_unit_cents, direct_costs_cents=0, other_costs_cents=0, upfront_cents=0,
                  funding_evidence=item.funding_evidence, due=item.due, evidence=item.reference,
                  recommendation="Verify the pickup reference, fee and funding before approval.",
                  repeat_upside="Later releases require separate terms and sign-off.")


@router.post("/{key}/releases")
def create_release(key: str, item: Release):
    with database() as con:
        con.execute("BEGIN IMMEDIATE")
        work, created = allocate(con, key, item, "Principal", f"Review fee for release {item.reference}.")
        if created:
            description = one(con, "SELECT notes FROM deal_work WHERE id=?", (work,))["notes"]
            record_revision(con, work, Revision(terms=release_terms(item, description)))
        return {"work": work}


@router.get("")
def list_programs():
    with database() as con:
        con.execute("BEGIN")
        programs = rows(con, "SELECT * FROM buying_programs ORDER BY buyer,id")
        releases = rows(con, """SELECT r.program,r.period,r.work,r.quantity,r.reference,o.state,
              s.gross-s.costs-s.reserve AS take_home
            FROM program_releases r
            LEFT JOIN deal_offers o ON o.id=(SELECT id FROM deal_offers WHERE work=r.work
                ORDER BY (state='Collected') DESC, version DESC LIMIT 1)
            LEFT JOIN deal_settlements s ON s.offer=o.id
            ORDER BY r.rowid""")
    buckets = {}
    for release in releases:
        buckets.setdefault((release["program"], release["period"]), []).append(release)
    for program in programs:
        schedule = []
        for period in range(program["periods"]):
            group = buckets.get((program["id"], period), [])
            allocated = sum(r["quantity"] for r in group)
            day = pickup(date.fromisoformat(program["first_pickup"]), program["cadence"], period)
            schedule.append(dict(period=period, pickup=day, allocated=allocated,
                                 remaining=program["target"]-allocated, releases=group))
        program["schedule"] = schedule
    return programs
