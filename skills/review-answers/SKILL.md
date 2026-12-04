---
name: review-answers
description: Extract interview questions from a transcript and rate each answer strong / medium / weak with explicit reasons. Use after transcript correction when you need a candidate scorecard rather than a full transcript.
---

# review-answers

Turn a corrected interview transcript into a question-by-question scorecard.

The shipped implementation is `app/analysis.py` (heuristic, explainable, no
LLM). This skill describes how to use it and how to review its output — and
where to override it.

## When to use

- You have `corrected.md` / `transcript.json` and need the questions, not the log.
- You need a quick map of where the candidate was specific and where they
  hedged, to guide a follow-up interview or a hiring decision.
- You want the same output format every time.

Do **not** use the score as a hiring verdict on its own. It measures answer
*shape* (specifics, numbers, ownership, length, hedging), not correctness.

## Procedure

1. **Run the deterministic pass.**
   ```bash
   python -m app.cli review output/<job>/transcript.json
   ```
   or press «Разобрать вопросы» in the UI. It writes `review.md` and
   `review.json`.
2. **Check the pair boundaries.** The heuristic treats a segment as a question
   if it has `?`, starts with an imperative, or starts with a question word
   plus a second-person marker. False friends (`как будто`, `где-то`,
   `что касается`) are filtered. If a boundary is wrong, fix the pairing
   manually rather than lowering the score.
3. **Read the reasons, not just the verdict.** Each answer carries signals:
   `конкретика: N техтерминов`, `числа/метрики: N`, `действия от первого
   лица: N`, `признание пробела: «не помню»`, `слишком короткий ответ`.
4. **Override with evidence.** A short answer can be strong if it is exact; a
   long answer can be weak if it never names an outcome. Adjust the verdict
   and say why in your summary.
5. **Aggregate by topic** using the generated table, then write the candidate
   summary: strengths, gaps, and what to probe next.

## Scoring model

Start at 55.

| Signal | Effect |
|---|---|
| tech terms | +4 each, cap +20 |
| numbers / metrics | +2 each, cap +10 |
| first-person action verbs | +5 each, cap +15 |
| length 20–400 words | +5 |
| under 8 words | −15 |
| under 20 words | −8 |
| hedge phrases | −8 each, cap −24 |
| bare yes/no opener under 10 words | −10 |

Verdicts: `≥78` **сильный**, `≥52` **средний**, otherwise **слабый**.

## Output format

```markdown
### 7. Как вы тестировали API?

- **Оценка:** средний (61/100)
- **Таймкод:** 00:18:42
- **Почему:** конкретика: 3 техтерминов; числа/метрики: 1
- **Темы:** API, Автоматизация

> Ответ дословно…
```

Plus a topic table and a short summary:

```markdown
## Итог

**Сильные стороны:** …
**Пробелы:** …
**Что уточнить на следующем этапе:** …
```

## Failure modes

| Symptom | Cause | Fix |
|---|---|---|
| 0 questions found | wrong language or music-only audio | check `transcript.md`; review is tuned for Russian |
| One giant question | no question markers in ASR output | split manually at speaker changes |
| Every answer "weak" | crosstalk, very short segments | read the transcript; do not trust the score |
| Answer attributed to interviewer | no diarization | correct the pair boundaries by hand |

## Non-goals

- Judging technical correctness.
- Detecting lies or personality.
- Replacing a human interviewer's notes.
