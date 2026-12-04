"""Tests for question extraction and answer scoring."""

from __future__ import annotations

import unittest

from app.analysis import analyse, build_pairs, score_answer


def seg(start: float, end: float, text: str) -> dict:
    return {"start": start, "end": end, "text": text}


class QuestionDetectionTest(unittest.TestCase):
    def test_question_mark(self) -> None:
        pairs = build_pairs([
            seg(0, 3, "Как вы тестировали API?"),
            seg(3, 9, "Я писал автотесты на RestAssured, 40 сценариев."),
        ])
        self.assertEqual(len(pairs), 1)
        self.assertIn("API", pairs[0].question)

    def test_imperative(self) -> None:
        pairs = build_pairs([
            seg(0, 3, "Расскажи про свой последний проект."),
            seg(3, 9, "Последний проект был про микросервисы на Java."),
        ])
        self.assertEqual(len(pairs), 1)

    def test_false_friend_not_a_question(self) -> None:
        pairs = build_pairs([
            seg(0, 3, "Как будто всё работало."),
            seg(3, 6, "Где-то месяц ушёл на настройку."),
            seg(6, 9, "Потом мы запустили регресс."),
        ])
        self.assertEqual(pairs, [])

    def test_question_word_without_second_person_is_skipped(self) -> None:
        pairs = build_pairs([
            seg(0, 3, "Как это он видит."),
            seg(3, 8, "Он объяснил, как должно работать."),
        ])
        self.assertEqual(pairs, [])

    def test_short_answer_is_dropped(self) -> None:
        pairs = build_pairs([
            seg(0, 3, "Какой у вас опыт?"),
            seg(3, 4, "Да."),
        ])
        self.assertEqual(pairs, [])


class ScoringTest(unittest.TestCase):
    def test_specific_answer_scores_higher_than_hedge(self) -> None:
        specific = ("Я собрала 40 регрессионных сценариев на Selenium, "
                    "сократила прогон с 6 часов до 40 минут и внедрила smoke-набор в CI.")
        hedge = "Не помню, я не сталкивалась с этим, честно говоря."
        strong_score, strong_verdict, strong_reasons = score_answer(specific)
        weak_score, weak_verdict, weak_reasons = score_answer(hedge)
        self.assertGreater(strong_score, weak_score)
        self.assertIn(strong_verdict, {"сильный", "средний"})
        self.assertEqual(weak_verdict, "слабый")
        self.assertTrue(any("признание пробела" in r for r in weak_reasons))
        self.assertTrue(any("числа/метрики" in r for r in strong_reasons))

    def test_bare_confirmation_is_penalised(self) -> None:
        score, verdict, reasons = score_answer("Да, конечно.")
        self.assertLess(score, 52)
        self.assertEqual(verdict, "слабый")
        self.assertTrue(any("подтверждение" in r for r in reasons))

    def test_analyse_builds_counts(self) -> None:
        segments = [
            seg(0, 3, "Что такое smoke-тестирование?"),
            seg(3, 9, "Это короткий набор проверок на Selenium после деплоя, 15 минут."),
            seg(9, 12, "А как вы оцениваете сроки?"),
            seg(12, 15, "Не помню."),
        ]
        result = analyse(segments, source="test.mp3")
        self.assertEqual(len(result["questions"]), 2)
        self.assertEqual(sum(result["counts"].values()), 2)
        self.assertEqual(result["source"], "test.mp3")


if __name__ == "__main__":
    unittest.main()
