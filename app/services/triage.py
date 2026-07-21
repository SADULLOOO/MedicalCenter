"""Keyword → specialization mapping and emergency detection (ru / tj / en).

NOT medical logic (TZ §1.1): a purely lexical lookup that suggests which kind
of doctor to search for. It never assesses severity or interprets symptoms.
Emergency keywords short-circuit the booking flow with a fixed message telling
the user to call the ambulance (103 in Tajikistan).
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config import settings

# keyword (lowercase substring) -> specialization
KEYWORD_TO_SPECIALIZATION: dict[str, str] = {
    # cardiology — en / ru / tj
    "heart": "cardiologist", "сердце": "cardiologist", "сердц": "cardiologist",
    "давление": "cardiologist", "дил ": "cardiologist", "фишор": "cardiologist",
    # neurology
    "headache": "neurologist", "migraine": "neurologist", "голов": "neurologist",
    "дарди сар": "neurologist", "невролог": "neurologist",
    # dermatology
    "skin": "dermatologist", "rash": "dermatologist", "кожа": "dermatologist",
    "сыпь": "dermatologist", "пӯст": "dermatologist",
    # ENT
    "throat": "otolaryngologist", "ear": "otolaryngologist", "nose": "otolaryngologist",
    "горло": "otolaryngologist", "ухо": "otolaryngologist", "нос ": "otolaryngologist",
    "гулӯ": "otolaryngologist",
    # ophthalmology
    "eye": "ophthalmologist", "vision": "ophthalmologist", "глаз": "ophthalmologist",
    "зрение": "ophthalmologist", "чашм": "ophthalmologist",
    # orthopedics
    "bone": "orthopedist", "joint": "orthopedist", "knee": "orthopedist",
    "spine": "orthopedist", "спина": "orthopedist", "сустав": "orthopedist",
    "кость": "orthopedist", "устухон": "orthopedist",
    # gastroenterology
    "stomach": "gastroenterologist", "живот": "gastroenterologist",
    "желудок": "gastroenterologist", "меъда": "gastroenterologist",
    # dentistry
    "tooth": "dentist", "teeth": "dentist", "зуб": "dentist", "дандон": "dentist",
    # pediatrics
    "child": "pediatrician", "baby": "pediatrician",
    "ребенок": "pediatrician", "ребёнок": "pediatrician", "кӯдак": "pediatrician",
}

# Specialization name synonyms (ru / tj -> canonical English stored in DB).
# Matched as substrings so Russian declensions ("кардиолога") also resolve.
SPECIALIZATION_SYNONYMS: dict[str, str] = {
    "кардиолог": "cardiologist", "дилшинос": "cardiologist",
    "невролог": "neurologist", "невропатолог": "neurologist", "асабшинос": "neurologist",
    "дерматолог": "dermatologist", "пӯстшинос": "dermatologist",
    "отоларинголог": "otolaryngologist", "лор": "otolaryngologist",
    "ухо-горло-нос": "otolaryngologist",
    "офтальмолог": "ophthalmologist", "окулист": "ophthalmologist", "чашмшинос": "ophthalmologist",
    "ортопед": "orthopedist", "травматолог": "orthopedist",
    "гастроэнтеролог": "gastroenterologist",
    "стоматолог": "dentist", "дантист": "dentist", "дандонпизишк": "dentist",
    "педиатр": "pediatrician", "кӯдакон": "pediatrician",
    "терапевт": "general practitioner", "врач общей практики": "general practitioner",
    "оила": "general practitioner",
}


# City name synonyms (ru / tj / alt -> canonical English stored in DB).
CITY_SYNONYMS: dict[str, str] = {
    "душанбе": "Dushanbe", "душанбед": "Dushanbe",
    "худжанд": "Khujand", "хуҷанд": "Khujand", "ходжент": "Khujand", "khujand": "Khujand",
    "бохтар": "Bokhtar", "бӯхтар": "Bokhtar", "курган-тюбе": "Bokhtar",
    "курғонтеппа": "Bokhtar", "qurghonteppa": "Bokhtar",
    "куляб": "Kulob", "кулоб": "Kulob",
    "истаравшан": "Istaravshan",
    "турсунзаде": "Tursunzoda", "турсунзода": "Tursunzoda",
}


def normalize_city(text: str | None) -> str | None:
    """Map a ru/tj/alt city name to the canonical English one (exact, case-insensitive)."""
    if not text:
        return text
    return CITY_SYNONYMS.get(text.strip().lower(), text)


def normalize_specialization(text: str | None) -> str | None:
    """Map a ru/tj specialization name to the canonical English one.

    Returns the input unchanged if no synonym matches (English input still works).
    """
    if not text:
        return text
    lowered = text.strip().lower()
    for synonym, canonical in SPECIALIZATION_SYNONYMS.items():
        if synonym in lowered:
            return canonical
    return text


EMERGENCY_KEYWORDS: tuple[str, ...] = (
    # en
    "can't breathe", "cant breathe", "not breathing", "unconscious", "fainted",
    "chest pain", "severe bleeding", "bleeding heavily", "stroke", "seizure",
    "overdose", "suicide",
    # ru
    "не могу дышать", "без сознания", "потерял сознание", "сильное кровотечение",
    "боль в груди", "инсульт", "судороги", "передозировка",
    # tj
    "нафас гирифта наметавонам", "беҳуш", "хунравии шадид",
)

DISCLAIMER = (
    "This is an automated keyword match to help choose a doctor type — "
    "it is not a diagnosis or medical advice."
)


@dataclass
class TriageResult:
    is_emergency: bool
    emergency_message: str | None
    suggested_specialization: str | None
    matched_keywords: list[str]


def emergency_message() -> str:
    return (
        f"⚠️ This may be a medical emergency. Call an ambulance now: "
        f"{settings.emergency_number}. Do not wait for an online appointment. "
        "This assistant only schedules routine visits and cannot help in emergencies."
    )


def analyze(text: str) -> TriageResult:
    """Purely lexical analysis of a free-text message. Never diagnoses."""
    lowered = f" {text.lower()} "

    hits = [kw for kw in EMERGENCY_KEYWORDS if kw in lowered]
    if hits:
        return TriageResult(True, emergency_message(), None, hits)

    matched: list[str] = []
    suggestion: str | None = None
    for keyword, specialization in KEYWORD_TO_SPECIALIZATION.items():
        if keyword in lowered:
            matched.append(keyword.strip())
            if suggestion is None:
                suggestion = specialization

    return TriageResult(False, None, suggestion, matched)
