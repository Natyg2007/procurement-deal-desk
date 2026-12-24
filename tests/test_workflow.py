import concurrent.futures
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from desk import app, workflow as dealdesk, store


class DealDeskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        location = patch.object(store, "DB", Path(tmp.name) / "test.sqlite3")
        location.start()
        self.addCleanup(location.stop)
        self.client = TestClient(app.create_app(seed=False))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.post("/work", dict(id="demo", buyer="Sample buyer", pipeline="Private", owner="Buyer research",
                  next_action="Check reply", check_at="2025-12-16T08:00:00-05:00", evidence="demo thread"))
        self.terms = dict(kind="Referral", exact_terms="20% paid on purchase", evidence="test reply",
                          recommendation="Review amount", repeat_upside="Unknown", due="2025-12-29",
                          upfront_cents=0, funding_evidence="Buyer pays seller directly")
        self.receipt = dict(completed="2025-12-28", cleared="2025-12-29", gross=100000,
                            costs=10000, reserve=27000, receipt="test-receipt", cost_evidence="cost invoices",
                            reserve_approval="Principal approved $270 for this settlement")

    def post(self, path, data, expected=200):
        response = self.client.post("/api/desk" + path, json=data)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def metrics(self):
        return self.client.get("/api/desk").json()["metrics"]

    def offer(self, previous=None):
        return self.post("/work/demo/offers", dict(previous=previous, terms=self.terms))["id"]

    def decide(self, offer, action, expected=200):
        return self.post(f"/offers/{offer}/decision", dict(action=action, evidence="test exact version"), expected)

    def signed(self):
        offer = self.offer()
        self.decide(offer, "Approve")
        self.decide(offer, "Sign")
        return offer

    def test_matching_buyers_and_unsigned_offer_contribute_zero(self):
        self.offer()
        self.assertEqual(self.metrics(),dict(collected=0, signed=0, signed_unpriced=0, pending=1, gap=1000000))

    def test_change_requires_new_approval_and_preserves_signed_history(self):
        first = self.signed()
        self.terms.update(gross_cents=100000, exact_terms="Fixed fee of $1,000")
        revision = self.offer(first)
        self.assertEqual(self.metrics()["signed_unpriced"], 1)
        self.decide(revision, "Sign", 422)
        self.decide(first, "Approve", 422)
        self.decide(revision, "Approve")
        self.decide(revision, "Sign")
        self.assertEqual(self.metrics()["signed"], 100000)
        self.assertEqual(self.metrics()["signed_unpriced"], 0)

    def test_january_payment_and_completion_boundary(self):
        offer = self.signed()
        self.receipt["cleared"] = "2026-01-02"
        with patch.object(dealdesk, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 1, 3, tzinfo=dealdesk.EASTERN)
            self.post(f"/offers/{offer}/settle",self.receipt)
        self.assertEqual(self.metrics()["collected"], 0)
        self.assertEqual(self.metrics()["gap"], 1000000)

    def test_receipt_costs_reserve_and_double_count(self):
        offer = self.signed()
        with patch.object(dealdesk, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 12, 30, tzinfo=dealdesk.EASTERN)
            self.post(f"/offers/{offer}/settle", self.receipt)
            self.post(f"/offers/{offer}/settle", self.receipt, 422)
        self.assertEqual(self.metrics()["collected"], 63000)
        self.assertEqual(self.metrics()["gap"], 937000)

    def test_parallel_claim_and_interrupted_outreach(self):
        def attempt(_):
            return self.client.post("/api/desk/work/demo/claim", json={})
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, range(2)))
        self.assertEqual(sorted(x.status_code for x in results), [200,422])
        token = next(x.json()["claim"] for x in results if x.status_code == 200)
        msg = dict(claim=token,recipient="example@example.com",purpose="ask-fee",approval="test approval")
        self.post("/work/demo/outreach",msg)
        work = next(w for w in self.client.get("/api/desk").json()["work"] if w["id"] == "demo")
        self.post("/work/demo/recover",dict(claimed_at=work["claimed_at"],evidence="Checked interrupted run"))
        self.post("/work/demo/outreach",msg,422)
        msg["claim"]=self.post("/work/demo/claim",{})["claim"]
        self.post("/work/demo/outreach",msg,409)

    def test_zero_cash_and_resale_floor(self):
        self.terms.update(kind="Resale", gross_cents=10000, direct_costs_cents=8600, other_costs_cents=0)
        first = self.offer()
        self.decide(first, "Approve", 422)
        self.terms.update(direct_costs_cents=8500, upfront_cents=1)
        second = self.offer(first)
        self.decide(second, "Approve", 422)
        self.terms["upfront_cents"] = 0
        self.decide(self.offer(second), "Approve")

    def test_specialists_only_claim_due_tasks_in_their_lane(self):
        for key, owner, pipeline, time in (
            ("private", "Buyer research", "Private", "2000-01-01"),
            ("public", "Buyer research", "Public", "2000-01-01"),
            ("supplier", "Supplier sourcing", "Private", "2000-01-01"),
            ("decision", "Principal", "Private", "2000-01-01"),
            ("later", "Deal review", "Private", "2099-01-01"),
        ):
            self.post("/work", dict(id=key, buyer=key, pipeline=pipeline, owner=owner,
                      next_action="Check evidence", check_at=time+"T08:00:00-05:00", evidence="Fixture"))
        groups = self.client.get("/api/desk/dispatch").json()
        for role, key in (("buyer_research","private"),("public_notices","public"),("supplier_sourcing","supplier")):
            self.assertIn(key, [item["id"] for item in groups[role]])
        assigned = {item["id"] for group in groups.values() for item in group}
        self.assertFalse(assigned.intersection({"decision","later"}))
        self.post("/work/private/claim?worker=supplier_sourcing", {}, 422)
        self.post("/work/later/claim?worker=deal_review", {}, 422)
        self.post("/work/decision/claim?worker=deal_review", {}, 422)
        claim = self.post("/work/public/claim?worker=public_notices", {})["claim"]
        self.assertNotIn("public", [i["id"] for i in self.client.get("/api/desk/dispatch").json()["public_notices"]])
        self.post("/work/public/handoff", dict(claim=claim, owner="Supplier sourcing",
                  next_action="Check delivered costs", check_at="2000-01-01T00:00:00Z",
                  result="Confirmed quantities", evidence="Current buyer specification"))
        self.assertIn("public", [i["id"] for i in self.client.get("/api/desk/dispatch").json()["supplier_sourcing"]])
        event = self.client.get("/api/desk").json()["activity"][0]
        self.assertEqual((event["worker"],event["next_owner"]), ("public_notices","Supplier sourcing"))
        self.assertTrue(event["finished"])


if __name__ == "__main__":
    unittest.main()
