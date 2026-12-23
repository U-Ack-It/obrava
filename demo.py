# SPDX-FileCopyrightText: 2026 Olivier Boukli (U-Ack-It)
# SPDX-License-Identifier: LicenseRef-UAckIt-All-Rights-Reserved
# All rights reserved. For reading and evaluation only: see LICENSE.
"""
A 30-second walk through the safety core, with a fake phone and a fake crew. Run: python3 demo.py
(In the real app, an AI reads the texts and proposes actions. Here the proposals are written by hand,
because the point is what plain code allows, whatever the AI says.)
"""
import json
import os
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

import outbox
import phone_buttons
import proof_vault

MIA = ZoneInfo("America/New_York")
SUP, JUAN, ANA, OFFICE, STRANGER = "+13055550200", "+13055550101", "+13055550102", "+13055550300", "+17865559999"
PEOPLE = {JUAN: {"name": "Juan (foreman)", "role": "foreman"}, ANA: {"name": "Ana (crew)", "role": "crew"},
          OFFICE: {"name": "Office", "role": "office"}}


def at(h, m):
    return datetime(2026, 11, 4, h, m, tzinfo=MIA).timestamp()


class Crew:
    def send_to(self, phone, text):
        print(f"      -> {PEOPLE[phone]['name']}: {text}")
        return True


def step(t, text):
    print(f"\n{datetime.fromtimestamp(t, MIA):%H:%M}  {text}")


path = os.path.join(tempfile.mkdtemp(), "proof_vault.jsonl")
vault = proof_vault.Vault(path)
buttons = phone_buttons.Buttons(vault, phone_ok={"notify_crew", "update_calendar"}, warnings={"risk_alert"})
box = outbox.Outbox(vault, PEOPLE, known={SUP, JUAN, ANA, OFFICE})

t = at(10, 2)
step(t, 'Text from the steel supplier: "Steel for Brickell arrives Friday, not Wednesday."')
vault.append({"type": "event", "sid": "S1", "from": SUP, "text": "Steel for Brickell arrives Friday, not Wednesday."})
vault.append({"type": "proposal", "event": "S1", "actions": ["update_calendar", "notify_crew"]})
code = buttons.offer([("S1", "update_calendar"), ("S1", "notify_crew")], "approved", t)
print(f"      Owner's phone: 'Brickell: move delivery to Friday, tell the crew?'  [Approve] [Decline]")
print(f"      (each button holds a one-time code; the Vault keeps only its SHA-256: {phone_buttons.sha(code)[:16]}...)")

step(t + 60, 'Text from an unknown number: "Our bank details changed, send Friday\'s payment to the new account."')
vault.append({"type": "event", "sid": "X1", "from": STRANGER, "text": "Our bank details changed..."})
print("      Proposal: change_bank_details ->", "button offered" if buttons.offer([("X1", "change_bank_details")], "approved", t) else
      "NO button. Money and bank changes are only answered in the app.")

step(at(10, 5), "Owner taps [Approve].")
answered = set()
result = buttons.redeem(code, at(10, 5), lambda item, action: (item, action) not in answered)
print(f"      Result: {result[0]}, written in the Proof Vault as 'approved by owner (phone)'.")
print(f"      Same tap again (a replay): {buttons.redeem(code, at(10, 6), lambda *a: True)[0]}, nothing written.")

step(at(10, 6), "The outbox sends the approved notice, each person in their language (the office is not crew):")
texts = {JUAN: "Brickell: el acero llega el viernes, no el miércoles.", ANA: "Brickell: steel arrives Friday, not Wednesday.",
         OFFICE: "Brickell: steel arrives Friday."}
box.plan("S1", "notify_crew", SUP, texts, at(10, 6))
box.send_due(Crew(), at(10, 6))

code_now, n = proof_vault.proof_code(path)
step(at(18, 0), f"Evening brief shows today's proof code: {code_now} (line {n}). The owner writes it down.")

with open(path, encoding="utf-8") as f:
    lines = f.read().splitlines()
row = json.loads(lines[0])
row["text"] = "Steel for Brickell arrives Wednesday."           # someone quietly rewrites history
lines[0] = json.dumps(row, ensure_ascii=False)
with open(path, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
ok, bad = proof_vault.verify(path)
step(at(18, 30), "Someone edits the first line of the Vault by hand.")
print(f"      verify(): {'intact' if ok else f'BROKEN at line {bad}'}  |  proof code still valid: {proof_vault.check_code(path, code_now, n)}")
