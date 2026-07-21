"""Hospital marketplace: application -> approve/reject -> manage -> suspend."""
from __future__ import annotations

from tests.conftest import login, tomorrow

APPLY = {
    "name": "New Clinic", "inn": "3333", "license_number": "L3",
    "address": "Somoni 3, Dushanbe", "city": "Dushanbe",
    "latitude": 38.57, "longitude": 68.78, "year_founded": 2015,
}


async def test_full_application_flow(client, seeded, db):
    # new owner registers
    r = await client.post("/api/v1/auth/register/hospital", json={
        "email": "newowner@t.tj", "password": "pw123456", "full_name": "New Owner"})
    assert r.status_code == 201
    own = {"Authorization": "Bearer " + r.json()["access_token"]}

    # cannot add doctors before applying / approval
    r = await client.post("/api/v1/hospitals/mine/doctors", headers=own,
                          json={"full_name": "Dr. X", "specialization": "dentist"})
    assert r.status_code == 404  # no hospital yet

    # apply
    r = await client.post("/api/v1/hospitals/apply", json=APPLY, headers=own)
    assert r.status_code == 201
    hospital_id = r.json()["id"]
    assert r.json()["status"] == "pending"

    # duplicate application blocked
    r = await client.post("/api/v1/hospitals/apply", json=APPLY, headers=own)
    assert r.status_code == 409

    # still not manageable while pending
    r = await client.post("/api/v1/hospitals/mine/doctors", headers=own,
                          json={"full_name": "Dr. X", "specialization": "dentist"})
    assert r.status_code == 403

    # admin rejects with reason
    adm = await login(client, "admin@t.tj")
    r = await client.post(f"/api/v1/admin/hospitals/{hospital_id}/decision", headers=adm,
                          json={"approve": False, "reason": "License number invalid"})
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"
    assert r.json()["rejection_reason"] == "License number invalid"

    # rejection without reason is refused
    r = await client.post("/api/v1/hospitals/apply", json=APPLY, headers=own)  # re-apply
    assert r.status_code == 201
    r = await client.post(f"/api/v1/admin/hospitals/{hospital_id}/decision", headers=adm,
                          json={"approve": False})
    assert r.status_code == 400

    # approve
    r = await client.post(f"/api/v1/admin/hospitals/{hospital_id}/decision", headers=adm,
                          json={"approve": True})
    assert r.status_code == 200
    assert r.json()["status"] == "approved"

    # now the owner can build out the hospital
    r = await client.post("/api/v1/hospitals/mine/departments", headers=own,
                          json={"name": "Dentistry"})
    assert r.status_code == 201
    r = await client.post("/api/v1/hospitals/mine/doctors", headers=own,
                          json={"full_name": "Dr. X", "specialization": "dentist",
                                "department_id": r.json()["id"]})
    assert r.status_code == 201
    doctor_id = r.json()["id"]
    r = await client.post(f"/api/v1/hospitals/mine/doctors/{doctor_id}/schedules", headers=own,
                          json={"weekday": 0, "start_time": "09:00", "end_time": "12:00"})
    assert r.status_code == 201

    # hospital is now publicly visible
    r = await client.get("/api/v1/public/hospitals")
    assert "New Clinic" in [h["name"] for h in r.json()["items"]]


async def test_suspend_blocks_booking_keeps_appointments_visible(client, seeded):
    pat = await login(client, "pat1@t.tj")
    r = await client.post("/api/v1/patients/appointments", headers=pat,
                          json={"doctor_id": seeded["doctor"].id,
                                "date": tomorrow(), "time": "09:00"})
    assert r.status_code == 201

    adm = await login(client, "admin@t.tj")
    r = await client.post(f"/api/v1/admin/hospitals/{seeded['approved'].id}/suspend",
                          headers=adm, json={"reason": "Documents under review"})
    assert r.status_code == 200
    assert r.json()["status"] == "suspended"

    # doctors of the suspended hospital are unbookable...
    r = await client.post("/api/v1/patients/appointments", headers=pat,
                          json={"doctor_id": seeded["doctor"].id,
                                "date": tomorrow(), "time": "09:20"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "hospital_unavailable"

    # ...and invisible in public search
    r = await client.get("/api/v1/public/doctors")
    assert r.json() == []

    # existing appointments stay visible to the patient
    r = await client.get("/api/v1/patients/appointments", headers=pat)
    assert len(r.json()) == 1

    # reinstate -> bookable again
    r = await client.post(f"/api/v1/admin/hospitals/{seeded['approved'].id}/reinstate",
                          headers=adm)
    assert r.json()["status"] == "approved"
    r = await client.post("/api/v1/patients/appointments", headers=pat,
                          json={"doctor_id": seeded["doctor"].id,
                                "date": tomorrow(), "time": "09:20"})
    assert r.status_code == 201


async def test_coordinates_outside_tajikistan_rejected(client, seeded):
    r = await client.post("/api/v1/auth/register/hospital", json={
        "email": "geo@t.tj", "password": "pw123456", "full_name": "Geo Owner"})
    own = {"Authorization": "Bearer " + r.json()["access_token"]}
    bad = {**APPLY, "inn": "9999", "latitude": 55.75, "longitude": 37.61}  # Moscow
    r = await client.post("/api/v1/hospitals/apply", json=bad, headers=own)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "coordinates_out_of_bounds"
