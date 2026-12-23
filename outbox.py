# SPDX-FileCopyrightText: 2026 Olivier Boukli (U-Ack-It)
# SPDX-License-Identifier: LicenseRef-UAckIt-All-Rights-Reserved
# All rights reserved. For reading and evaluation only: see LICENSE.
"""
Outbox: what the owner approved really goes out, once, and nothing else does.

No AI in this file. Plain code decides, and every step is written in the Proof Vault:
  1. Only an item the owner approved is sent. The outbox reads the approval from the Vault itself;
     it does not take the caller's word for it.
  2. Never relays a message that came from an unknown number. Never sends a link.
  3. Only to people on the crew list, never to someone who texted STOP.
  4. One message per (item, action, person), ever.
  5. The attempt is written BEFORE sending. If the program dies in that second, the message is
     marked "maybe sent" and the owner is told. It is never sent twice by guessing.
  6. A failed send is retried (after 1, 5, 15, 60 min), then the owner is told.
  7. Quiet hours (21:00-7:00): crew messages wait for the morning. At most 20 per hour.
  8. One Pause switch stops everything (from the laptop or a phone button).
"""
import hashlib
import re
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

FIELD = {"foreman", "crew"}
STOP_WORDS = {"stop", "stopall", "unsubscribe", "cancel", "end", "quit"}
START_WORDS = {"start", "unstop"}
LINK = re.compile(r"https?://|www\.|\b[a-z0-9-]+\.(com|net|org|io|co|app|ly|me|info|biz|xyz)\b", re.I)
CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")
NOTE = {"unknown_sender": "Not sent: that message came from an unknown number. Tell the crew yourself if it is real.",
        "link": "Not sent: the text has a link. Tell the crew yourself.",
        "no_crew": "Not sent: nobody on the crew list to tell.",
        "opted_out": "{name} texted STOP. Tell them another way.",
        "gave_up": "{name} did not get: {text} Tell them yourself.",
        "crashed": "Not sure {name} got: {text} The program stopped while sending. Check with them; it will NOT be sent again."}


def msg_id(item, action, phone):
    return hashlib.sha256(f"{item}|{action}|{phone}".encode()).hexdigest()[:16]


class Outbox:
    def __init__(self, vault, people, known, tz="America/New_York", quiet=(21, 7), max_per_hour=20,
                 retry=(60, 300, 900, 3600), max_len=600):
        """people: {phone: {"name": "Juan", "role": "foreman"}}; known: phones whose messages may be relayed."""
        self.vault, self.people, self.known, self.tz = vault, people, set(known), ZoneInfo(tz)
        self.quiet, self.max_per_hour, self.retry, self.max_len = quiet, max_per_hour, list(retry), max_len
        self.max_tries = len(self.retry) + 1

    def clean(self, text):
        return CONTROL.sub(" ", text or "").strip()[:self.max_len]

    # ---- switches written in the Vault ----
    def keyword(self, phone, word):
        """Records STOP / START sent by a phone. The last one from that phone decides."""
        w = (word or "").strip().lower()
        if w in STOP_WORDS | START_WORDS:
            self.vault.append({"type": "opt_keyword", "from": phone, "keyword": w})

    def opted_out(self, rows, phone):
        last = None
        for r in rows:
            if r.get("type") == "opt_keyword" and r.get("from") == phone:
                last = r.get("keyword")
        return last in STOP_WORDS

    def pause(self, by):
        self.vault.append({"type": "outbox_paused", "by": by})

    def resume(self, by):
        self.vault.append({"type": "outbox_resumed", "by": by})

    def paused(self, rows):
        state = [r["type"] for r in rows if r.get("type") in ("outbox_paused", "outbox_resumed")]
        return bool(state) and state[-1] == "outbox_paused"

    # ---- 1. plan: approved item -> queued messages (or a clear "not sent" for the owner) ----
    def plan(self, item, action, sender, texts, now):
        """texts: {phone: text in that person's language}. Returns notes for the owner."""
        rows = self.vault.entries()
        if any(r.get("type") in ("outbox_planned", "outbox_blocked") and (r.get("item"), r.get("action")) == (item, action)
               for r in rows):
            return []                                            # planned once, ever
        approved = any(r.get("type") == "owner_action" and r.get("decision") == "approved"
                       and (r.get("event"), r.get("action")) == (item, action) for r in rows)
        if not approved:
            return []                                            # nothing to do until the owner says yes
        crew = {p: t for p, t in texts.items() if self.people.get(p, {}).get("role") in FIELD and p != sender}
        if sender not in self.known:
            reason = "unknown_sender"
        elif any(LINK.search(t or "") for t in texts.values()):
            reason = "link"
        elif not crew:
            reason = "no_crew"
        else:
            reason = None
        if reason:
            self.vault.append({"type": "outbox_blocked", "item": item, "action": action, "reason": reason})
            return [("not_sent", NOTE[reason])]
        self.vault.append({"type": "outbox_planned", "item": item, "action": action})
        notes = []
        for phone, text in crew.items():
            name = self.people[phone]["name"]
            if self.opted_out(rows, phone):
                self.vault.append({"type": "outbox_skipped", "item": item, "to": phone, "reason": "opted_out"})
                notes.append(("not_sent", NOTE["opted_out"].format(name=name)))
                continue
            text = self.clean(text)
            self.vault.append({"type": "outbox_queued", "id": msg_id(item, action, phone), "to": phone, "name": name,
                               "text": text, "text_sha256": hashlib.sha256(text.encode()).hexdigest(), "queued_at": now})
        return notes

    # ---- 2. send what is due ----
    def send_due(self, channel, now):
        """channel.send_to(phone, text) -> True when delivered. Returns (owner notes, names reached)."""
        rows, notes, reached = self.vault.entries(), [], []
        queued = {r["id"]: r for r in rows if r.get("type") == "outbox_queued"}
        final = {r["id"] for r in rows if r.get("type") in ("outbox_sent", "outbox_gave_up", "outbox_maybe")}
        tries = Counter(r["id"] for r in rows if r.get("type") == "outbox_attempt")
        results = Counter(r["id"] for r in rows if r.get("type") in ("outbox_sent", "outbox_failed"))
        retry_at = {r["id"]: r["retry_at"] for r in rows if r.get("type") == "outbox_failed"}
        for mid, q in queued.items():                          # an attempt with no result = died mid-send
            if mid not in final and tries[mid] > results[mid]:
                self.vault.append({"type": "outbox_maybe", "id": mid})
                notes.append(("maybe_sent", NOTE["crashed"].format(name=q["name"], text=q["text"])))
                final.add(mid)
        if self.paused(rows):
            return notes, reached
        hour = datetime.fromtimestamp(now, self.tz).hour
        start, end = self.quiet
        if hour >= start or hour < end:
            return notes, reached
        room = self.max_per_hour - sum(1 for r in rows if r.get("type") == "outbox_sent" and r.get("at", 0) > now - 3600)
        for mid, q in queued.items():
            if room <= 0:
                break
            if mid in final or (retry_at.get(mid) or 0) > now:
                continue
            n = tries[mid] + 1
            self.vault.append({"type": "outbox_attempt", "id": mid, "n": n})      # BEFORE the send
            try:
                ok, why = bool(channel.send_to(q["to"], q["text"])), "channel refused"
            except Exception as x:                               # never print it: it may hold a token
                ok, why = False, type(x).__name__
            if ok:
                self.vault.append({"type": "outbox_sent", "id": mid, "n": n, "at": now})
                reached.append(q["name"])
                room -= 1
            elif n >= self.max_tries:
                self.vault.append({"type": "outbox_failed", "id": mid, "n": n, "reason": why, "retry_at": None})
                self.vault.append({"type": "outbox_gave_up", "id": mid})
                notes.append(("not_delivered", NOTE["gave_up"].format(name=q["name"], text=q["text"])))
            else:
                self.vault.append({"type": "outbox_failed", "id": mid, "n": n, "reason": why,
                                   "retry_at": now + self.retry[n - 1]})
        return notes, reached
