"""Glossary-based transcript correction.

The idea: Whisper reliably mangles product names and tech terms
("кабана" -> Kibana, "долит" -> DELETE). We keep a glossary of canonical
terms with known ASR variants and rewrite them with word boundaries,
case-insensitively.

This is the deterministic part of the `fix-transcript` skill.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

DEFAULT_TERMS: list[dict] = [
    {"term": "Kibana", "variants": ["кабана", "кабану", "кабане", "кабаны", "кибана", "кибаной", "кабаной"]},
    {"term": "Kafka", "variants": ["кабка", "кафка", "кафкой"]},
    {"term": "RabbitMQ", "variants": ["раббит", "ребит", "раббит mq", "rabbit mq"]},
    {"term": "Postman", "variants": ["посман", "постман", "постмен", "посманом"]},
    {"term": "Selenium", "variants": ["селениум", "силениум", "селе́ниум"]},
    {"term": "RestAssured", "variants": ["ресташурд", "ресташурц", "рест ашурд", "ростапе", "рестапе", "rest assured"]},
    {"term": "Java", "variants": ["джава", "жава"]},
    {"term": "SQL", "variants": ["эс кю эль", "скуэль", "сиквел"]},
    {"term": "DELETE", "variants": ["долит", "делит"]},
    {"term": "ORDER BY", "variants": ["ордер бай", "ордербай"]},
    {"term": "JOIN", "variants": ["джойн", "джоин"]},
    {"term": "smoke", "variants": ["смоук", "смук"]},
    {"term": "hotfix", "variants": ["хотфикс", "хот фикс"]},
    {"term": "DevTools", "variants": ["девтулз", "дев тулс", "девтулс"]},
    {"term": "Charles", "variants": ["чарлис", "чарльз"]},
    {"term": "SOAP", "variants": ["соуп"]},
    {"term": "JSON", "variants": ["джейсон", "джсон"]},
    {"term": "Confluence", "variants": ["конфлюенс", "конфлуенс"]},
    {"term": "Jira", "variants": ["жира", "джира"]},
    {"term": "API", "variants": ["апи"]},
    {"term": "DB2", "variants": ["дб2", "ди би ту"]},
    {"term": "микросервис", "variants": ["микроселлес", "микро сервис"]},
    {"term": "харнесс", "variants": ["харнес"]},
    {"term": "Cucumber", "variants": ["какумбер", "кукумбер"]},
    {"term": "Jenkins", "variants": ["дженкинс"]},
    {"term": "Docker", "variants": ["докер"]},
    {"term": "Kubernetes", "variants": ["кубернетес", "кубер"]},
    {"term": "Playwright", "variants": ["плейрайт", "плейврайт"]},
    {"term": "TypeScript", "variants": ["тайпскрипт"]},
    {"term": "PostgreSQL", "variants": ["постгрес"]},
    {"term": "MongoDB", "variants": ["монго"]},
    {"term": "Иннотех", "variants": ["инотех", "инно тек", "ино тек"]},
    {"term": "ТК РФ", "variants": ["тк рф", "тэ ка рф"]},
]

_GLOSSARY_PATH = Path(__file__).resolve().parent.parent / "data" / "glossary.json"


def load_glossary(path: Path | None = None) -> list[dict]:
    path = path or _GLOSSARY_PATH
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
        except json.JSONDecodeError:
            pass
    return [dict(t) for t in DEFAULT_TERMS]


def save_glossary(terms: Iterable[dict], path: Path | None = None) -> None:
    path = path or _GLOSSARY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(list(terms), ensure_ascii=False, indent=2), encoding="utf-8")


def _variant_pattern(variant: str) -> re.Pattern[str]:
    # \b does not work well with Cyrillic in older engines; use explicit guards.
    escaped = re.escape(variant)
    return re.compile(rf"(?<![0-9A-Za-zА-Яа-яЁё]){escaped}(?![0-9A-Za-zА-Яа-яЁё])", re.IGNORECASE)


def apply_glossary(text: str, terms: list[dict] | None = None) -> tuple[str, list[dict]]:
    """Replace known ASR variants with canonical terms.

    Returns (corrected_text, corrections) where corrections is a list of
    {"term", "variant", "count"}.
    """
    terms = terms if terms is not None else load_glossary()
    corrections: list[dict] = []
    for entry in terms:
        term = (entry.get("term") or "").strip()
        if not term:
            continue
        for variant in entry.get("variants", []):
            variant = (variant or "").strip()
            if not variant or variant.lower() == term.lower():
                continue
            pattern = _variant_pattern(variant)
            text, count = pattern.subn(term, text)
            if count:
                corrections.append({"term": term, "variant": variant, "count": count})
    return text, corrections


def normalize_whitespace(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"
