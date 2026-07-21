"""Reviews (with filters), analytics (hospital + platform), and exports."""
from __future__ import annotations

from tests.conftest import login, tomorrow


async def _book_complete_rate(client, seeded, time="09:00", score=5, comment="great"):
    pat = await login(client, "pat1@t.tj")
    doc = await login(client, "doc@t.tj")
    r = await client.post("/api/v1/patients/appointments", headers=pat,
                          json={"doctor_id": seeded["doctor"].id, "date": tomorrow(), "time": time})
    assert r.status_code == 201, r.text
    appt_id = r.json()["id"]
    r = await client.post(f"/api/v1/doctors/me/appointments/{appt_id}/complete", headers=doc)
    assert r.status_code == 200
    body = {"appointment_id": appt_id, "score": score}
    if comment is not None:
        body["comment"] = comment
    r = await client.post("/api/v1/patients/ratings", headers=pat, json=body)
    assert r.status_code == 201, r.text
    return appt_id


# --- Reviews -----------------------------------------------------------------
async def test_public_reviews_and_filters(client, seeded):
    await _book_complete_rate(client, seeded, time="09:00", score=5, comment="excellent")
    await _book_complete_rate(client, seeded, time="09:20", score=2, comment=None)

    r = await client.get(f"/api/v1/public/doctors/{seeded['doctor'].id}/reviews")
    body = r.json()
    assert r.status_code == 200
    assert body["total"] == 2
    # reviewer name is masked (first name + last initial)
    assert body["items"][0]["reviewer"] == "Patient O."

    # filter: only high scores
    r = await client.get(f"/api/v1/public/doctors/{seeded['doctor'].id}/reviews",
                         params={"min_score": 4})
    assert r.json()["total"] == 1

    # filter: only with a comment
    r = await client.get(f"/api/v1/public/doctors/{seeded['doctor'].id}/reviews",
                         params={"has_comment": "true"})
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["comment"] == "excellent"

    # sort by score ascending
    r = await client.get(f"/api/v1/public/doctors/{seeded['doctor'].id}/reviews",
                         params={"sort": "score_asc"})
    scores = [x["score"] for x in r.json()["items"]]
    assert scores == sorted(scores)

    # hospital-level reviews aggregate the same ratings
    r = await client.get(f"/api/v1/public/hospitals/{seeded['approved'].id}/reviews")
    assert r.json()["total"] == 2


# --- Analytics ---------------------------------------------------------------
async def test_hospital_owner_stats(client, seeded):
    await _book_complete_rate(client, seeded)
    own = await login(client, "owner1@t.tj")
    r = await client.get("/api/v1/hospitals/mine/stats", headers=own)
    assert r.status_code == 200
    body = r.json()
    assert body["appointments"]["completed"] == 1
    assert body["completion_rate"] == 1.0
    assert len(body["bookings_per_day"]) == 30
    assert any(d["appointments"] >= 1 for d in body["doctors"])


async def test_platform_analytics(client, seeded):
    await _book_complete_rate(client, seeded)
    adm = await login(client, "admin@t.tj")
    r = await client.get("/api/v1/admin/analytics", headers=adm)
    assert r.status_code == 200
    body = r.json()
    assert body["totals"]["appointments"]["completed"] == 1
    assert body["totals"]["users_by_role"]["patient"] == 2
    assert body["rating_distribution"]["5"] == 1
    assert body["top_specializations"][0]["specialization"] == "cardiologist"
    assert len(body["new_patients_per_day"]) == 30


async def test_analytics_requires_admin(client, seeded):
    own = await login(client, "owner1@t.tj")
    r = await client.get("/api/v1/admin/analytics", headers=own)
    assert r.status_code == 403


# --- Exports -----------------------------------------------------------------
async def test_patient_ics_export(client, seeded):
    pat = await login(client, "pat1@t.tj")
    r = await client.post("/api/v1/patients/appointments", headers=pat,
                          json={"doctor_id": seeded["doctor"].id, "date": tomorrow(), "time": "10:00"})
    assert r.status_code == 201
    r = await client.get("/api/v1/patients/appointments/export.ics", headers=pat)
    assert r.status_code == 200
    assert "text/calendar" in r.headers["content-type"]
    assert "BEGIN:VCALENDAR" in r.text
    assert "BEGIN:VEVENT" in r.text
    assert "attachment" in r.headers["content-disposition"]


async def test_owner_csv_export(client, seeded):
    await _book_complete_rate(client, seeded)
    own = await login(client, "owner1@t.tj")
    r = await client.get("/api/v1/hospitals/mine/appointments/export.csv", headers=own)
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    lines = r.text.strip().splitlines()
    assert lines[0] == "date,time,doctor,patient,status"
    assert len(lines) >= 2
