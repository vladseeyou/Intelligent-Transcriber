"""Tests for glossary replacement: boundaries, case, Cyrillic safety."""

from __future__ import annotations

import unittest

from app.glossary import apply_glossary, normalize_whitespace

TERMS = [
    {"term": "Kibana", "variants": ["кабана", "кабану", "кибана"]},
    {"term": "smoke", "variants": ["смоук"]},
    {"term": "Java", "variants": ["джава"]},
]


class GlossaryTest(unittest.TestCase):
    def test_replaces_variant_and_reports_count(self) -> None:
        text, corrections = apply_glossary("Открыла кабану и посмотрела логи", TERMS)
        self.assertEqual(text, "Открыла Kibana и посмотрела логи")
        self.assertEqual(corrections, [{"term": "Kibana", "variant": "кабану", "count": 1}])

    def test_case_insensitive(self) -> None:
        text, _ = apply_glossary("Кабана и КИБАНА", TERMS)
        self.assertEqual(text, "Kibana и Kibana")

    def test_does_not_replace_inside_word(self) -> None:
        text, corrections = apply_glossary("джаваскрипт и смоук-тест", TERMS)
        self.assertEqual(text, "джаваскрипт и smoke-тест")
        self.assertEqual(len(corrections), 1)

    def test_multiple_occurrences(self) -> None:
        text, corrections = apply_glossary("смоук, смоук и смоук", TERMS)
        self.assertEqual(text, "smoke, smoke и smoke")
        self.assertEqual(corrections[0]["count"], 3)

    def test_empty_text(self) -> None:
        text, corrections = apply_glossary("", TERMS)
        self.assertEqual(text, "")
        self.assertEqual(corrections, [])

    def test_normalize_whitespace(self) -> None:
        self.assertEqual(normalize_whitespace("  a\t b\n\n\n\nc  "), "a b\n\nc\n")


if __name__ == "__main__":
    unittest.main()
