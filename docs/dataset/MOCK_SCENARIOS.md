# DecisionTrail Mock Multi-Meeting Scenarios

Version 1.0, 9 December 2026. 8 software-project scenarios, 30 meetings in total (proposal target: at least
8 scenarios × 3–5 meetings, about 30 meetings).

Version 1.1 (11 December 2026): every meeting is now written out as a full script in `mock/scripts/S<n>.txt`
(521 utterances), and the labelled files are built from the scripts with `scripts/build_mock_dataset.py`
(`mock/<scenario>_utterances.csv`, `_decisions.csv`, `_tasks.csv`, `transcripts/`). The build checks that the 30
meetings produce exactly the coverage matrix below and that every status change is an allowed transition.

The scripts are what the team **records**: participants read their persona's lines in a natural voice and may add
filler words, but keep every line that carries a tag in the script. The labels then remain valid for the
recording. If a recorded meeting deviates (a line is skipped, an extra decision is made), relabel that meeting
following `ANNOTATION_GUIDELINE.md`: the labels always describe what was actually said.

All names, companies and products are fictional. Use the persona names in the meeting, not participants' real names.

## How to run a recording session

1. 3–4 participants; each takes a persona and reads only their persona card and the meeting beats.
2. Before each meeting, the moderator reads the date aloud: "This is the <project> meeting on <date>."
3. 8–15 minutes per meeting. Cover every beat, in any order, in your own words. Add at least two off-topic or
   non-decision exchanges per meeting (status chatter, questions, a rejected idea).
4. Leave the decision in a beat **as planned**; do not resolve beats that are meant to stay open.
5. Record all meetings of a scenario in one sitting, with a short break between meetings.
6. Save as `S<n>-M<k>.wav` (or .m4a). Fill in the session log (`RECORDING_PROTOCOL.md`).

## Coverage matrix (planned)

| Event / status | S1 | S2 | S3 | S4 | S5 | S6 | S7 | S8 | Total |
|---|---|---|---|---|---|---|---|---|---|
| Decisions created (incl. replacements) | 7 | 6 | 6 | 7 | 6 | 6 | 7 | 6 | 51 |
| At Risk (risk) | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 8 |
| Blocked (blocker) | 1 | 1 | 1 | 1 | 1 | – | 1 | 1 | 7 |
| Delayed (postponement) | 1 | 1 | – | 1 | 1 | 1 | 1 | 1 | 7 |
| Completed | 2 | 1 | 1 | 1 | 2 | 1 | 1 | 2 | 11 |
| Cancelled | – | 1 | 1 | – | 1 | 1 | – | 1 | 5 |
| Superseded (replacement) | 1 | – | 1 | 1 | – | 1 | 1 | – | 5 |
| Change (owner/scope/deadline, T13) | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 8 |
| Risk or blocker resolved (back to Active) | – | 1 | – | – | – | 1 | 1 | 1 | 4 |
| Unassigned owner (collective "we") | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 8 |
| Decision-to-decision dependency | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 8 |
| Deadline passes, never discussed (overdue only) | 1 | – | 1 | – | 1 | – | 1 | – | 4 |
| Task completed while its decision stays open | 1 | 1 | – | 1 | – | 1 | – | 1 | 5 |
| Meetings | 4 | 4 | 3 | 4 | 4 | 3 | 4 | 4 | **30** |

Proposed split by scenario (never by meeting): **train** S1, S2, S4, S5, S7 · **validation** S6 · **test** S3, S8.

---

## S1 — Clinic appointment app (4 meetings, 2026-02-02 → 2026-02-23)

Personas: **Sara** (project manager), **Ahmed** (backend), **Hina** (mobile developer), **Bilal** (QA).

| ID | Decision | Owner | Deadline | Depends on |
|---|---|---|---|---|
| S1-D01 | Move the backend from Firebase to PostgreSQL | Ahmed | 2026-02-20 | DBA access |
| S1-D02 | Release SMS reminders after the migration | Hina | 2026-03-06 | S1-D01 |
| S1-D03 | Use Flutter for the mobile app | Hina | – | – |
| S1-D04 | Weekly regression testing on Fridays | Bilal | – | – |
| S1-D05 | Add Urdu language support | Unassigned ("we'll figure it out") | 2026-03-15 | – |
| S1-D06 | Use Twilio for SMS (created M3, replaces nothing yet) | Ahmed | – | – |

Meeting beats:
- **M1 (02-02)** Create D01 (Sara asks Ahmed, he accepts), D02 depending on D01, D03 after rejecting React Native,
  D04 (Bilal volunteers), D05 collectively with no owner. Task: Ahmed to write the migration plan.
- **M2 (02-09)** D01 risk: "The DBA might not be around next week." D03 progress. D04 progress. Migration plan
  task reported **finished** (task done, D01 still open). D05 not discussed (stays Active; overdue later).
- **M3 (02-16)** D01 blocker: "DBA is on leave this month, migration can't start." D06 created: use Twilio.
  D04 completed ("regression setup is done and running"). **Change**: D02 owner moves from Hina to Ahmed
  ("Ahmed, you take the SMS reminders since it's all backend now").
- **M4 (02-23)** D01 postponement to 2026-03-20 (Delayed). D06 **replacement**: "Instead of Twilio, let's use the
  local SMS gateway" → D06 Superseded, new S1-D07 Active. D03 completed ("app shell is shipped to testers").

## S2 — University LMS plugin (4 meetings, 2026-02-03 → 2026-02-24)

Personas: **Ayesha** (PM), **Usman** (backend), **Fatima** (frontend), **Dr. Kamal** (client, faculty).

| ID | Decision | Owner | Deadline | Depends on |
|---|---|---|---|---|
| S2-D01 | Integrate with Moodle via its REST API | Usman | 2026-02-17 | IT approval |
| S2-D02 | Build the quiz analytics dashboard | Fatima | 2026-03-03 | S2-D01 |
| S2-D03 | Single sign-on with university accounts | Unassigned | – | IT department |
| S2-D04 | Export grades as CSV | Usman | 2026-02-24 | – |
| S2-D05 | Dark mode | Fatima | – | – |
| S2-D06 | Pilot with one course before rollout | Dr. Kamal | 2026-03-10 | S2-D02 |

- **M1** Create D01 (needs IT approval), D02, D03 ("someone should look into SSO"), D04, D05, D06.
- **M2** D01 blocker: "IT hasn't approved API access; we can't start." D05 progress. D04 progress.
- **M3** D01 unblocked: "Approval came in yesterday" (Blocked → Active). D05 **cancelled**: "Let's drop dark mode."
  Change: D04 owner from Usman to Fatima.
- **M4** D01 risk: "The API rate limit might be a problem." D02 postponement to 2026-03-17. D04 completed.
  Task completed (API keys generated) while D01 open.

## S3 — Restaurant POS upgrade (3 meetings, 2026-03-02 → 2026-03-16) — test split

Personas: **Omar** (PM), **Zara** (backend), **Ali** (hardware/IT), **Mehwish** (owner/client).

| ID | Decision | Owner | Deadline | Depends on |
|---|---|---|---|---|
| S3-D01 | Replace receipt printers with thermal printers | Ali | 2026-03-12 | Supplier |
| S3-D02 | Offline mode for card payments | Zara | 2026-03-20 | – |
| S3-D03 | Loyalty points programme | Unassigned | – | S3-D02 |
| S3-D04 | Train staff on the new POS | Mehwish | 2026-03-25 | S3-D01 |
| S3-D05 | Use SQLite on each terminal | Zara | – | – |

- **M1** Create all five; D03 collectively ("we'll sort out loyalty later").
- **M2** D01 risk: "Supplier says stock is low." D05 **replacement**: "Instead of SQLite on each terminal, use one local
  server" → D05 Superseded, new S3-D06. Change: D04 deadline moved earlier (not a postponement) to 2026-03-22.
- **M3** D01 blocker: "Supplier cancelled the order, we can't install anything." D02 completed. D03 **cancelled**.
  D04 is not discussed (its deadline passes later; it stays Active — overdue is not a status).

## S4 — Courier tracking web app (4 meetings, 2026-03-03 → 2026-03-24)

Personas: **Hamza** (PM), **Sana** (frontend), **Danish** (backend), **Rabia** (ops/client).

| ID | Decision | Owner | Deadline | Depends on |
|---|---|---|---|---|
| S4-D01 | Use Google Maps API for live tracking | Danish | 2026-03-17 | Billing approval |
| S4-D02 | Driver mobile check-in page | Sana | 2026-03-24 | S4-D01 |
| S4-D03 | SMS delivery notifications | Unassigned | – | – |
| S4-D04 | Daily delivery report for ops | Rabia | – | – |
| S4-D05 | Host on the company's existing VPS | Danish | 2026-03-10 | – |
| S4-D06 | Customer rating after delivery | Sana | – | – |

- **M1** Create D01–D06.
- **M2** D01 risk: "Billing approval might take a while." D05 completed ("VPS is set up").
- **M3** D01 **replacement**: "Instead of Google Maps, let's use OpenStreetMap — no billing" → Superseded, new S4-D07
  (Danish). D02 now depends on S4-D07 (say so). Change: D04 owner from Rabia to Hamza.
- **M4** D02 blocker: "Drivers' phones can't run the page" (leave it Blocked; do not resolve it).
  D06 postponement to after launch (Delayed). Task done (map tiles cached) while S4-D07 still open.

## S5 — Hospital inventory system (4 meetings, 2026-03-04 → 2026-03-25)

Personas: **Nadia** (PM), **Faisal** (backend), **Iqra** (data/reports), **Dr. Saeed** (pharmacy head).

| ID | Decision | Owner | Deadline | Depends on |
|---|---|---|---|---|
| S5-D01 | Barcode scanning for medicine stock | Faisal | 2026-03-18 | Scanner hardware |
| S5-D02 | Low-stock alerts to pharmacy | Iqra | 2026-03-25 | S5-D01 |
| S5-D03 | Monthly expiry report | Iqra | – | – |
| S5-D04 | Migrate old Excel records | Unassigned | 2026-03-20 | – |
| S5-D05 | Role-based access for nurses | Faisal | – | – |
| S5-D06 | Mobile app for ward staff | Nadia | – | – |

- **M1** Create D01–D06; D04 collectively.
- **M2** D01 blocker: "Scanners are stuck in customs." D03 completed. D06 **cancelled** ("out of budget").
- **M3** D01 postponement: "Push barcode scanning to April 10" (Blocked → Delayed). Change: D05 owner to Iqra.
- **M4** D02 risk: "If scanning slips again, alerts slip too." D05 completed. D04 not discussed (overdue).

## S6 — E-commerce checkout redesign (3 meetings, 2026-04-06 → 2026-04-20) — validation split

Personas: **Kashif** (PM), **Maryam** (UX), **Talha** (backend), **Aiman** (marketing).

| ID | Decision | Owner | Deadline | Depends on |
|---|---|---|---|---|
| S6-D01 | One-page checkout | Maryam | 2026-04-24 | – |
| S6-D02 | Add JazzCash/Easypaisa payments | Talha | 2026-04-30 | Payment provider contract |
| S6-D03 | Guest checkout | Unassigned | – | S6-D01 |
| S6-D04 | Discount banner on cart | Aiman | – | – |
| S6-D05 | A/B test old vs new checkout | Aiman | 2026-05-08 | S6-D01 |

- **M1** Create D01–D05.
- **M2** D02 risk: "The provider contract might not be signed this month." Then later in M2: "Legal says it's fine" (risk resolved → Active).
  D04 **replacement**: "Instead of a banner, show a pop-up" → Superseded, new S6-D06. Task done (wireframes) while D01 open.
- **M3** D01 postponement to 2026-05-05. D05 **cancelled** ("not enough traffic for an A/B test"). Change: D03 owner set to Talha.
  D06 completed.

## S7 — School attendance system (4 meetings, 2026-04-07 → 2026-04-28)

Personas: **Rehan** (PM), **Saba** (backend), **Noman** (frontend), **Ms. Farah** (principal/client).

| ID | Decision | Owner | Deadline | Depends on |
|---|---|---|---|---|
| S7-D01 | QR-code attendance for students | Saba | 2026-04-21 | Tablet purchase |
| S7-D02 | Parent SMS on absence | Noman | 2026-05-05 | S7-D01 |
| S7-D03 | Teacher dashboard | Noman | – | – |
| S7-D04 | Import student list from Excel | Unassigned | 2026-04-14 | – |
| S7-D05 | Keep paper registers as backup for one term | Ms. Farah | – | – |
| S7-D06 | Use school Wi-Fi only (no mobile data) | Saba | – | – |

- **M1** Create D01–D06.
- **M2** D01 risk: "Tablets might arrive late." D03 progress.
- **M3** D01 blocker: "Tablets didn't arrive; we can't start." D06 **replacement**: "Instead of Wi-Fi only, allow offline sync" → new S7-D07.
  Change: D03 scope reduced ("dashboard shows only daily view").
- **M4** D01 unblocked ("tablets arrived Monday") then postponement: "new go-live is 2026-05-12" (Active → Delayed). D03 completed.
  D04 not discussed (overdue).

## S8 — Freelancer invoicing tool (4 meetings, 2026-05-04 → 2026-05-25) — test split

Personas: **Zainab** (PM), **Asad** (backend), **Komal** (frontend), **Shahid** (accountant/client).

| ID | Decision | Owner | Deadline | Depends on |
|---|---|---|---|---|
| S8-D01 | Generate PDF invoices | Asad | 2026-05-18 | – |
| S8-D02 | Multi-currency support (PKR, USD) | Komal | 2026-05-25 | Exchange-rate API |
| S8-D03 | Recurring invoices | Unassigned | – | S8-D01 |
| S8-D04 | Tax calculation per FBR rules | Shahid | 2026-05-20 | – |
| S8-D05 | Stripe integration | Asad | – | – |
| S8-D06 | Email invoices automatically | Komal | – | S8-D01 |

- **M1** Create D01–D06.
- **M2** D02 blocker: "The exchange-rate API needs a paid plan; we can't continue." D01 completed. Task done (invoice template) — note D06 still open.
- **M3** D02 unblocked ("free tier is enough after all") → Active. D05 **cancelled** ("Stripe isn't available here"). Change: D04 owner to Zainab.
- **M4** D02 risk: "Rates update only once a day, might be wrong." D04 postponement to 2026-06-05. D06 completed.

---

## Pilot script excerpt (S1-M1, first 2 minutes)

Use this only for the pilot recording, to show participants the level of naturalness expected. Do not read it word for word.

> **Sara:** OK, it's the second of February, clinic app meeting. Um, can everyone hear me? Good.
> **Ahmed:** Yeah.
> **Sara:** So first thing — the database. Firebase is getting expensive. I think we should move to PostgreSQL.
> **Hina:** Would that break the mobile app?
> **Ahmed:** Not if we keep the same API. It's mostly backend work.
> **Sara:** Right, so we'll move to PostgreSQL, target the twentieth. Ahmed, can you lead it?
> **Ahmed:** Sure, I'll handle it. I'll need DBA access though.
> **Bilal:** Is that the same DBA from the hospital project?
> **Sara:** Yeah, I'll ask him. And once that's done we release the SMS reminders — Hina, that's yours, early March.
> **Hina:** Fine, sixth of March works.
> **Sara:** Also we kept saying Urdu support… we'll figure it out at some point.

Planned labels: Ahmed's "Sure, I'll handle it" → S1-D01 owner Ahmed; Sara/Hina exchange → S1-D02, deadline
2026-03-06, dependency S1-D01; "we'll figure it out" → S1-D05, owner Unassigned.
