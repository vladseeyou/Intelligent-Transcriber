# QA Interview Transcriber

Local pipeline for QA interview recordings: **audio → markdown → term correction → answer review**.
No cloud, no API keys, no uploads — everything runs on your machine.

```
 ┌──────────────┐   ┌───────────────┐   ┌──────────────────┐   ┌─────────────────┐
 │ 1. model     │ → │ 2. transcribe │ → │ 3. fix terms     │ → │ 4. review       │
 │ faster-whisper│  │ segments +    │   │ glossary + rules │   │ Q/A pairs +     │
 │ int8 / CPU   │   │ md + srt + json│  │ corrected.md     │   │ verdicts        │
 └──────────────┘   └───────────────┘   └──────────────────┘   └─────────────────┘
```

## Why

Interview recordings are usually 8–16 kHz voice, full of product names and tech
terms that ASR mangles: `кабана → Kibana`, `долит → DELETE`, `отжаве → Java`.
And a 60-minute transcript is not a deliverable — you need the questions and a
map of where the candidate was strong or vague.

This tool does all four steps in one place, writes plain markdown, and keeps the
reasoning behind every score visible.

## Features

- **Two engines**: `faster-whisper` (CTranslate2, CPU) by default, or **whisper.cpp + Vulkan** for an AMD/Intel GPU on Windows — a 2.5-minute fragment runs in ~11 s on an RX 6600M.
- **Any common audio**: mp3, aac, m4a, amr, wav, opus, flac, ogg, mp4 — decoding goes through PyAV (bundled FFmpeg), no separate ffmpeg.exe needed.
- **Model manager**: download and cache Whisper models from the UI (`tiny` … `large-v3-turbo`).
- **Two modes before transcription**: **QA interview** (questions + answer verdicts) or **work dialogue** (important topics, no scoring).
- **One-click conveyor**: start once and get transcript → corrected text → answer review or topic map, with progress and live logs.
- **Automatic artefacts**: `transcript.md`, `transcript.srt`, `transcript.json` written on completion.
- **Glossary correction**: 30+ QA/IT terms with known ASR variants, editable via `data/glossary.json`; produces `corrected.md` + `corrections.json`.
- **Answer review**: splits the transcript into question/answer pairs and scores each answer with explainable signals (`review.md` + `review.json`).
- **Topic map**: for work dialogues, ranks recurring terms/phrases and highlights the fragments where they cluster (`topics.md` + `topics.json`).
- **Light app layer**: stdlib HTTP server + vanilla JS UI — no FastAPI, no build step. The only heavyweight dependency is `faster-whisper` (with PyAV and onnxruntime).

## Quick start

Windows:

```bat
git clone https://github.com/vladseeyou/Intelligent-Transcriber.git
cd excel
run.bat
```

Linux / macOS:

```bash
git clone https://github.com/vladseeyou/Intelligent-Transcriber.git
cd excel
./run.sh
```

Both scripts create `.venv`, install requirements and start the server on
<http://127.0.0.1:8777>.

Manual start:

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # Windows
.venv/bin/pip install -r requirements.txt       # Linux/macOS
python -m app.server
```

Python 3.10+ is enough. CPU-only works out of the box: no CUDA, no ROCm. On a
16-thread laptop `large-v3-turbo` runs at roughly 3× realtime, `small` at
roughly 6×.

## GPU acceleration (AMD / Intel, Windows)

faster-whisper cannot use an AMD GPU on Windows: CTranslate2's ROCm wheels need
HIP SDK 7.1+, which is Windows 11 only and does not cover `gfx1032` (RX 6600M).
The working path is **whisper.cpp with the Vulkan backend** — one prebuilt
binary, no ROCm, no CUDA, no compiler.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/install-whisper-vulkan.ps1
```

The script downloads a pinned `whisper-vulkan-win-x64.zip`, verifies its
SHA-256 and extracts `whisper-cli.exe` into `tools/whisper-vulkan/`. Then open
the UI, switch the model card to **GPU · Vulkan** and load a model — GGML
weights are downloaded on first use into `models/ggml/`. Both directories are
git-ignored.

CLI equivalent:

```bash
python -m app.cli pipeline interview.mp3 --engine vulkan
```

Notes:

- the engine toggle only appears enabled when `whisper-cli.exe` and the Vulkan
  runtime are found; the status bar shows the selected device;
- the discrete GPU is preferred automatically; override with
  `WHISPER_CPP_DEVICE=<index>` (see `GET /api/status` for indices);
- `WHISPER_CPP_CLI`, `WHISPER_CPP_DIR` and `WHISPER_CPP_MODELS` override binary
  and model locations;
- on a hybrid laptop the integrated GPU is usually slower than the CPU — pick
  the discrete one;
- if Vulkan is unavailable the app still works on CPU; nothing else changes.

Measured on a 140 s Russian excerpt, `small` model:

| Engine | Time | Speed |
| --- | --- | --- |
| whisper.cpp · Vulkan, RX 6600M | 8–11 s | 13–18× realtime |
| whisper.cpp · CPU | 32 s | 4.4× realtime |
| faster-whisper · CPU int8 | 23–50 s | 3–6× realtime |

`large-v3-turbo` on Vulkan takes about the same 11 s for this fragment, so it
is the recommended GPU model: near-`large` quality at `small`-class speed.

## UI walkthrough

1. **Модель** — pick CPU or GPU (Vulkan) and a model, press «Загрузить». First
   run downloads weights: from Hugging Face into `~/.cache/huggingface` for CPU,
   into `models/ggml/` for GPU.
2. **Аудио** — paste a path or use the built-in file browser, choose language
   (`ru` by default, `auto` for detection) and the mode:
   - **Собеседование QA** — questions + answer verdicts;
   - **Рабочий диалог** — important topics only, participants are not scored.
3. **Распознавание** — progress bar with live segments. When it finishes the
   whole conveyor runs automatically: `transcript.md`/`.srt`/`.json`, then the
   glossary correction, then the mode's final stage.
4. **Коррекция** — the automatic pass lists every replacement
   (`Kibana ← кабана ×3`); press the button again after editing the glossary —
   it refreshes the review or the topic map too.
5. **Разбор / Темы** — QA mode shows question/answer pairs with
   `сильный / средний / слабый` verdicts, scores and reasons; dialogue mode
   shows ranked topics with timestamps and key fragments.

## Output layout

```
output/<audio-name>-<timestamp>/
├── transcript.md      # raw transcript, one line per segment with timecode
├── transcript.srt     # subtitles
├── transcript.json    # segments + metadata (machine-readable)
├── corrected.md       # after glossary correction
├── corrected.json     # corrected segments + metadata
├── corrections.json   # [{term, variant, count}, ...]
├── review.md          # QA mode: question/answer review
├── review.json        # same data for tooling
├── topics.md          # dialogue mode: ranked topics + key fragments
└── topics.json        # same data for tooling
```

Only the file for the chosen mode is produced (`review.*` or `topics.*`).

`output/` is git-ignored.

## CLI

Every stage also works without the browser:

```bash
python -m app.cli pipeline interview.mp3 --mode qa
python -m app.cli pipeline meeting.mp3 --mode dialog
python -m app.cli transcribe interview.mp3 --model large-v3-turbo --language ru
python -m app.cli transcribe interview.mp3 --engine vulkan
python -m app.cli correct output/<job>/transcript.json
python -m app.cli review  output/<job>/transcript.json
python -m app.cli glossary
```

`pipeline` runs the same one-click conveyor as the UI. `transcribe`, `correct`
and `review` expose single stages; they read `transcript.json` and write next
to it, so a job produced by the UI can be reprocessed from the terminal and
vice versa.

## Tests

```bash
python -m unittest discover -s tests -v
```

The tests cover glossary boundaries and the question/scoring heuristics; they
need no audio and no model.

## Glossary

`data/glossary.json` is a list of entries:

```json
[
  { "term": "Kibana", "variants": ["кабана", "кибана", "кибаной"] },
  { "term": "RestAssured", "variants": ["ресташурд", "ростапе"] }
]
```

Matching is case-insensitive and guarded by letter/digit boundaries, so a
`тест` variant will not rewrite `тестировщик`, and `смог` is left alone. Add
your own product names — that is where most of the value is.

## How the review works

The review is **heuristic, not an LLM**:

- a segment counts as a question if it has `?`, starts with an imperative
  (`расскажи`, `оцени`…) or with a question word plus a second-person marker
  (`ты`, `вам`, `помнишь`…); known false friends (`как будто`, `где-то`,
  `что касается`) are filtered out;
- consecutive question segments merge into one question; the following
  non-question segments become the answer;
- the answer score grows with tech terms, numbers, first-person action verbs
  and reasonable length, and drops for hedges (`не помню`, `не сталкивалась`),
  one-line answers and bare confirmations.

Verdict thresholds: `≥78` strong, `≥52` medium, otherwise weak. Every verdict
carries its reasons, so a human can override it.

Limitations you should know:

- **no speaker diarization** — speaker turns are inferred from question/answer
  patterns; crosstalk and interruptions break it;
- heuristics are tuned for **Russian** interviews; other languages will mostly
  produce zero pairs;
- music, singing and heavy noise are not transcribed (Whisper hallucinates
  captions like “Thank you” or “Subscribe to the channel” there — treat such
  output as empty).

## How the topic map works

Dialogue mode does not look for questions and does not score anyone. It builds
a map of the conversation:

- text is tokenised, stopwords and one-off words are dropped;
- Russian endings are lightly stemmed, so `релиз / релиза / релизе` become one
  topic;
- adjacent content words form phrases, so `личный кабинет` outranks a bare
  `кабинет`;
- each topic keeps its mention count, first/last timestamp, and the fragments
  where topics cluster are returned as key moments.

The report is `topics.md` (table + fragments) and `topics.json` (same data for
tooling). This is frequency-based, not semantic: synonyms are not merged and
rare but critical one-off topics can be missed. Use it as a navigation aid, not
as meeting minutes.

## Skills

The two non-obvious steps are documented as reusable skills:

- [`skills/fix-transcript/SKILL.md`](skills/fix-transcript/SKILL.md) — context-aware term correction;
- [`skills/review-answers/SKILL.md`](skills/review-answers/SKILL.md) — question extraction and answer scoring.

## Project structure

```
app/
├── server.py      # stdlib HTTP API + static files
├── pipeline.py    # model → transcribe → correct → review, job registry
├── whispercpp.py  # Vulkan/whisper.cpp backend, device pick, GGML models
├── analysis.py    # Q/A pairing, scoring, markdown report
├── glossary.py    # glossary loading and replacement
└── static/        # index.html, app.js, style.css
data/glossary.json
scripts/install-whisper-vulkan.ps1
skills/…
output/            # generated, git-ignored
models/, tools/    # downloaded models/binaries, git-ignored
```

## Privacy

Nothing leaves the machine: models are downloaded once, audio is decoded and
transcribed locally, artefacts stay in `output/`. If you publish a repository
built from this, keep real interviews and personal notes out of it
(`private/` is ignored by default).

## License

MIT — see [LICENSE](LICENSE).
