"""Heuristic QA-interview analysis.

No LLM required: we split the transcript into question/answer pairs using
linguistic markers, then score each answer by observable signals
(specifics, numbers, action verbs, hedges, length).

The output is deliberately explainable: every verdict comes with a reason
list, so the reviewer can disagree with the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

QUESTION_START = re.compile(
    r"^(?:так|ну|хорошо|окей|ок|ага|а|и|но|смотри|давай|итак|значит)?[,\s]*"
    r"(?:что|кто|как|какой|какая|какие|каких|каком|где|когда|почему|зачем|"
    r"сколько|чем|в\s+ч[её]м|можно\s+ли|были\s+ли|бывает\s+ли|есть\s+ли|"
    r"можешь|можете|расскажи|расскажите|скажи|скажите|подскажи|помнишь|"
    r"слышал|сталкивалась|сталкивался|приходилось|оцени|назови|приведи|"
    r"допустим|представим|умеешь|знаешь)\b",
    re.IGNORECASE,
)

# Segments that merely start with a question word but are not questions
# ("как будто", "где-то", "что касается"...). Whisper cuts mid-sentence,
# so this filter matters more than it looks.
NOT_QUESTION = re.compile(
    r"^(?:как\s+будто|как\s+бы|как-то|как\s+минимум|как\s+правило|как\s+раз|"
    r"как\s+сейчас|как\s+я\b|как\s+он\b|как\s+она\b|как\s+они\b|как\s+это\b|"
    r"как\s+там\b|как\s+говорится|как\s+всегда|как\s+например|как\s+в\b|"
    r"как\s+на\b|как\s+по\b|что\s+касается|что-то|чтобы|"
    r"когда\s+я\b|когда\s+мы\b|когда\s+он\b|почему-то|почему\s+бы|"
    r"зачем-то|сколько-то|где-то|кто-то|чем-то|что\s+ещё\s+может)\b",
    re.IGNORECASE,
)

SECOND_PERSON = re.compile(
    r"\b(?:ты|тебе|тебя|твой|твоя|твои|твоего|вы|вам|вас|ваш|ваша|ваши|"
    r"вашего|расскажи|расскажите|скажи|скажите|подскажи|можешь|можете|"
    r"помнишь|знаешь|умеешь|приходилось|сталкивалась|сталкивался|слышал|"
    r"слышала|бывает\s+ли|были\s+ли|есть\s+ли)\b",
    re.IGNORECASE,
)

IMPERATIVE = re.compile(
    r"^(?:так|ну|хорошо|окей|ок|ага|а|и|но|смотри|давай|итак|значит)?[,\s]*"
    r"(?:расскажи|расскажите|скажи|скажите|подскажи|назови|приведи|оцени|"
    r"опиши|объясни|перечисли|допустим|представим)\b",
    re.IGNORECASE,
)


HEDGES = [
    "не помню", "не знаю", "не сталкивалась", "не сталкивался", "не уверена",
    "не уверен", "честно говоря", "не вспомню", "подзабыла", "не использовала",
    "не приходилось", "не секу", "почти не помню", "не скажу",
]

ACTION_WORDS = [
    "предложила", "предложил", "договорилась", "договорился", "внедрила",
    "внедрил", "согласовала", "согласовал", "собрала", "собрал", "подняла",
    "поднял", "исправила", "исправил", "запустила", "запустил", "написала",
    "написал", "проверила", "проверил", "нашла", "нашел", "убедила",
    "переписала", "переписал", "разбила", "разбил",
]

TOPICS = {
    "SQL / БД": ["sql", "join", "select", "delete", "drop", "update", "insert",
                 "order by", "distinct", "like", "таблиц", "баз", "db2", "индекс",
                 "триггер", "запрос"],
    "API": ["api", "postman", "rest", "soap", "json", "get", "post", "put",
            "patch", "идемпотент", "токен", "http", "код"],
    "Автоматизация": ["автотест", "автоматизац", "selenium", "restassured",
                      "фреймворк", "юнит", "playwright"],
    "Мобильные": ["мобил", "android", "ios", "эмулятор", "симулятор",
                  "прерыван", "устройств"],
    "Процессы": ["скрам", "канбан", "спринт", "дейлик", "требован", "груминг",
                 "документац", "confluence", "jira", "релиз"],
    "Инструменты": ["kibana", "kafka", "rabbitmq", "charles", "сниффер",
                    "devtools", "лог", "брокер"],
    "Отчётность": ["отчёт", "отчет", "дефект", "приорит", "готовност",
                   "метрик", "релиз"],
    "Оценка": ["оценк", "срок", "эстимац", "дедлайн", "покер", "story"],
    "Тест-дизайн": ["тест-кейс", "чек-лист", "эквивалент", "граничн", "попарн",
                    "таблиц решений", "сценари", "класс"],
    "Софт-скиллы": ["команд", "конфликт", "токсичн", "ментор", "рутин",
                    "мотивац", "овертайм", "рост"],
}


@dataclass
class QA:
    question: str
    answer: str
    start: float
    end: float
    score: int = 0
    verdict: str = "средний"
    reasons: list[str] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _is_question(text: str) -> bool:
    text = _clean(text)
    if not text:
        return False
    if NOT_QUESTION.match(text):
        return False
    if "?" in text:
        return True
    if IMPERATIVE.match(text):
        return True
    if QUESTION_START.match(text):
        # A bare "как ..." fragment without a second-person marker is usually
        # the middle of a sentence, not an interviewer's question.
        return bool(SECOND_PERSON.search(text))
    return False


def _topics(text: str) -> list[str]:
    low = text.lower()
    found = []
    for topic, keys in TOPICS.items():
        if any(k in low for k in keys):
            found.append(topic)
    return found


def build_pairs(segments: list[dict]) -> list[QA]:
    """Group whisper segments into question/answer pairs.

    Heuristic: consecutive question-like segments form one question; the
    following non-question segments form the answer until the next question.
    """
    pairs: list[QA] = []
    current_q: list[str] = []
    current_a: list[str] = []
    q_start = q_end = 0.0

    def flush() -> None:
        nonlocal current_q, current_a
        if current_q and current_a:
            question = _clean(" ".join(current_q))
            answer = _clean(" ".join(current_a))
            if len(question) >= 12 and len(answer.split()) >= 2:
                pairs.append(QA(question=question, answer=answer,
                                start=q_start, end=q_end))
        current_q, current_a = [], []

    for seg in segments:
        text = _clean(seg.get("text", ""))
        if not text:
            continue
        if _is_question(text):
            if current_q and current_a:
                flush()
            if not current_q:
                q_start = float(seg.get("start", 0.0))
            current_q.append(text)
            q_end = float(seg.get("end", 0.0))
        else:
            if current_q:
                current_a.append(text)
            # ignore preamble before the first question
    flush()
    return pairs


def score_answer(answer: str) -> tuple[int, str, list[str]]:
    low = answer.lower()
    words = answer.split()
    n_words = len(words)
    score = 55
    reasons: list[str] = []

    tech_hits = sum(1 for t in (
        "sql", "api", "postman", "selenium", "java", "kibana", "kafka",
        "json", "rest", "join", "select", "регресс", "автотест", "тест-кейс",
        "чек-лист", "баг", "дефект", "логи", "мобил", "android", "ios",
    ) if t in low)
    if tech_hits:
        score += min(20, tech_hits * 4)
        reasons.append(f"конкретика: {tech_hits} техтерминов")

    digits = len(re.findall(r"\d+", answer))
    if digits:
        score += min(10, digits * 2)
        reasons.append(f"числа/метрики: {digits}")

    actions = sum(1 for w in ACTION_WORDS if w in low)
    if actions:
        score += min(15, actions * 5)
        reasons.append(f"действия от первого лица: {actions}")

    if 20 <= n_words <= 400:
        score += 5
    elif n_words > 400:
        score += 2
    elif n_words < 8:
        score -= 15
        reasons.append("слишком короткий ответ")
    elif n_words < 20:
        score -= 8
        reasons.append("ответ из одной фразы")

    hedges = [h for h in HEDGES if h in low]
    if hedges:
        penalty = min(24, len(hedges) * 8)
        score -= penalty
        reasons.append("признание пробела: " + ", ".join(f"«{h}»" for h in hedges[:3]))

    if n_words < 10 and re.match(r"^(да|нет|поняла|понял|хорошо|окей|ок)\b", low):
        score -= 10
        reasons.append("ответ-подтверждение вместо содержания")

    score = max(0, min(100, score))
    if score >= 78:
        verdict = "сильный"
    elif score >= 52:
        verdict = "средний"
    else:
        verdict = "слабый"
    return score, verdict, reasons


def analyse(segments: list[dict], source: str = "") -> dict:
    pairs = build_pairs(segments)
    for qa in pairs:
        qa.score, qa.verdict, qa.reasons = score_answer(qa.answer)
        qa.topics = _topics(qa.question + " " + qa.answer)

    by_topic: dict[str, dict[str, int]] = {}
    for qa in pairs:
        for topic in qa.topics or ["Прочее"]:
            bucket = by_topic.setdefault(topic, {"сильный": 0, "средний": 0, "слабый": 0})
            bucket[qa.verdict] += 1

    counts = {"сильный": 0, "средний": 0, "слабый": 0}
    for qa in pairs:
        counts[qa.verdict] += 1

    return {
        "source": source,
        "questions": [
            {
                "question": qa.question,
                "answer": qa.answer,
                "start": round(qa.start, 1),
                "score": qa.score,
                "verdict": qa.verdict,
                "reasons": qa.reasons,
                "topics": qa.topics,
            }
            for qa in pairs
        ],
        "counts": counts,
        "by_topic": by_topic,
    }


def _ts(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def render_report(result: dict, title: str = "Разбор ответов") -> str:
    counts = result["counts"]
    total = sum(counts.values())
    lines = [
        f"# {title}",
        "",
        f"**Источник:** `{result.get('source', '')}`  ",
        f"**Вопросов найдено:** {total} — сильных {counts['сильный']}, "
        f"средних {counts['средний']}, слабых {counts['слабый']}",
        "",
        "> Оценка эвристическая: модель смотрит на конкретику, числа, действия "
        "от первого лица, длину ответа и признаки «не помню / не сталкивалась». "
        "Это не приговор, а карта для вычитки.",
        "",
        "## Сводка по темам",
        "",
        "| Тема | Сильных | Средних | Слабых |",
        "|---|---|---|---|",
    ]
    for topic, bucket in sorted(result["by_topic"].items(), key=lambda kv: -sum(kv[1].values())):
        lines.append(f"| {topic} | {bucket['сильный']} | {bucket['средний']} | {bucket['слабый']} |")

    lines += ["", "## Вопросы и ответы", ""]
    for i, item in enumerate(result["questions"], 1):
        reasons = "; ".join(item["reasons"]) or "нейтральный ответ"
        answer = item["answer"]
        if len(answer) > 700:
            answer = answer[:700].rstrip() + "…"
        lines += [
            f"### {i}. {item['question']}",
            "",
            f"- **Оценка:** {item['verdict']} ({item['score']}/100)",
            f"- **Таймкод:** {_ts(item['start'])}",
            f"- **Почему:** {reasons}",
            f"- **Темы:** {', '.join(item['topics']) or '—'}",
            "",
            f"> {answer}",
            "",
        ]
    return "\n".join(lines)
