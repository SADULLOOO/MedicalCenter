# AI Medical Assistant — Backend (Tajikistan)

An AI-first medical booking platform. Patients write in natural language
(*"найди свободного кардиолога завтра в Душанбе"*) and the AI — through **MCP
tools** — finds doctors at **verified hospitals**, shows free slots, and books
the appointment.

> ⚠️ **Hard rule:** the AI performs **no diagnosis**, gives **no medical advice**,
> never interprets symptoms. Symptom keywords map to a doctor *type* via a lexical
> ru/tj/en lookup — a technical match, not a medical conclusion. On emergency
> keywords the assistant tells the user to **call 103** and stops the booking flow.

## Two core ideas

1. **AI-first booking via MCP** — 8 tools, service-layer only, identity from the
   authenticated session (never from the model), every call audited.
2. **Verified hospital marketplace** — hospital owners apply (INN, license,
   documents); the platform admin approves/rejects with a written reason; only
   approved hospitals are bookable; admin can suspend at any time.

## Architecture

```
        patients / owners / admin              AI assistant (LLM)
                    │                                 │
             REST /api/v1  (JWT + RBAC)        MCP server (stdio)
                    │                                 │
                    └───────────┬─────────────────────┘
                                ▼
                        SERVICE LAYER  ← one source of truth
          search · slots · booking · hospitals · ratings · triage · audit
                                │
                        SQLAlchemy 2.0 (async)
                                │
                           PostgreSQL
```

- **Routes and MCP tools both call the service layer** — never the DB directly.
- Free slots are **computed** (working hours − booked − absences), never stored.
- Hospital ratings are **computed** aggregates of per-appointment ratings.
- Double-booking is impossible: a partial unique index on
  `(doctor_id, date, time) WHERE status='booked'` settles concurrent races at
  the DB level (proven by a parallel test).

## Structure

```
app/
  core/        config, security (JWT access+refresh rotation), deps (require_role),
               errors ({code,message} envelope), geo (TJ bbox + haversine), ratelimit
  db/          async engine/session, declarative base
  models/      users/patients/refresh_tokens, hospitals/documents/departments,
               doctors/schedules/absences, appointments, ratings, audit_log
  schemas/     Pydantic v2 request/response models
  services/    auth, slots, booking, doctors, hospitals, ratings, triage, audit
  api/v1/      auth, public, patients, hospitals (owner), doctors (portal), admin
  mcp_tools/   tools.py (implementations) + server.py (MCP stdio server)
migrations/    Alembic (initial schema)
tests/         26 tests: slots, parallel double-booking, RBAC, approval flow,
               ratings, triage, MCP behaviour
seed.py        demo data
```

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate              # source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
copy .env.example .env              # set your PostgreSQL password
python -m alembic upgrade head      # create schema
python seed.py                      # demo data
uvicorn app.main:app --reload       # API at http://127.0.0.1:8000
```

Interactive docs: **http://127.0.0.1:8000/docs**

### Demo accounts (password `password123`)

| Role | Email |
|---|---|
| admin | admin@medcenter.tj |
| hospital owner | owner.dushanbe@clinic.tj |
| doctor | sharipov@clinic.tj |
| patient | patient1@mail.tj |

Seeded: 3 approved hospitals (Dushanbe, Khujand, Bokhtar — real coordinates),
10 doctors across specializations with Mon–Fri schedules, 2 patients.

## Roles

| Role | Can |
|---|---|
| *(no login)* | browse approved hospitals, doctors, specializations, ratings, geo |
| patient | search, view slots, book/cancel/reschedule own, rate after completed visit |
| hospital_owner | apply; after approval manage own doctors/departments/schedules/absences; see own appointments (patient data minimized); rating breakdown |
| doctor | see own schedule & appointments, mark completed |
| admin | approve/reject applications (reason required), suspend/reinstate, stats, audit log |

Separation of duties: the admin **does not** manage schedules — owners do.

## Reviews, analytics & exports

Public reviews (read before booking), computed analytics for dashboards, and
calendar/report exports:

| Method | Path | Who | What |
|--------|------|-----|------|
| GET | `/public/doctors/{id}/reviews` | anyone | reviews for a doctor — filters `min_score`, `has_comment`, `sort`, paginated; reviewer names masked (`Aziz R.`) |
| GET | `/public/hospitals/{id}/reviews` | anyone | reviews across a hospital's doctors |
| GET | `/hospitals/mine/stats` | owner | dashboard: status funnel, completion rate, per-doctor load, 30-day booking trend |
| GET | `/hospitals/mine/appointments/export.csv` | owner | appointments as CSV (patient data minimized) |
| GET | `/admin/analytics` | admin | platform KPIs: totals, 30-day time series, top hospitals/specializations, rating distribution — feeds the future admin panel |
| GET | `/patients/appointments/export.ics` | patient | own booked appointments as an iCalendar file |
| GET | `/doctors/me/appointments/export.ics` | doctor | own booked appointments as an iCalendar file |

All analytics are computed on the fly — nothing is denormalized, so numbers
always match the operational data.

## AI chat (natural-language booking)

`POST /api/v1/ai/chat` (patient-only) drives the tools with a Groq LLM
(Llama 3.3, OpenAI-compatible function calling). Same tools, same service
layer, same RBAC — the model only *chooses* tools; the backend executes them
with the patient id from the JWT.

```jsonc
// request
{ "message": "найди ближайшего кардиолога в Душанбе и запиши на завтра",
  "history": [] }
// response
{ "reply": "...", "emergency": false,
  "tool_calls": [{ "tool": "find_doctors", "args": { "specialization": "cardiologist" } }] }
```

Safety: the user's message is scanned for emergency keywords **before** any LLM
call — on a hit it returns the *call 103* message and never enters the booking
flow (not dependent on the model behaving). Configure keys in `.env`:

```
GROQ_API_KEYS=key1,key2      # comma-separated; fails over on 429/quota
GROQ_MODEL=llama-3.3-70b-versatile
```

Get a free key at https://console.groq.com. One key handles a demo comfortably.

## MCP server (the AI layer)

```bash
set MCP_PATIENT_ID=1                # the authenticated patient (Windows)
python -m app.mcp_tools.server
```

Tools: `find_doctors`, `get_available_time`, `book_appointment`,
`cancel_appointment`, `reschedule_appointment`, `get_my_appointments`,
`suggest_specialization`, `find_nearest_hospitals`.

Guarantees:
- patient identity comes from the server session — the model cannot act for others;
- tools return structured `{"error": {code, message}}` payloads;
- every call lands in `audit_log`;
- `suggest_specialization` returns `emergency: true` + *call 103* message and
  `stop_booking_flow: true` on emergency keywords.

## Demo scenario

```text
1  POST /api/v1/auth/register/hospital        → owner account
2  POST /api/v1/hospitals/apply               → application (INN, license, TJ coords)
3  POST /api/v1/hospitals/mine/documents      → upload license scan
4  admin: POST /api/v1/admin/hospitals/{id}/decision {approve: true}
5  owner: add departments, doctors, schedules
6  patient (via AI): suggest_specialization("болит сердце") → cardiologist
7  find_doctors(specialization="cardiologist", city="Dushanbe")
8  get_available_time(doctor_id) → nearest 3 days with slots
9  book_appointment(doctor_id, date, time) → confirmed
10 doctor: POST /api/v1/doctors/me/appointments/{id}/complete
11 patient: POST /api/v1/patients/ratings {score: 5} → hospital rating updates
```

## Tests

```bash
pytest
```

26 tests, including: parallel double-booking (two concurrent sessions, exactly
one wins), RBAC per role against forbidden actions, hospital approval flow,
suspension effects, one-rating-per-completed-appointment, TJ coordinate bounds,
triage emergency stop. Tests use a separate `medicalcenter_test` database
(dropped/recreated automatically).

## Out of scope (deliberately)

Diagnoses & medical advice, payments, telemedicine, external MIS/lab
integrations, chat-history analysis.
