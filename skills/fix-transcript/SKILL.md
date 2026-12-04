---
name: fix-transcript
description: Correct ASR errors in a Whisper transcript by context — product names, tech terms, Russian morphology, and speaker-attributed wording — without changing meaning or timestamps. Use after transcription and before interview review.
---

# fix-transcript

Turn a raw Whisper transcript into a readable document where terms are spelled
the way the speakers actually meant them.

This skill is the **judgement** layer. The deterministic layer is
`app/glossary.py` + `data/glossary.json`; run that first, then use this skill
for everything a glossary cannot catch.

## When to use

- `transcript.md` exists and is readable but wrong in places.
- Names like `Kibana`, `Kafka`, `Postman`, `RestAssured` came out as Russian
  phonetic soup.
- The candidate is female but verbs are masculine (Whisper has no speaker
  metadata and defaults to masculine forms).
- You need a clean `.md` a human can read, not a word-for-word log.

Do **not** rewrite style, shorten answers, translate, or "improve" grammar
beyond what is needed to restore the speaker's words.

## Inputs

| Input | Where |
|---|---|
| raw segments | `output/<job>/transcript.json` |
| deterministic pass | `output/<job>/corrected.md`, `corrections.json` |
| glossary | `data/glossary.json` |
| optional context | job title, company, stack, candidate gender, known projects |

## Procedure

1. **Read the whole transcript before editing.** Term errors cluster: once you
   identify the project, the next ten garbled words decode themselves.
2. **Collect unknown tokens.** Anything that looks like a proper noun and is
   not in the glossary goes on a list. For each one, decide:
   - *confident* — the surrounding sentence makes the referent unambiguous
     (`кабана` next to `лог`, `дашборд` → Kibana);
   - *probable* — plausible but needs confirmation;
   - *unknown* — keep the raw form and mark it, never invent a product name.
3. **Apply corrections with word boundaries**, not blind `str.replace`.
   Use `app.glossary.apply_glossary()` so case and Cyrillic/Latin edges are
   handled. Add new pairs to `data/glossary.json` only for *confident* cases.
4. **Fix morphology only where the meaning is certain.** If the interviewer
   says «ты работала», convert the candidate's masculine past-tense verbs to
   feminine throughout. Do not change person or number anywhere else.
5. **Preserve structure.** Keep one line per segment with its timecode:
   `` - `00:12:34` text ``. Never merge or drop segments silently; if two
   segments are one sentence, keep both timecodes.
6. **Record what changed.** Append a short `## Правки` section listing
   term fixes and any unresolved tokens. This is what makes the document
   auditable.
7. **Verify.** Re-read the corrected file against the raw one and check:
   no invented facts, no lost negations, no changed numbers, no shifted
   timestamps.

## Output

`corrected.md` next to the raw transcript, same segment structure, plus:

```markdown
## Правки

- `кабана` → **Kibana** (3)
- `долит` → **DELETE** (1)
- Не распознано: «Трихмодуль» — название проекта, оставлено как есть.
```

## Failure modes

| Symptom | Cause | Fix |
|---|---|---|
| Term replaced inside another word | naive substring replace | use `apply_glossary()` boundaries |
| Every sentence "cleaned" into something the speaker did not say | over-editing | revert to raw, change only listed tokens |
| Female candidate still masculine | morphology pass skipped | apply feminine forms consistently |
| New product name appears that nobody mentioned | model guessed | keep raw form, list under unresolved |

## Non-goals

- Speaker diarization (see the limitations in `README.md`).
- Removing filler words — the review step needs the real answer length.
- Translating.
