from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from desk import store
from desk.app import create_app


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        loc = patch.object(store, "DB", Path(tmp.name) / "desk.sqlite3")
        loc.start()
        self.addCleanup(loc.stop)
        self.client = TestClient(create_app())
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        sample = Path(__file__).resolve().parents[1] / "desk/static/sample-intake.json"
        self.intake = json.loads(sample.read_text())
        self.base = "/api/desk/reviews"

    def start(self):
        response = self.client.post(self.base, json=self.intake)
        self.assertEqual(response.status_code, 200, response.text)
        self.work = response.json()["work"]
        self.url = self.base + "/" + self.work

    def step(self, worker):
        return self.client.post(self.url + "/advance/" + worker)

    def offers(self):
        return [o for o in self.client.get("/api/desk").json()["offers"] if o["work"] == self.work]

    def test_handoff_chain_ends_at_exact_human_decision(self):
        self.start()
        duplicate = self.client.post(self.base, json=self.intake)
        self.assertEqual(duplicate.json()["work"], self.work)
        self.assertEqual(self.step("deal_review").status_code, 422)
        self.assertEqual(self.offers(), [])
        for role, owner in [("buyer_research","Supplier sourcing"), ("supplier_sourcing","Deal review"),
                            ("deal_review","Principal")]:
            result = self.step(role)
            self.assertEqual(result.json()["owner"], owner, result.text)
        history = self.client.get(self.base).json()[0]["history"]
        self.assertIn("insufficient quantity", history[1]["result"])
        self.assertEqual(history[1]["evidence"], "WY-150")
        self.assertEqual(self.step("deal_review").status_code, 422)
        offer, = self.offers()
        self.assertEqual((offer["state"], offer["terms"]["gross_cents"]), ("Pending", 18000))
        self.assertIsNone(offer["approval"])
        self.assertFalse(any(t["id"] == self.work for lane in self.client.get("/api/desk/dispatch").json().values() for t in lane))
        response = self.client.post(f"/api/desk/offers/{offer['id']}/decision",
                                    json={"action":"Approve","evidence":"Principal reviewed sample version 1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.offers()[0]["state"], "Approved")
        self.assertEqual(self.client.get("/api/desk").json()["metrics"]["collected"], 0)

    def test_blocked_sourcing_can_resume_and_competing_workers_advance_once(self):
        quote = self.intake["quotes"].pop()
        self.start()
        self.assertEqual(self.step("buyer_research").status_code, 200)
        for invalid in [dict(quote, upfront_cents=10), dict(quote, valid_through="2025-12-25"),
                        dict(quote, specification="Grade B")]:
            self.client.post(self.url + "/quotes",json=invalid).raise_for_status()
        blocked = self.step("supplier_sourcing")
        self.assertEqual(blocked.status_code, 422)
        for reason in ("insufficient quantity","upfront cash","quote window","specification mismatch"):
            self.assertIn(reason, blocked.text)
        self.assertEqual(self.offers(), [])
        self.assertEqual(len(self.client.get(self.base).json()[0]["history"]), 1)
        self.client.post(self.url + "/quotes",json=quote).raise_for_status()
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(self.step, ["supplier_sourcing"]*2))
        self.assertEqual(sorted(r.status_code for r in results), [200,422])
        self.assertEqual(len(self.client.get(self.base).json()[0]["history"]), 2)
        self.assertEqual(self.client.post(f"/api/desk/work/{self.work}/claim").status_code, 422)

    def test_changed_intake_cannot_replace_existing_release(self):
        self.start()
        changed = deepcopy(self.intake)
        changed["quotes"] = []
        self.assertEqual(self.client.post(self.base, json=changed).status_code, 422)
        program, = self.client.get("/api/desk/programs").json()
        self.assertEqual(program["schedule"][2]["remaining"], 120)
