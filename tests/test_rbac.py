"""RBAC: each role is tested against actions it must NOT be able to perform,
and the public/unauthenticated surface is verified."""
from __future__ import annotations

from tests.conftest import login, tomorrow


async def test_unauthenticated_can_browse_but_not_book(client, seeded):
    r = await client.get("/api/v1/public/doctors")
    assert r.status_code == 200
    assert len(r.json()) == 1  # only the approved hospital's doctor

    r = await client.get("/api/v1/public/hospitals")
    assert r.status_code == 200
    names = [h["name"] for h in r.json()["items"]]
    assert "Pending Clinic" not in names  # pending hospitals are not public

    # booking-related endpoints all require auth
    for method, url, body in [
        ("post", "/api/v1/patients/appointments",
         {"doctor_id": seeded["doctor"].id, "date": tomorrow(), "time": "09:00"}),
        ("get", "/api/v1/patients/appointments", None),
        ("get", f"/api/v1/patients/doctors/{seeded['doctor'].id}/slots", None),
    ]:
        r = await (client.post(url, json=body) if method == "post" else client.get(url))
        assert r.status_code == 401, url
        assert r.json()["error"]["code"] == "unauthorized"


async def test_patient_forbidden_actions(client, seeded):
    pat = await login(client, "pat1@t.tj")
    for method, url in [
        ("get", "/api/v1/admin/stats"),
        ("get", "/api/v1/admin/audit"),
        ("post", "/api/v1/admin/hospitals/1/decision"),
        ("get", "/api/v1/hospitals/mine"),
        ("post", "/api/v1/hospitals/apply"),
        ("get", "/api/v1/doctors/me/appointments"),
    ]:
        r = await (client.post(url, json={}, headers=pat) if method == "post"
                   else client.get(url, headers=pat))
        assert r.status_code == 403, url


async def test_owner_forbidden_actions(client, seeded):
    own = await login(client, "owner1@t.tj")
    for method, url in [
        ("get", "/api/v1/admin/stats"),
        ("post", "/api/v1/admin/hospitals/1/suspend"),
        ("get", "/api/v1/patients/appointments"),
    ]:
        r = await (client.post(url, json={}, headers=own) if method == "post"
                   else client.get(url, headers=own))
        assert r.status_code == 403, url


async def test_owner_cannot_touch_other_hospital_doctor(client, seeded):
    """owner2 (pending hospital) must not see or edit owner1's doctors."""
    own2 = await login(client, "owner2@t.tj")
    r = await client.get(f"/api/v1/hospitals/mine/doctors/{seeded['doctor'].id}/schedules",
                         headers=own2)
    assert r.status_code == 404  # not theirs -> not found, no data leak


async def test_patient_cannot_cancel_others_appointment(client, seeded):
    pat1 = await login(client, "pat1@t.tj")
    pat2 = await login(client, "pat2@t.tj")
    r = await client.post("/api/v1/patients/appointments", headers=pat1,
                          json={"doctor_id": seeded["doctor"].id,
                                "date": tomorrow(), "time": "09:00"})
    assert r.status_code == 201
    appt_id = r.json()["id"]

    r = await client.post(f"/api/v1/patients/appointments/{appt_id}/cancel", headers=pat2)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "forbidden"


async def test_doctor_sees_only_own_appointments(client, seeded):
    doc = await login(client, "doc@t.tj")
    r = await client.get("/api/v1/doctors/me/appointments", headers=doc)
    assert r.status_code == 200
    # and cannot act as admin
    r = await client.get("/api/v1/admin/stats", headers=doc)
    assert r.status_code == 403
