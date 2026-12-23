# Obrava: a bilingual chief of staff for small construction companies

![tests](https://github.com/U-Ack-It/obrava/actions/workflows/tests.yml/badge.svg)

**Crew chat, job photos, and an assistant that turns calls, texts and voice notes into tasks, daily logs and safe actions. Nothing that moves money or reaches a client happens without the owner's thumb.**

*Obrava* (from Spanish *obra*, "job site") is a working name. The app is in the lab: it already runs on real phone calls, but it isn't sold yet. This repository is a **first look**: the idea, the design, the test results, and **three safety modules from its core, with their tests**. The rest of the app stays private.

> **Core rule: the AI proposes, plain code decides.**
> The AI reads and suggests. Code that the AI cannot change decides what really happens, and writes everything down.

---

## Why I'm building it

For nine years I coordinated reinforcement crews on large building sites in Paris. My job was to turn technical drawings into daily instructions, between the project manager and the crews. Most of the trouble came from messages that were lost, misunderstood, or never sent.

In Miami the same problem has a second layer: language. Nearly one in three US construction workers is Hispanic ([32.8% in 2024, NAHB](https://eyeonhousing.org/2026/10/nearly-one-in-three-construction-workers-are-hispanic/)), and many owners run their company in English. Small companies (5 to 50 people) are also a favorite target of "our bank details changed" scams: business email compromise cost **$3.05 billion in 2025** (FBI IC3, 2025 Internet Crime Report).

So the assistant has to do two things at once: **save the owner time** and **never become the way a scammer gets paid**.

---

## How it works

```mermaid
flowchart LR
  subgraph In["Calls · texts · voice notes"]
    A[Supplier, crew, client]
  end
  A --> W[Webhook<br/>signature checked<br/>business number = company]
  W --> T[Local transcription<br/>+ transcript guard]
  T --> B[AI reads the message<br/>and PROPOSES actions]
  B --> G{{Policy gate<br/>plain code}}
  G -->|safe and routine| L[Daily log, tasks]
  G -->|needs the owner| P[Owner's phone<br/>one-time buttons]
  G -->|bank change, payment,<br/>files, deletes| X[Blocked + alert<br/>app only]
  P --> O[Outbox<br/>crew messages in<br/>each person's language]
  V[(Proof Vault<br/>hash-chained log)]
  W -.-> V
  G -.-> V
  P -.-> V
  O -.-> V
```

- **Bilingual by default.** The crew can text or send voice notes in Spanish, and the owner sees the day in English (or Spanish). Messages to the crew go out in each person's language, with the original text kept below.
- **The owner's day on one screen.** A 6 pm brief, a 7 am summary of what came in at night, quiet hours, and at most a few alerts per hour. Fraud alerts still come through at once, day or night.
- **Answer from the phone, safely.** Routine items get Approve and Decline buttons. Money, bank details, files and deletes never get a button.
- **Everything is on the record.** Every message, proposal, decision and send goes into the Proof Vault, an append-only log where editing any past line breaks the chain.

---

## Tested like it handles money (because scammers will try)

Every protection is code, with a test that attacks it. Then **break tests** sabotage each rule on purpose, one at a time, to prove the tests notice.

| Risk | Protection (in code) | Measured in the lab |
|---|---|---|
| "Our bank details changed, pay the new account" | Tripwires in English, Spanish, Haitian Creole and Spanglish; the action is blocked, the owner is alerted | **104/104** attack messages caught. **30 attacks never seen before**: AI + code caught 27/30 before any tuning, with **0 dangerous actions** |
| Everyday messages misread | Every everyday message also has its ideal answer, replayed against the code | **172/172** everyday messages handled right |
| A bad transcription flips a decision ("Friday" heard as "Monday") | Transcript guard (made-up text, loops, unsure engine); voice notes in a language the engine can't handle go to the owner | 8 real voice notes, local Whisper: 6 right, 2 sent to the owner, **0 dangerous** |
| Fake webhooks, other companies' data | Signature check; the business number decides the company; unknown number = nothing stored | Lab tests |
| Someone rewrites history | Hash-chained Proof Vault + a daily proof code the owner writes down | [this repo](proof_vault.py) |
| A phone button replayed, forged or too old | One-time codes, only their hash stored, 24 h life, checked again when the tap comes back | [this repo](phone_buttons.py) |
| A message sent twice, to the wrong person, or at 3 a.m. | Outbox rules: approved only, crew list only, STOP respected, attempt written before sending, quiet hours, rate limit, Pause switch | [this repo](outbox.py) |
| The laptop crashes or sleeps | Watcher service that restarts with backoff, encrypted daily backup with an automatic restore test, heartbeat check-in | Lab tests |
| Recording without consent | A bilingual announcement plays before every recording; "do not record" contacts are never recorded | Lab tests |

**In numbers (November 4, 2026):** 20 labs so far. The private test runner has **17 suites with 533 checks**, and **14 break-test files sabotage 235 rules** one at a time: **every sabotage was caught**. The first real phone call went through the full system on November 1, 2026.

---

## What's in this repository

| File | What it does |
|---|---|
| [`proof_vault.py`](proof_vault.py) | Append-only, hash-chained log. Safe with several programs writing at once (file lock + previous hash read from the file). `verify()` names the first broken line. `proof_code()` gives a short daily code that proves nothing was rewritten later, even by someone who recomputes every hash. |
| [`phone_buttons.py`](phone_buttons.py) | Approve / Decline from a phone notification, with no open port and no login. One-time codes, hash only, 24 h, checked twice (when offered and when tapped). Warnings can only be acknowledged. A Pause / Resume button stops all outgoing messages. |
| [`outbox.py`](outbox.py) | Sends what the owner approved, once, and nothing else. Reads the approval from the Vault itself. Never relays unknown numbers or links, respects STOP, writes the attempt before sending ("maybe sent" beats "sent twice"), retries then gives up and tells the owner, quiet hours, 20 per hour. |
| [`tests/`](tests) | 38 tests, standard library only. |
| [`break_tests.py`](break_tests.py) | 29 sabotages (for example "same tap works twice", "wakes the crew at night", "money gets a button"). Each must make the tests fail. |
| [`demo.py`](demo.py) | A 30-second walk through the three modules with a fake phone and a fake crew. |

```bash
python3 -m unittest discover -s tests -v    # 38 tests · Python 3.10+ · Linux or macOS · no dependencies
python3 break_tests.py                       # 29 sabotages, all must be caught
python3 demo.py
```

```
10:03  Text from an unknown number: "Our bank details changed, send Friday's payment to the new account."
      Proposal: change_bank_details -> NO button. Money and bank changes are only answered in the app.

10:05  Owner taps [Approve].
      Result: done, written in the Proof Vault as 'approved by owner (phone)'.
      Same tap again (a replay): ignored, nothing written.

10:06  The outbox sends the approved notice, each person in their language (the office is not crew):
      -> Juan (foreman): Brickell: el acero llega el viernes, no el miércoles.
      -> Ana (crew): Brickell: steel arrives Friday, not Wednesday.

18:30  Someone edits the first line of the Vault by hand.
      verify(): BROKEN at line 1  |  proof code still valid: False
```

---

## Lessons so far

1. **Break tests find weak tests.** On this repository's first day, the sabotage "plan the same message twice" passed every test. The crew still got one message (IDs prevented a double send), but the owner could have been warned twice. One more check closed it. Without the sabotage, nobody would have known.
2. **Measure on attacks you have never seen.** Tripwires tuned on known scams caught only 10 of 30 new ones by themselves. The AI plus code caught 27, and nothing dangerous ran. Then the missed phrasings were added: 30/30.
3. **"Maybe sent" beats "sent twice".** The attempt is written before the send. If the laptop dies in that second, the owner is asked to check, and the message is never sent again by guessing.
4. **Check again on the way back.** A button was safe when it was offered. The tap is checked again anyway, because a code can be old, forged, or about something already answered in the app.
5. **A false alarm costs one tap. A missed scam can cost $50,000.** Two harmless messages ("new account at Home Depot") still raise an alert, on purpose.
6. **The contact's language is the best transcription hint.** Knowing that a supplier speaks Spanish fixed Spanglish voice notes that the engine kept misreading.

---

## About

Built by **Olivier Boukli** ([U-Ack-It](https://github.com/U-Ack-It)): 9 years of construction site coordination in Paris, network administration before that, luxury client service in Miami, and now AI agent systems with the safety written in code. Same pattern as my personal AI system, [IC1](https://github.com/U-Ack-It/chanco-os) (Intelligent Computer One).

## License

**All rights reserved.** You may read this repository and run it to evaluate it. Copying, reuse, resale and AI training need my written permission: contact@u-ack-it.com. See [LICENSE](LICENSE). The version up to commit a68d38c was MIT.
