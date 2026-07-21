"""Ratings: only after a completed appointment, exactly once, aggregates computed."""
from __future__ import annotations

from tests.conftest import login, tomorrow


async def _book(client, pat_headers, seeded, time="09:00"):
    r = await client.post("/api/v1/patients/appointments", headers=pat_headers,
                          json={"doctor_id": seeded["doctor"].id,
                                "date": tomorrow(), "time": time})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_rating_flow_and_constraints(client, seeded):
    pat1 = await login(client, "pat1@t.tj")
    pat2 = await login(client, "pat2@t.tj")
    doc = await login(client, "doc@t.tj")

    appt_id = await _book(client, pat1, seeded)

    # cannot rate a merely-booked appointment
    r = await client.post("/api/v1/patients/ratings", headers=pat1,
                          json={"appointment_id": appt_id, "score": 5})
    assert r.status_code == 400

    # doctor completes it
    r = await client.post(f"/api/v1/doctors/me/appointments/{appt_id}/complete", headers=doc)
    assert r.status_code == 200

    # another patient cannot rate it
    r = await client.post("/api/v1/patients/ratings", headers=pat2,
                          json={"appointment_id": appt_id, "score": 1})
    assert r.status_code == 403

    # the attending patient rates it
    r = await client.post("/api/v1/patients/ratings", headers=pat1,
                          json={"appointment_id": appt_id, "score": 4, "comment": "good"})
    assert r.status_code == 201

    # exactly once
    r = await client.post("/api/v1/patients/ratings", headers=pat1,
                          json={"appointment_id": appt_id, "score": 5})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "already_rated"

    # aggregate is computed and public
    r = await client.get(f"/api/v1/public/hospitals/{seeded['approved'].id}/rating")
    body = r.json()
    assert body["avg_rating"] == 4.0
    assert body["ratings_count"] == 1
    assert body["doctors"][0]["avg_rating"] == 4.0

    # and search reflects it (min_rating filter)
    r = await client.get("/api/v1/public/doctors", params={"min_rating": 4.5})
    assert r.json() == []
    r = await client.get("/api/v1/public/doctors", params={"min_rating": 3.5})
    assert len(r.json()) == 1


async def test_score_bounds_validated(client, seeded):
    pat1 = await login(client, "pat1@t.tj")
    r = await client.post("/api/v1/patients/ratings", headers=pat1,
                          json={"appointment_id": 1, "score": 6})
    assert r.status_code == 422
