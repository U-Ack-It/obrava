# SPDX-FileCopyrightText: 2026 Olivier Boukli (U-Ack-It)
# SPDX-License-Identifier: LicenseRef-UAckIt-All-Rights-Reserved
# All rights reserved. For reading and evaluation only: see LICENSE.
"""
Break tests: sabotage one safety rule at a time (in a temporary copy) and check that the tests notice.
A break test PASSES when the test suite FAILS. If a sabotage slips through, the tests are too weak.

Run: python3 break_tests.py
"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BREAKS = [
    # (what the sabotage does, file, exact text, replacement)
    ("chain not linked", "proof_vault.py", "prev=_last_hash(f))", "prev=GENESIS)"),
    ("no file lock", "proof_vault.py", "fcntl.flock(f, fcntl.LOCK_EX)", "pass"),
    ("verify ignores order", "proof_vault.py", 'if row.get("prev") != prev or digest(row) != claimed:', "if digest(row) != claimed:"),
    ("verify ignores edits", "proof_vault.py", 'if row.get("prev") != prev or digest(row) != claimed:', 'if row.get("prev") != prev:'),
    ("entry sets its own hash", "proof_vault.py", "if not isinstance(entry, dict) or RESERVED & entry.keys():", "if not isinstance(entry, dict):"),
    ("proof code skips the chain", "proof_vault.py", "if not ok or not 1 <= line <= len(rows):", "if not 1 <= line <= len(rows):"),
    ("code stored in clear", "phone_buttons.py", '"items": [list(t) for t in items], "expires": now + self.ttl})',
     '"items": [list(t) for t in items], "expires": now + self.ttl, "code": code})'),
    ("money gets a button", "phone_buttons.py", "if not items or not all(self.allowed(a, decision) for _, a in items):\n            return None",
     "if not items:\n            return None"),
    ("warning can be approved", "phone_buttons.py", 'return decision == "acknowledged"', "return True"),
    ("same tap works twice", "phone_buttons.py", 'if offer is None or any(r.get("type") == "tap_used" and r.get("sha256") == h for r in rows):',
     "if offer is None:"),
    ("buttons never expire", "phone_buttons.py", 'if now > offer["expires"]:', "if False:"),
    ("no re-check on the tap", "phone_buttons.py", 'elif not items or not all(self.allowed(a, decision) for _, a in items):\n            result = "app_only"',
     'elif False:\n            result = "app_only"'),
    ("answered items re-answered", "phone_buttons.py", "waiting = [t for t in items if still_waiting(*t)]", "waiting = items"),
    ("old pause button works", "phone_buttons.py", 'ok = now <= offer["expires"]', "ok = True"),
    ("unapproved sent", "outbox.py", "if not approved:\n            return []", "if False:\n            return []"),
    ("unknown sender relayed", "outbox.py", "if sender not in self.known:", "if False:"),
    ("links sent", "outbox.py", 'elif any(LINK.search(t or "") for t in texts.values()):', "elif False:"),
    ("office gets crew messages", "outbox.py", 'FIELD = {"foreman", "crew"}', 'FIELD = {"foreman", "crew", "office"}'),
    ("sender gets own message", "outbox.py", "in FIELD and p != sender}", "in FIELD}"),
    ("STOP ignored", "outbox.py", "if self.opted_out(rows, phone):", "if False:"),
    ("planned twice", "outbox.py", 'if any(r.get("type") in ("outbox_planned", "outbox_blocked")', 'if False and any(r.get("type") in ("outbox_planned", "outbox_blocked")'),
    ("no attempt written first", "outbox.py", 'self.vault.append({"type": "outbox_attempt", "id": mid, "n": n})', "pass"),
    ("crash -> sent again", "outbox.py", "if mid not in final and tries[mid] > results[mid]:", "if False:"),
    ("retry without waiting", "outbox.py", "if mid in final or (retry_at.get(mid) or 0) > now:", "if mid in final:"),
    ("never gives up", "outbox.py", "elif n >= self.max_tries:", "elif False:"),
    ("wakes the crew at night", "outbox.py", "if hour >= start or hour < end:\n            return notes, reached", "if False:\n            return notes, reached"),
    ("no hourly limit", "outbox.py", "room = self.max_per_hour - sum(", "room = 999 - sum("),
    ("pause ignored", "outbox.py", "if self.paused(rows):\n            return notes, reached", "if False:\n            return notes, reached"),
    ("control characters kept", "outbox.py", 'return CONTROL.sub(" ", text or "").strip()[:self.max_len]', 'return (text or "").strip()'),
]


def main():
    ok_all = True
    for name, fname, old, new in BREAKS:
        work = tempfile.mkdtemp()
        for f in glob.glob(os.path.join(HERE, "*.py")):
            shutil.copy(f, work)
        shutil.copytree(os.path.join(HERE, "tests"), os.path.join(work, "tests"))
        path = os.path.join(work, fname)
        with open(path, encoding="utf-8") as f:
            src = f.read()
        if src.count(old) != 1:
            print(f"SETUP ERROR  {name}: text to sabotage not found exactly once")
            ok_all = False
            continue
        with open(path, "w", encoding="utf-8") as f:
            f.write(src.replace(old, new))
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=work,
                           capture_output=True, text=True, timeout=300)
        caught = r.returncode != 0
        failed = [l.split("(")[0].replace("FAIL: ", "").replace("ERROR: ", "").strip()
                  for l in r.stderr.splitlines() if l.startswith(("FAIL:", "ERROR:"))]
        ok_all &= caught
        print(f"{'CAUGHT ' if caught else 'MISSED!'}  {name:<28} -> {', '.join(failed[:2])}")
        shutil.rmtree(work, ignore_errors=True)
    print(f"\nBREAK TESTS: {len(BREAKS)} sabotages, {'all caught' if ok_all else 'SOMETHING WAS MISSED'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
