import concurrent.futures
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from desk import store
from desk.app import create_app


class ProgramTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = patch.object(store, "DB", Path(temp.name) / "sample.sqlite3")
        db.start()
        self.addCleanup(db.stop)
        self.client = TestClient(create_app(seed=False))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        response = self.client.post("/api/desk/programs", json={
            "buyer": "Example distribution", "specification": "Grade A",
            "unit": "pallets", "cadence": "Monthly", "first_pickup": "2024-01-31",
            "periods": 3, "target": 100, "evidence": "Sample purchase schedule",
        })
        self.assertEqual(response.status_code, 201, response.text)
        self.url = "/api/desk/programs/" + response.json()["id"] + "/releases"
        self.release = dict(period=1, quantity=70, fee_per_unit_cents=150,
                            reference="FEB-1", funding_evidence="Buyer pays yard", due="2024-03-01")

    def schedule(self):
        return self.client.get("/api/desk/programs").json()[0]["schedule"]

    def test_calendar_anchors_do_not_drift_after_leap_february(self):
        self.assertEqual([s["pickup"] for s in self.schedule()],
                         ["2024-01-31", "2024-02-29", "2024-03-31"])

    def test_duplicate_is_safe_and_changes_require_a_new_reference(self):
        results = [self.client.post(self.url, json=self.release) for _ in range(2)]
        self.assertEqual(results[0].status_code, 200)
        self.assertEqual(results[0].json(), results[1].json())
        conflict = self.client.post(self.url, json=dict(self.release, quantity=10))
        self.assertEqual(conflict.status_code, 422)
        self.assertEqual(self.schedule()[1]["remaining"], 30)
        state = self.client.get("/api/desk").json()
        self.assertEqual(len(state["work"]), 1)
        self.assertEqual(state["metrics"]["collected"], 0)
        self.assertEqual(state["offers"][0]["terms"]["gross_cents"], 10500)
        self.assertEqual(state["offers"][0]["state"], "Pending")

    def test_concurrent_split_cannot_exceed_a_single_pickup(self):
        def create(ref):
            return self.client.post(self.url, json=dict(self.release, reference=ref)).status_code
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(create, ["A", "B"])), [200, 422])
        self.assertEqual(self.schedule()[1]["remaining"], 30)
        # A later month has its own capacity and needs its own fee approval.
        create_next = self.client.post(self.url, json=dict(self.release, period=2,
                                       reference="MAR-1", due="2024-04-01"))
        self.assertEqual(create_next.status_code, 200)
        self.assertEqual(self.client.get("/api/desk").json()["metrics"]["pending"], 2)

    def test_invalid_requests_leave_no_work_or_fee(self):
        for changes in [dict(period=3), dict(due="2024-02-28"), dict(quantity=101),
                        dict(fee_per_unit_cents=0), dict(funding_evidence=" ")]:
            with self.subTest(changes=changes):
                self.assertEqual(self.client.post(self.url, json=dict(self.release, **changes)).status_code, 422)
        self.assertEqual(self.client.get("/api/desk").json()["work"], [])
        self.assertEqual(self.schedule()[1]["allocated"], 0)

    def test_restart_links_existing_sample_once(self):
        with TestClient(create_app()) as first:
            programs = first.get("/api/desk/programs").json()
        with TestClient(create_app()) as restarted:
            self.assertEqual(restarted.get("/api/desk/programs").json(), programs)
        alder = next(p for p in programs if p["id"] == "alder-weekly")
        self.assertEqual(alder["schedule"][0]["releases"][0]["work"], "pallets")
        self.assertEqual(alder["schedule"][1]["remaining"], 240)
