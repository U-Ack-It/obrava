# SPDX-FileCopyrightText: 2026 Olivier Boukli (U-Ack-It)
# SPDX-License-Identifier: LicenseRef-UAckIt-All-Rights-Reserved
# All rights reserved. For reading and evaluation only: see LICENSE.
import os
import sys
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import outbox as ob
import phone_buttons as pb
import proof_vault as pv

MIA = ZoneInfo("America/New_York")
SUP, JUAN, ANA, OFFICE, STRANGER = "+13055550200", "+13055550101", "+13055550102", "+13055550300", "+17865559999"
PEOPLE = {JUAN: {"name": "Juan", "role": "foreman"}, ANA: {"name": "Ana", "role": "crew"},
          OFFICE: {"name": "Office", "role": "office"}, SUP: {"name": "Steel supplier", "role": "supplier"}}
TEXTS = {JUAN: "Brickell: la entrega del acero pasó al viernes.", ANA: "Brickell: steel delivery moved to Friday."}


def at(h, m=0, day=4):
    return datetime(2026, 11, day, h, m, tzinfo=MIA).timestamp()


class Channel:
    def __init__(self, vault, fail=False):
        self.vault, self.fail, self.sent, self.saw_attempt = vault, fail, [], []

    def send_to(self, phone, text):
        self.saw_attempt.append(any(r.get("type") == "outbox_attempt" for r in self.vault.entries()))
        if self.fail:
            raise ConnectionError("down")
        self.sent.append((phone, text))
        return True


class OutboxTest(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "vault.jsonl")
        self.v = pv.Vault(self.path)
        self.o = ob.Outbox(self.v, PEOPLE, known={SUP, JUAN, ANA, OFFICE})
        self.ch = Channel(self.v)

    def approve(self, item="S1", action="notify_crew"):
        self.v.append({"type": "owner_action", "event": item, "action": action, "decision": "approved", "by": "owner"})

    def rows(self, kind):
        return [r for r in self.v.entries() if r.get("type") == kind]

    def test_approved_message_goes_out_once_to_the_crew_only(self):
        self.approve()
        self.assertEqual(self.o.plan("S1", "notify_crew", SUP, dict(TEXTS, **{OFFICE: "x", SUP: "y"}), at(10)), [])
        notes, reached = self.o.send_due(self.ch, at(10))
        self.assertEqual(sorted(reached), ["Ana", "Juan"])
        self.assertEqual({p for p, _ in self.ch.sent}, {JUAN, ANA})
        self.assertEqual(self.o.plan("S1", "notify_crew", SUP, TEXTS, at(10, 5)), [])
        self.o.send_due(self.ch, at(10, 5))
        self.assertEqual(len(self.ch.sent), 2)
        self.assertEqual(len(self.rows("outbox_queued")), 2)              # planned once, ever
        self.assertEqual(pv.verify(self.path), (True, None))

    def test_the_sender_is_not_sent_their_own_message(self):
        self.approve()
        self.o.plan("S1", "notify_crew", JUAN, TEXTS, at(10))
        self.o.send_due(self.ch, at(10))
        self.assertEqual([p for p, _ in self.ch.sent], [ANA])

    def test_not_approved_means_not_sent(self):
        self.v.append({"type": "owner_action", "event": "S1", "action": "notify_crew", "decision": "declined"})
        self.assertEqual(self.o.plan("S1", "notify_crew", SUP, TEXTS, at(10)), [])
        self.o.plan("S2", "notify_crew", SUP, TEXTS, at(10))             # no answer at all
        self.o.send_due(self.ch, at(10))
        self.assertEqual((self.ch.sent, self.rows("outbox_queued")), ([], []))

    def test_message_from_an_unknown_number_is_never_relayed(self):
        self.approve()
        notes = self.o.plan("S1", "notify_crew", STRANGER, TEXTS, at(10))
        self.o.send_due(self.ch, at(10))
        self.assertEqual(self.ch.sent, [])
        self.assertIn("unknown number", notes[0][1])
        self.assertEqual(self.o.plan("S1", "notify_crew", STRANGER, TEXTS, at(10, 5)), [])   # told once, not every pass

    def test_a_link_is_never_sent(self):
        self.approve()
        for i, link in enumerate(("http://pay.example", "www.bit.ly/x", "check acme-pay.co now")):
            self.approve(f"L{i}")
            notes = self.o.plan(f"L{i}", "notify_crew", SUP, {JUAN: link}, at(10))
            self.assertIn("link", notes[0][1])
        self.o.send_due(self.ch, at(10))
        self.assertEqual(self.ch.sent, [])

    def test_stop_is_respected_and_start_undoes_it(self):
        self.o.keyword(JUAN, " STOP ")
        self.approve()
        notes = self.o.plan("S1", "notify_crew", SUP, TEXTS, at(10))
        self.o.send_due(self.ch, at(10))
        self.assertEqual([p for p, _ in self.ch.sent], [ANA])
        self.assertIn("Juan texted STOP", notes[0][1])
        self.o.keyword(JUAN, "start")
        self.approve("S2")
        self.o.plan("S2", "notify_crew", SUP, TEXTS, at(11))
        self.o.send_due(self.ch, at(11))
        self.assertIn(JUAN, [p for p, _ in self.ch.sent])

    def test_the_attempt_is_written_before_the_send(self):
        self.approve()
        self.o.plan("S1", "notify_crew", SUP, TEXTS, at(10))
        self.o.send_due(self.ch, at(10))
        self.assertEqual(self.ch.saw_attempt, [True, True])

    def test_a_crash_mid_send_is_reported_and_never_resent(self):
        self.approve()
        self.o.plan("S1", "notify_crew", SUP, {JUAN: TEXTS[JUAN]}, at(10))
        mid = self.rows("outbox_queued")[0]["id"]
        self.v.append({"type": "outbox_attempt", "id": mid, "n": 1})     # ...and the laptop died here
        notes, _ = self.o.send_due(self.ch, at(10, 1))
        self.assertEqual(notes[0][0], "maybe_sent")
        self.o.send_due(self.ch, at(10, 30))
        self.assertEqual(self.ch.sent, [])

    def test_failed_sends_retry_with_waits_then_the_owner_is_told(self):
        self.approve()
        self.o.plan("S1", "notify_crew", SUP, {JUAN: TEXTS[JUAN]}, at(10))
        down = Channel(self.v, fail=True)
        self.o.send_due(down, at(10))
        self.o.send_due(down, at(10, 0) + 30)                            # too early: no second try
        self.assertEqual(len(self.rows("outbox_attempt")), 1)
        t, notes = at(10), []
        for wait in (60, 300, 900, 3600):
            t += wait
            notes, _ = self.o.send_due(down, t)
        self.assertEqual(len(self.rows("outbox_attempt")), 5)
        self.assertEqual(notes[0][0], "not_delivered")
        self.o.send_due(self.ch, t + 9999)
        self.assertEqual(self.ch.sent, [])

    def test_quiet_hours_wait_for_the_morning(self):
        self.approve()
        self.o.plan("S1", "notify_crew", SUP, TEXTS, at(22))
        self.o.send_due(self.ch, at(23))
        self.o.send_due(self.ch, at(6, 59, day=5))
        self.assertEqual(self.ch.sent, [])
        self.o.send_due(self.ch, at(7, 0, day=5))
        self.assertEqual(len(self.ch.sent), 2)

    def test_at_most_20_messages_per_hour(self):
        for i in range(13):
            self.approve(f"M{i}")
            self.o.plan(f"M{i}", "notify_crew", SUP, TEXTS, at(10))
        self.o.send_due(self.ch, at(10))
        self.assertEqual(len(self.ch.sent), 20)
        self.o.send_due(self.ch, at(10, 30))
        self.assertEqual(len(self.ch.sent), 20)
        self.o.send_due(self.ch, at(11, 1))
        self.assertEqual(len(self.ch.sent), 26)

    def test_pause_stops_everything_until_resume(self):
        self.approve()
        self.o.plan("S1", "notify_crew", SUP, TEXTS, at(10))
        self.o.pause("owner (laptop)")
        self.o.send_due(self.ch, at(10))
        self.assertEqual(self.ch.sent, [])
        self.o.resume("owner (laptop)")
        self.o.send_due(self.ch, at(10, 1))
        self.assertEqual(len(self.ch.sent), 2)

    def test_control_characters_are_removed_and_length_capped(self):
        self.approve()
        self.o.plan("S1", "notify_crew", SUP, {JUAN: "ok\x1b[31m\x07" + "a" * 900}, at(10))
        self.o.send_due(self.ch, at(10))
        text = self.ch.sent[0][1]
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x07", text)
        self.assertLessEqual(len(text), 600)

    def test_end_to_end_phone_tap_then_outbox(self):
        b = pb.Buttons(self.v, phone_ok={"notify_crew"})
        code = b.offer([("S1", "notify_crew")], "approved", at(9))
        self.o.plan("S1", "notify_crew", SUP, TEXTS, at(9, 1))           # before the tap: nothing queued
        self.o.send_due(self.ch, at(9, 1))
        self.assertEqual(self.ch.sent, [])
        self.assertEqual(b.redeem(code, at(9, 2), lambda i, a: True), ("done", "approved"))
        self.o.plan("S1", "notify_crew", SUP, TEXTS, at(9, 3))
        _, code = b.offer_switch(paused=False, now=at(9, 3))
        self.assertEqual(b.redeem(code, at(9, 4), lambda i, a: True), ("done", "pause"))
        self.o.send_due(self.ch, at(9, 5))                                 # paused from the phone
        self.assertEqual(self.ch.sent, [])
        self.o.resume("owner (laptop)")
        self.o.send_due(self.ch, at(9, 6))
        self.assertEqual(len(self.ch.sent), 2)
        self.assertEqual(pv.verify(self.path), (True, None))


if __name__ == "__main__":
    unittest.main()
