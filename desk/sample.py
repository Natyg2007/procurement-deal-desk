"""Fictional December 2025 casebook. Amounts are integer US cents."""
from .programs import Program, Release, insert_program
from .workflow import Work, Terms, insert_work


def seed_sample(con):
    if con.execute("SELECT 1 FROM deal_work LIMIT 1").fetchone():
        return
    accounts = [
        ("pallets", "Alder Distribution", "Principal", "Review the revised fee for the first weekly pickup.",
         "240 grade A, 48 × 40 pallets every Friday. The buyer pays the yard directly and handles freight.", "Buyer intake • AD-014"),
        ("crates", "Ternfield Foods", "Buyer research", "Confirm the minimum load and next receiving date.",
         "The packaging team requested reusable produce crates on a monthly route.", "Buyer intake • TF-022"),
        ("film", "Kestrel Materials", "Supplier sourcing", "Verify the bale specification and delivered cost.",
         "The buyer confirmed a 12-ton release of clear stretch film.", "Buyer intake • KM-009"),
        ("textiles", "Finch Spinning", "Deal review", "Check inspection costs and the proposed payment window.",
         "Cotton offcuts for a trial mill run. Repeat purchases depend on acceptance.", "Buyer intake • FS-031"),
    ]
    for rank, (key, buyer, owner, action, notes, evidence) in enumerate(accounts, 1):
        insert_work(con, Work(id=key, buyer=buyer, pipeline="Private", owner=owner,
                              next_action=action, notes=notes, check_at="2025-12-12T09:00:00-05:00",
                              evidence=evidence, priority=rank))
    for version, fee, status in [(1, 48000, "Superseded"), (2, 36000, "Pending")]:
        terms = Terms(kind="Referral", exact_terms=f"${fee // 100} for the first completed pickup of 240 accepted pallets.",
                      evidence=f"Sample fee memo • AD-014 / v{version}", recommendation="Approve this release after confirming the pickup.",
                      repeat_upside="Each future pickup requires a separate written release.",
                      due="2025-12-19", gross_cents=fee, direct_costs_cents=0, other_costs_cents=0,
                      upfront_cents=0, funding_evidence="Buyer pays the pallet yard directly.")
        con.execute("INSERT INTO deal_offers(work,version,terms,state) VALUES('pallets',?,?,?)",
                    (version, terms.model_dump_json(), status))
    for day, worker, owner, result in [
        (8, "buyer_research", "Supplier sourcing", "Confirmed 240 grade A pallets per weekly pickup."),
        (9, "supplier_sourcing", "Deal review", "Matched a yard to the buyer’s size and freight requirements."),
        (10, "deal_review", "Principal", "Revised the first-release fee from $480 to $360."),
    ]:
        stamp = f"2025-12-{day:02}T10:00:00-05:00"
        con.execute("""INSERT INTO desk_agent_activity
            (worker,work,started,finished,result,next_owner,evidence) VALUES(?,'pallets',?,?,?,?,?)""",
            (worker, stamp, stamp, result, owner, "Sample handoff • AD-014"))


def seed_program(con):
    # Link the existing fictional release on upgrade as well as on first startup.
    key = "alder-weekly"
    if con.execute("SELECT 1 FROM buying_programs WHERE id=?", (key,)).fetchone():
        return
    if not con.execute("SELECT 1 FROM deal_work WHERE id='pallets' AND buyer='Alder Distribution'").fetchone():
        return
    insert_program(con, key, Program(buyer="Alder Distribution", unit="pallets",
                   specification="Grade A • 48 × 40 inches • Friday pickup",
                   cadence="Weekly", first_pickup="2025-12-12", periods=4, target=240,
                   evidence="Buyer intake • AD-014"))
    release = Release(period=0, quantity=240, fee_per_unit_cents=150, due="2025-12-19",
                      reference="AD-014-A", funding_evidence="Buyer pays the pallet yard directly.")
    con.execute("INSERT INTO program_releases VALUES('pallets',?,?,?,?,?)",
                (key, release.period, release.quantity, release.reference, release.model_dump_json()))
