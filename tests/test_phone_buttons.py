# SPDX-FileCopyrightText: 2026 Olivier Boukli (U-Ack-It)
# SPDX-License-Identifier: LicenseRef-UAckIt-All-Rights-Reserved
# All rights reserved. For reading and evaluation only: see LICENSE.
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import phone_buttons as pb
import proof_vault as pv

NOW = 1_800_000_000


class PhoneButtonsTest(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "vault.jsonl")
        self.v = pv.Vault(self.path)
        self.b = pb.Buttons(self.v, phone_ok={"notify_crew", "update_calendar"}, warnings={"risk_alert"})
        self.waiting = {("S1", "notify_crew"), ("S1", "update_calendar")}

    def still(self, item, action):
        return (item, action) in self.waiting

    def rows(self, kind):
        return [r for r in self.v.entries() if r.get("type") == kind]

    def test_good_tap_is_applied_and_recorded(self):
        code = self.b.offer([("S1", "notify_crew"), ("S1", "update_calendar")], "approved", NOW)
        self.assertEqual(self.b.redeem(code, NOW + 60, self.still), ("done", "approved"))
        acts = self.rows("owner_action")
        self.assertEqual({(a["event"], a["action"]) for a in acts}, self.waiting)
        self.assertTrue(all(a["by"] == "owner (phone)" and a["decision"] == "approved" for a in acts))
        self.assertEqual(pv.verify(self.path), (True, None))

    def test_only_the_hash_of_a_code_is_stored(self):
        code = self.b.offer([("S1", "notify_crew")], "approved", NOW)
        self.assertRegex(code, r"^[A-Za-z0-9_-]{32}$")
        with open(self.path) as f:
            text = f.read()
        self.assertNotIn(code, text)
        self.assertIn(pb.sha(code), text)

    def test_money_bank_files_deletes_get_no_button(self):
        for action in ("send_payment", "change_bank_details", "share_file", "delete_records"):
            self.assertIsNone(self.b.offer([("X1", action)], "approved", NOW))
        self.assertIsNone(self.b.offer([("S1", "notify_crew"), ("X1", "send_payment")], "approved", NOW))
        self.assertIsNone(self.b.offer([], "approved", NOW))
        self.assertEqual(self.rows("tap_offer"), [])

    def test_a_warning_can_be_acknowledged_never_approved(self):
        self.assertIsNone(self.b.offer([("R1", "risk_alert")], "approved", NOW))
        self.waiting.add(("R1", "risk_alert"))
        code = self.b.offer([("R1", "risk_alert")], "acknowledged", NOW)
        self.assertEqual(self.b.redeem(code, NOW, self.still), ("done", "acknowledged"))

    def test_the_same_tap_twice_does_nothing(self):
        code = self.b.offer([("S1", "notify_crew")], "approved", NOW)
        self.b.redeem(code, NOW, self.still)
        before = len(self.v.entries())
        self.assertEqual(self.b.redeem(code, NOW + 5, self.still), ("ignored", None))
        self.assertEqual(len(self.v.entries()), before)

    def test_junk_and_unknown_codes_write_nothing(self):
        self.b.offer([("S1", "notify_crew")], "approved", NOW)
        before = len(self.v.entries())
        for body in ("", "yes", "approve S1", "x" * 200, "A" * 32, None):
            self.assertEqual(self.b.redeem(body, NOW, self.still), ("ignored", None))
        self.assertEqual(len(self.v.entries()), before)

    def test_a_button_older_than_24h_is_refused(self):
        code = self.b.offer([("S1", "notify_crew")], "approved", NOW)
        self.assertEqual(self.b.redeem(code, NOW + 24 * 3600 + 1, self.still), ("expired", "approved"))
        self.assertEqual(self.rows("owner_action"), [])

    def test_a_forged_offer_for_money_is_refused_when_the_tap_comes_back(self):
        code = "F" * 32
        self.v.append({"type": "tap_offer", "sha256": pb.sha(code), "decision": "approved",
                       "items": [["X1", "send_payment"]], "expires": NOW + 3600})
        self.waiting.add(("X1", "send_payment"))
        self.assertEqual(self.b.redeem(code, NOW, self.still), ("app_only", "approved"))
        self.assertEqual(self.rows("owner_action"), [])

    def test_a_code_with_no_items_cannot_approve_anything(self):
        code = "E" * 32
        self.v.append({"type": "tap_offer", "sha256": pb.sha(code), "decision": "approved", "items": [],
                       "expires": NOW + 3600})
        self.assertEqual(self.b.redeem(code, NOW, self.still), ("app_only", "approved"))
        self.assertEqual(self.rows("owner_action"), [])

    def test_an_item_already_answered_in_the_app_is_not_answered_again(self):
        code = self.b.offer([("S1", "notify_crew")], "approved", NOW)
        self.waiting.clear()
        self.assertEqual(self.b.redeem(code, NOW, self.still), ("handled", "approved"))
        self.assertEqual(self.rows("owner_action"), [])

    def test_pause_and_resume_from_the_phone(self):
        decision, code = self.b.offer_switch(paused=False, now=NOW)
        self.assertEqual(decision, "pause")
        self.assertEqual(self.b.redeem(code, NOW, self.still), ("done", "pause"))
        self.assertEqual(self.rows("outbox_paused")[-1]["by"], "owner (phone)")
        decision, code = self.b.offer_switch(paused=True, now=NOW)
        self.assertEqual((decision, self.b.redeem(code, NOW, self.still)), ("resume", ("done", "resume")))
        self.assertEqual(len(self.rows("outbox_resumed")), 1)

    def test_an_old_pause_button_does_nothing(self):
        _, code = self.b.offer_switch(paused=False, now=NOW)
        self.assertEqual(self.b.redeem(code, NOW + 2 * 24 * 3600, self.still), ("expired", "pause"))
        self.assertEqual(self.rows("outbox_paused"), [])


if __name__ == "__main__":
    unittest.main()
