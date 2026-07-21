"""Export helpers: iCalendar (.ics) and CSV builders (no external deps)."""
from __future__ import annotations

import csv
import datetime as dt
import io
from dataclasses import dataclass


@dataclass
class CalendarEvent:
    uid: str
    start: dt.datetime
    end: dt.datetime
    summary: str
    location: str | None = None
    description: str | None = None


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _fmt(ts: dt.datetime) -> str:
    return ts.strftime("%Y%m%dT%H%M%S")


def build_ics(events: list[CalendarEvent], *, calendar_name: str = "Appointments") -> str:
    """Serialize events into a VCALENDAR string (floating local time)."""
    now = dt.datetime.now()
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AI Medical Assistant//Booking//EN",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{_ics_escape(calendar_name)}",
    ]
    for e in events:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{e.uid}",
            f"DTSTAMP:{_fmt(now)}",
            f"DTSTART:{_fmt(e.start)}",
            f"DTEND:{_fmt(e.end)}",
            f"SUMMARY:{_ics_escape(e.summary)}",
        ]
        if e.location:
            lines.append(f"LOCATION:{_ics_escape(e.location)}")
        if e.description:
            lines.append(f"DESCRIPTION:{_ics_escape(e.description)}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def appointments_to_ics(appointments: list[dict], *, duration_min: int = 30) -> str:
    """Build a calendar from booked-appointment dicts (see booking service)."""
    events: list[CalendarEvent] = []
    for a in appointments:
        start = dt.datetime.combine(a["date"], a["time"])
        location = a["hospital_name"]
        if a.get("hospital_address"):
            location += f", {a['hospital_address']}"
        if a.get("room"):
            location += f" (room {a['room']})"
        events.append(CalendarEvent(
            uid=f"appointment-{a['id']}@medcenter.tj",
            start=start,
            end=start + dt.timedelta(minutes=duration_min),
            summary=f"Appointment with {a['doctor_name']}",
            location=location,
            description=f"Medical appointment with {a['doctor_name']}.",
        ))
    return build_ics(events, calendar_name="Medical appointments")


def build_csv(header: list[str], rows: list[list]) -> str:
    """Serialize rows into a CSV string."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()
