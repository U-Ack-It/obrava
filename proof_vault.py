# SPDX-FileCopyrightText: 2026 Olivier Boukli (U-Ack-It)
# SPDX-License-Identifier: LicenseRef-UAckIt-All-Rights-Reserved
# All rights reserved. For reading and evaluation only: see LICENSE.
"""
Proof Vault: an append-only, hash-chained log of everything the assistant saw, proposed and did.

Each line is one JSON entry that carries the hash of the line before it. Editing, deleting or
reordering any past line breaks the chain, and `verify()` names the first broken line.

    v = Vault("proof_vault.jsonl")
    v.append({"type": "event", "from": "+13055550200", "text": "Steel arrives Friday"})
    verify("proof_vault.jsonl")          # (True, None) or (False, line_number)
    proof_code("proof_vault.jsonl")      # ("3F9A-C21B-77D0-1E4A", 1250): write it down once a day

Several programs can write the same Vault (web server, owner app, alert watcher): a file lock lets
one writer in at a time, and the previous hash is read from the file, never from memory, so two
writers can't fork the chain. Standard library only (Linux/macOS: uses fcntl).
"""
import fcntl
import hashlib
import json
import os
import threading
import time

GENESIS = "GENESIS"
RESERVED = {"ts", "prev", "hash"}


def digest(entry):
    """SHA-256 of the entry in one canonical form (sorted keys), so the same entry always hashes the same."""
    return hashlib.sha256(json.dumps(entry, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Vault:
    def __init__(self, path, clock=time.time):
        self.path, self._clock, self._lock = path, clock, threading.Lock()

    def append(self, entry):
        """Adds one entry and returns it with its time, the previous hash and its own hash."""
        if not isinstance(entry, dict) or RESERVED & entry.keys():
            raise ValueError("an entry is a dict and may not set ts, prev or hash itself")
        with self._lock, open(self.path, "a+b") as f:
            fcntl.flock(f, fcntl.LOCK_EX)              # released when the file closes, or if the program dies
            row = dict(entry, ts=round(self._clock(), 3), prev=_last_hash(f))
            row["hash"] = digest(row)
            f.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
            f.flush()
            os.fsync(f.fileno())                        # on disk before we say it happened
            return row

    def entries(self):
        if not os.path.exists(self.path):
            return []
        with open(self.path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]


def _last_hash(f):
    """Hash of the last line of the open file. Reads backwards, so a big Vault stays fast."""
    f.seek(0, 2)
    pos, buf = f.tell(), b""
    while pos > 0:
        step = min(65536, pos)
        pos -= step
        f.seek(pos)
        buf = f.read(step) + buf
        lines = buf.rstrip(b"\n").split(b"\n")
        if len(lines) > 1 or pos == 0:
            return json.loads(lines[-1])["hash"] if lines[-1] else GENESIS
    return GENESIS


def verify(path):
    """(True, None) if every line is intact and in order, else (False, number of the first bad line)."""
    prev = GENESIS
    if not os.path.exists(path):
        return True, None
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            try:
                row = json.loads(line)
                claimed = row.pop("hash")
            except (ValueError, KeyError, AttributeError):
                return False, n                         # not JSON, or no hash: someone edited by hand
            if row.get("prev") != prev or digest(row) != claimed:
                return False, n
            prev = claimed
    return True, None


def code_of(h):
    """First 64 bits of a hash, easy to read aloud: 3F9A-C21B-77D0-1E4A. Too long to match by trial and error."""
    h = h[:16].upper()
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def proof_code(path):
    """(code, line count) for the newest line. The owner writes it down; later, check_code() proves
    that nothing up to that line was rewritten since, even by someone with access to the laptop."""
    rows = Vault(path).entries()
    return (code_of(rows[-1]["hash"]), len(rows)) if rows else (None, 0)


def check_code(path, code, line):
    """True only if the whole chain is intact AND line `line` still carries the code written down."""
    ok, _ = verify(path)
    rows = Vault(path).entries()
    if not ok or not 1 <= line <= len(rows):
        return False
    return code_of(rows[line - 1]["hash"]) == code.strip().upper()
