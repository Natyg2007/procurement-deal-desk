CREATE TABLE IF NOT EXISTS deal_work (
    id TEXT PRIMARY KEY,
    buyer TEXT NOT NULL,
    pipeline TEXT NOT NULL,
    owner TEXT NOT NULL,
    next_action TEXT NOT NULL,
    check_at TEXT NOT NULL,
    deadline TEXT,
    evidence TEXT NOT NULL,
    notes TEXT NOT NULL,
    priority INTEGER NOT NULL,
    closed INTEGER NOT NULL DEFAULT 0,
    claim TEXT UNIQUE,
    claimed_at TEXT
);
CREATE TABLE IF NOT EXISTS deal_offers (
    id INTEGER PRIMARY KEY, work TEXT NOT NULL REFERENCES deal_work,
    version INTEGER NOT NULL, terms TEXT NOT NULL, state TEXT NOT NULL,
    approval TEXT, agreement TEXT, UNIQUE(work, version)
);
CREATE TABLE IF NOT EXISTS deal_settlements (
    offer INTEGER PRIMARY KEY REFERENCES deal_offers,
    cleared TEXT NOT NULL, completed TEXT NOT NULL,
    gross INTEGER NOT NULL, costs INTEGER NOT NULL, reserve INTEGER NOT NULL,
    receipt TEXT NOT NULL UNIQUE, cost_evidence TEXT NOT NULL, reserve_approval TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deal_outreach (
    recipient TEXT NOT NULL, purpose TEXT NOT NULL, work TEXT NOT NULL REFERENCES deal_work,
    approval TEXT NOT NULL, reserved_at TEXT NOT NULL, sent_reference TEXT,
    PRIMARY KEY (recipient,purpose)
);
CREATE TABLE IF NOT EXISTS desk_agent_activity (
    id INTEGER PRIMARY KEY, worker TEXT NOT NULL, work TEXT REFERENCES deal_work,
    started TEXT, finished TEXT, result TEXT, next_owner TEXT, evidence TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS desk_active_worker_claim
    ON desk_agent_activity(work) WHERE finished IS NULL;

CREATE TABLE IF NOT EXISTS buying_programs (
    id TEXT PRIMARY KEY,
    buyer TEXT NOT NULL,
    specification TEXT NOT NULL,
    unit TEXT NOT NULL,
    cadence TEXT NOT NULL CHECK (cadence IN ('Weekly','Monthly')),
    first_pickup TEXT NOT NULL,
    periods INTEGER NOT NULL CHECK (periods BETWEEN 1 AND 24),
    target INTEGER NOT NULL CHECK (target > 0),
    evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS program_releases (
    work TEXT PRIMARY KEY REFERENCES deal_work(id),
    program TEXT NOT NULL REFERENCES buying_programs(id),
    period INTEGER NOT NULL CHECK (period >= 0),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    reference TEXT COLLATE NOCASE NOT NULL,
    request_json TEXT NOT NULL,
    UNIQUE(program, reference)
);
CREATE INDEX IF NOT EXISTS releases_by_period ON program_releases(program, period);

CREATE TABLE IF NOT EXISTS release_reviews (
    work TEXT PRIMARY KEY REFERENCES program_releases(work),
    stage TEXT NOT NULL CHECK(stage IN ('Buyer research','Supplier sourcing','Deal review','Principal')),
    bids TEXT NOT NULL,
    selected_bid TEXT,
    intake_bids TEXT NOT NULL
);
