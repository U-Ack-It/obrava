# SPDX-FileCopyrightText: 2026 Olivier Boukli (U-Ack-It)
# SPDX-License-Identifier: LicenseRef-UAckIt-All-Rights-Reserved
# All rights reserved. For reading and evaluation only: see LICENSE.
import fcntl
import json
import multiprocessing
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import proof_vault as pv


def _writer(path, who, n):
    v = pv.Vault(path)
    for i in range(n):
        v.append({"type": "event", "who": who, "i": i})


class ProofVaultTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "vault.jsonl")
        self.v = pv.Vault(self.path)
        for i in range(5):
            self.v.append({"type": "event", "text": f"message {i}", "accent": "Llegó el acero"})

    def lines(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read().splitlines()

    def write(self, lines):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def test_intact_chain(self):
        self.assertEqual(pv.verify(self.path), (True, None))
        rows = self.v.entries()
        self.assertEqual(rows[0]["prev"], pv.GENESIS)
        self.assertTrue(all(rows[i]["prev"] == rows[i - 1]["hash"] for i in range(1, 5)))

    def test_empty_or_missing_vault_is_intact(self):
        self.assertEqual(pv.verify(os.path.join(self.dir, "none.jsonl")), (True, None))

    def test_edit_of_a_past_line_is_found(self):
        lines = self.lines()
        row = json.loads(lines[2])
        row["text"] = "message 2 (edited)"
        lines[2] = json.dumps(row, ensure_ascii=False)
        self.write(lines)
        self.assertEqual(pv.verify(self.path), (False, 3))

    def test_deleted_line_is_found(self):
        lines = self.lines()
        del lines[1]
        self.write(lines)
        self.assertEqual(pv.verify(self.path), (False, 2))

    def test_reordered_lines_are_found(self):
        lines = self.lines()
        lines[1], lines[2] = lines[2], lines[1]
        self.write(lines)
        self.assertEqual(pv.verify(self.path), (False, 2))

    def test_line_typed_by_hand_is_found(self):
        self.write(self.lines() + ['{"type": "owner_action", "decision": "approved"}'])
        self.assertEqual(pv.verify(self.path), (False, 6))
        self.write(self.lines()[:-1] + ["not json at all"])
        self.assertEqual(pv.verify(self.path), (False, 6))

    def test_entry_cannot_set_its_own_hash_or_time(self):
        for bad in ({"hash": "x"}, {"prev": "x"}, {"ts": 1}, "text"):
            with self.assertRaises(ValueError):
                self.v.append(bad)

    def test_new_vault_object_continues_the_same_chain(self):
        pv.Vault(self.path).append({"type": "event", "text": "from another program"})
        self.assertEqual(pv.verify(self.path), (True, None))

    def test_four_programs_writing_at_once_keep_one_chain(self):
        procs = [multiprocessing.Process(target=_writer, args=(self.path, w, 40)) for w in range(4)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(60)
        self.assertEqual(len(self.lines()), 5 + 160)
        self.assertEqual(pv.verify(self.path), (True, None))

    def test_writer_waits_while_another_holds_the_lock(self):
        done = threading.Event()
        with open(self.path, "a+b") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            t = threading.Thread(target=lambda: (pv.Vault(self.path).append({"type": "late"}), done.set()))
            t.start()
            time.sleep(0.3)
            self.assertFalse(done.is_set(), "a second writer got in while the file was locked")
        t.join(5)
        self.assertTrue(done.is_set())
        self.assertEqual(pv.verify(self.path), (True, None))

    def test_proof_code_catches_a_full_rewrite(self):
        code, n = pv.proof_code(self.path)
        self.assertRegex(code, r"^[0-9A-F]{4}(-[0-9A-F]{4}){3}$")
        self.assertEqual(n, 5)
        self.assertTrue(pv.check_code(self.path, code.lower(), 5))
        # Someone with the laptop rewrites line 2 AND recomputes every hash after it.
        rows = self.v.entries()
        rows[1]["text"] = "message 1 (rewritten)"
        prev, out = pv.GENESIS, []
        for r in rows:
            r = {k: v for k, v in r.items() if k != "hash"}
            r["prev"] = prev
            r["hash"] = prev = pv.digest(r)
            out.append(json.dumps(r, ensure_ascii=False))
        self.write(out)
        self.assertEqual(pv.verify(self.path), (True, None))      # the chain alone can be rebuilt...
        self.assertFalse(pv.check_code(self.path, code, 5))       # ...the code written down cannot

    def test_proof_code_needs_an_intact_chain_and_a_real_line(self):
        code, n = pv.proof_code(self.path)
        self.assertFalse(pv.check_code(self.path, code, 6))
        lines = self.lines()
        row = json.loads(lines[0])
        row["text"] = "edited"
        lines[0] = json.dumps(row)
        self.write(lines)
        self.assertFalse(pv.check_code(self.path, code, 5))


if __name__ == "__main__":
    unittest.main()
