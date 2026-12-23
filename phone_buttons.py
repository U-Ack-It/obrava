# SPDX-FileCopyrightText: 2026 Olivier Boukli (U-Ack-It)
# SPDX-License-Identifier: LicenseRef-UAckIt-All-Rights-Reserved
# All rights reserved. For reading and evaluation only: see LICENSE.
"""
Phone buttons: the owner answers "Approve / Decline" from a phone notification, safely.

How it works (no open port on the laptop, no login on the phone):
  1. Each button carries a one-time random code. Only its SHA-256 is stored, in the Proof Vault.
  2. Tapping the button sends the code back over a reply channel (in the app: an ntfy topic).
  3. Plain code decides, in this order: is it a code we made? never used? younger than 24 h?
     is this action allowed from a phone? is the item still waiting for an answer?
     Only then is "approved by owner (phone)" written in the Proof Vault.

Money, bank details, files and deletes are never answered from a phone: offer() refuses to make a
button for them, and redeem() checks again when the tap comes back (a code could be forged or old).
A warning can only be acknowledged, never approved. A Pause / Resume button stops all outgoing
messages at once (the emergency stop).
"""
import hashlib
import re
import secrets

TTL = 24 * 3600
CODE = re.compile(r"[A-Za-z0-9_-]{20,64}")
SWITCH = {"pause": "outbox_paused", "resume": "outbox_resumed"}


def sha(code):
    return hashlib.sha256(code.encode()).hexdigest()


class Buttons:
    def __init__(self, vault, phone_ok, warnings=(), ttl=TTL):
        """phone_ok: actions the owner may approve or decline from a phone (e.g. {"notify_crew"}).
        warnings: actions that can only be acknowledged (e.g. {"risk_alert"})."""
        self.vault, self.phone_ok, self.warnings, self.ttl = vault, set(phone_ok), set(warnings), ttl

    def allowed(self, action, decision):
        if action in self.warnings:
            return decision == "acknowledged"
        return action in self.phone_ok and decision in ("approved", "declined")

    def offer(self, items, decision, now):
        """items: [(item_id, action), ...] answered together by one tap. Returns the code, or None
        when one of them may not be answered from a phone (then the notification has no button)."""
        items = [(str(i), str(a)) for i, a in items]
        if not items or not all(self.allowed(a, decision) for _, a in items):
            return None
        code = secrets.token_urlsafe(24)
        self.vault.append({"type": "tap_offer", "sha256": sha(code), "decision": decision,
                           "items": [list(t) for t in items], "expires": now + self.ttl})
        return code

    def offer_switch(self, paused, now):
        """One button: Pause (while messages run) or Resume (while paused)."""
        code = secrets.token_urlsafe(24)
        decision = "resume" if paused else "pause"
        self.vault.append({"type": "tap_offer", "sha256": sha(code), "decision": decision,
                           "items": [], "expires": now + self.ttl})
        return decision, code

    def redeem(self, body, now, still_waiting):
        """body: what came back on the reply channel. still_waiting(item_id, action) -> bool, from the app.
        Returns (result, decision). result: "ignored" (junk, unknown or reused: nothing written),
        "expired", "app_only", "handled" (refused, written) or "done" (applied, written)."""
        code = (body or "").strip()
        if not CODE.fullmatch(code):
            return "ignored", None
        h, rows = sha(code), self.vault.entries()
        offer = next((r for r in rows if r.get("type") == "tap_offer" and r.get("sha256") == h), None)
        if offer is None or any(r.get("type") == "tap_used" and r.get("sha256") == h for r in rows):
            return "ignored", None
        decision, items = offer["decision"], [tuple(t) for t in offer["items"]]
        if decision in SWITCH and not items:                         # the emergency stop
            ok = now <= offer["expires"]
            self.vault.append({"type": "tap_used", "sha256": h, "result": "done" if ok else "expired"})
            if ok:
                self.vault.append({"type": SWITCH[decision], "by": "owner (phone)"})
            return ("done" if ok else "expired"), decision
        waiting = [t for t in items if still_waiting(*t)]
        if now > offer["expires"]:
            result = "expired"
        elif not items or not all(self.allowed(a, decision) for _, a in items):
            result = "app_only"
        elif not waiting:
            result = "handled"
        else:
            result = "done"
        self.vault.append({"type": "tap_used", "sha256": h, "result": result})
        if result != "done":
            self.vault.append({"type": "owner_action_refused", "decision": decision, "reason": f"phone tap: {result}"})
            return result, decision
        for item, action in waiting:
            self.vault.append({"type": "owner_action", "event": item, "action": action,
                               "decision": decision, "by": "owner (phone)"})
        return "done", decision
