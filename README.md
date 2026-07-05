# Provenance Guard

A backend system for classifying submitted text as likely AI-generated, likely human-written, or
genuinely uncertain — with a confidence score, a plain-language transparency label, an appeals
workflow, rate limiting, and a structured audit log. See [planning.md](planning.md) for the full
architecture diagram and design rationale.

**Note on provider**: the assignment's recommended stack uses Groq. This project uses **OpenAI
(gpt-4o-mini)** instead, since the working environment had an existing `OPENAI_API_KEY` and no
Groq key. The LLM call is isolated in `signals.py::llm_signal`, so swapping providers back would
only touch that one function.

## Architecture overview

The path a single submission takes, from input to the label a reader would see:

1. **`POST /submissions`** receives raw text, first passing through Flask-Limiter (10/min,
   100/day per IP — see [Rate limiting](#rate-limiting)).
2. The same raw text is handed to three independent signal functions in `signals.py`, which never
   see each other's output: `llm_signal` (OpenAI semantic judgment), `stylometric_signal`
   (sentence-length variance + vocabulary diversity), and `marker_signal` (AI cliché-phrase
   density). Each returns a normalized `ai_probability` in `[0, 1]`.
3. `scoring.combine_signals()` combines the three into one weighted score, `p_ai` (weights
   re-normalized if a signal — usually the LLM call — is unavailable).
4. `scoring.classify()` maps `p_ai` to a verdict through asymmetric confidence bands (0.75 / 0.30
   — see [Confidence scoring](#confidence-scoring-design--how-it-was-tested)).
5. `scoring.build_label()` renders the verdict + confidence into one of three fixed transparency
   label strings (see [Transparency label variants](#transparency-label-variants)).
6. `db.py` persists the submission and writes a matching row to the structured `audit_log` table.
   The route returns `{id, verdict, confidence, label, signals, status}`.

A contested decision follows a separate, shorter path: `POST /submissions/<id>/appeal` looks up
the existing submission, records the creator's reasoning, flips `status` to `under_review`, and
appends a second `audit_log` row that references the original verdict/confidence alongside the
new reasoning — it never touches the signals or scoring pipeline.

Full ASCII diagram (both flows, labeled with what data passes between each step) is in
[planning.md](planning.md#architecture).

## Setup

```bash
python -m venv .venv
source .venv/bin/activate          # Mac/Linux
pip install -r requirements.txt
```

Create a `.env` in the repo root (already gitignored):

```
OPENAI_API_KEY=your_key_here
```

Run the server:

```bash
python app.py
# Flask dev server on http://127.0.0.1:5000
```

Run the test suite:

```bash
pytest
```

## API

### `POST /submissions`

Submit text for attribution analysis. Rate-limited (see [Rate limiting](#rate-limiting)).

```bash
curl -X POST http://127.0.0.1:5000/submissions \
  -H "Content-Type: application/json" \
  -d '{"content": "So I burned the rice again, third time this week honestly."}'
```

Returns:

```json
{
  "id": 2,
  "content": "...",
  "created_at": "2026-07-05T09:35:39.734981+00:00",
  "verdict": "human-written",
  "confidence": 0.8088,
  "label": "Likely Human-Written (Confidence: 81%) — Our detection system found strong evidence that this content was written by a human, based on writing style and pattern analysis.",
  "signals": { "llm": {...}, "stylometric": {...}, "marker": {...} },
  "status": "published"
}
```

### `GET /submissions/<id>`

Fetch a submission's current state (verdict, label, status).

### `POST /submissions/<id>/appeal`

A creator contests a classification.

```bash
curl -X POST http://127.0.0.1:5000/submissions/1/appeal \
  -H "Content-Type: application/json" \
  -d '{"reasoning": "I wrote this myself; the phrasing is formal because it was for a work report."}'
```

Sets the submission's `status` to `"under_review"` and logs the appeal. Returns `404` if the
submission doesn't exist, `400` if `reasoning` is missing/empty.

### `GET /log`

Returns the structured audit log, most recent entries first.

### `GET /appeals`

The human-reviewer appeal queue: every appeal, newest first, each showing the original
submission's content/verdict/confidence/label alongside the creator's reasoning and current
status — everything a reviewer needs without a second lookup.

## Transparency label variants

The exact text returned in the `label` field, one of three variants depending on the confidence
band (`{pct}` is the rounded percentage confidence *in the stated verdict*):

| Verdict | Exact label text |
|---|---|
| **High-confidence AI** | `"Likely AI-Generated (Confidence: {pct}%) — Our detection system found strong evidence that this content was created by an AI tool, based on writing style and pattern analysis."` |
| **High-confidence human** | `"Likely Human-Written (Confidence: {pct}%) — Our detection system found strong evidence that this content was written by a human, based on writing style and pattern analysis."` |
| **Uncertain** | `"Uncertain Origin (Confidence: {pct}%) — Our detection system could not confidently determine whether this content is AI-generated or human-written. This label reflects genuine uncertainty, not a negative judgment."` |

Design notes:
- Plain language, no jargon — a non-technical reader can act on it without knowing what a
  "signal" or "weighted sum" is.
- The uncertain label explicitly says "not a negative judgment" — uncertainty about origin
  should not read as an accusation.
- "Confidence" is always confidence *in the label shown*, not raw model output — see
  [Confidence scoring](#confidence-scoring-design--how-it-was-tested).

## Multi-signal detection pipeline

Three independent signals (2 required, +1 for the ensemble-detection stretch), combined via a
documented weighted sum:

| Signal | Weight | What it captures | Blind spot |
|---|---|---|---|
| **LLM semantic** (`llm_signal`, OpenAI gpt-4o-mini) | 0.5 | Holistic coherence/tone judgment — asks the model to assess naturalness the way a careful reader would | Black box; no visibility into *why*; can be confidently wrong on text outside its training intuitions (technical writing, non-native English, heavily-edited human prose) |
| **Stylometric** (`stylometric_signal`, pure Python) | 0.3 | Sentence-length variance (burstiness) + type-token ratio (vocabulary diversity) — AI text tends more uniform, human writing "burstier" | Purely structural, blind to content; noisy on short submissions; defeated by a human who writes tersely or an AI prompted for variety |
| **Marker** (`marker_signal`, pure Python) | 0.2 | Density of AI stock phrases ("in conclusion," "delve into," "it is important to note," ...) per 100 words | Trivially defeated by a light edit pass; false-positives on genres that legitimately use those phrases (academic/formal writing) |

Signals never see each other's output — each is computed independently from the same raw text,
then combined in `scoring.combine_signals()`. If the LLM call fails or no API key is configured,
weights are re-normalized across the remaining signals rather than failing the request.

**Why these three**: they're genuinely distinct in *kind* — semantic, structural, and lexical —
not three variations on the same idea. No single blind spot (LLM opacity, stylometric bluntness,
marker gameability) can sink the whole verdict, which is the actual point of an ensemble.

**Why this scoring approach** (weighted sum + asymmetric bands, rather than e.g. a trained
classifier or a simple majority vote): a weighted sum keeps every step inspectable — a reviewer
looking at a contested decision can see exactly which signal pushed the score which way and by
how much, which matters more on a platform making reputational claims about creators than a
marginal accuracy gain would. A majority vote was considered and rejected: with only 3 signals of
very different reliability (LLM semantic judgment vs. two cheap heuristics), a 2-1 heuristic
majority overriding a confident LLM read felt like the wrong failure mode.

**What I'd change if deploying this for real**:
- Replace the naive type-token ratio in `stylometric_signal` with a length-normalized diversity
  metric (e.g. MATTR/MTLD) — testing (see below) showed raw TTR is confounded by text length and
  barely discriminates at normal submission lengths.
- Calibrate weights and thresholds against a real labeled dataset of human vs. AI writing instead
  of hand-picked constants validated against a dozen hand-written samples — the current numbers
  are defensible reasoning, not fitted parameters.
- Call the LLM signal more than once per submission (or at a few temperatures) and average —
  testing found `llm_signal` alone varies meaningfully run-to-run on identical input, which the
  single-call design currently just has to absorb via the other two signals.
- Move rate limiting from IP-based to API-key/account-based — IP is a weak identity boundary
  (shared NATs, proxies) for a real multi-tenant platform.
- Give the `GET /appeals` queue actual reviewer actions (approve/deny/override) instead of being
  read-only — right now a human still has to act outside this system once they've read the queue.

## Confidence scoring design & how it was tested

**Two real examples showing the score isn't constant** (from the calibration runs below):
- **High-confidence case**: `obviously_human_1` ("So I burned the rice again...") → `p_ai=0.05`,
  displayed confidence **95%**, label "Likely Human-Written."
- **Lower-confidence case**: `ambiguous_2` ("The meeting ran long...") → `p_ai=0.31`, displayed
  confidence **31%**, label "Uncertain Origin." Same scoring pipeline, same code path, meaningfully
  different numbers and different label text because the underlying signals actually disagreed
  more on the second one (see the per-signal breakdown in the calibration table below).

Decided the meaning of the score *before* writing the scoring code:

- Each signal returns a normalized `ai_probability` in `[0, 1]`.
- `combine_signals()` computes a weighted sum → `p_ai`.
- **Asymmetric confidence bands** (not a symmetric 50/50 split), because a false positive
  (flagging a human's work as AI) is worse than a false negative on a creative-writing platform:
  - `p_ai >= 0.75` → **high-confidence AI**
  - `p_ai <= 0.30` → **high-confidence human**
  - otherwise → **uncertain**

  The band required to *accuse* content of being AI (0.75+) is narrower than the band required to
  *clear* it as human (≤0.30) — it takes more convergent evidence to make an accusation than to
  clear someone. A single miscalibrated signal can't push a borderline case into an accusation.
- Confidence displayed to the caller is always confidence *in the stated verdict*: for a human
  verdict it's `1 - p_ai`; otherwise it's `p_ai` itself.

This directly satisfies "a 0.51 confidence should produce a meaningfully different label than a
0.95": `classify(0.51)` → uncertain, `classify(0.95)` → high-confidence AI — different bands,
different label text, unit-tested in
`tests/test_scoring.py::test_051_and_095_produce_different_labels`.

### How the scores were tested for meaningfulness

Unit tests confirm the mechanics (weighted combination, weight re-normalization when a signal is
unavailable, different `p_ai` → different labels). To check whether the *scores themselves*
behave sensibly, `tests/calibration_samples.py` runs a fixed set of hand-written samples through
the **live** pipeline (real OpenAI calls), plus a second round using the 4 test inputs from the
course's own milestone doc (one clearly AI, one clearly human, two borderline). Most recent run
of the full set:

```
obviously_ai_1            -> uncertain        p_ai=0.7213  (llm=0.80, stylometric=0.404, marker=1.000)
obviously_ai_2            -> uncertain        p_ai=0.4852  (llm=0.30, stylometric=0.451, marker=1.000)
obviously_human_1         -> human-written    p_ai=0.0500  (llm=0.10, stylometric=0.000, marker=0.000)
obviously_human_2         -> human-written    p_ai=0.2008  (llm=0.10, stylometric=0.503, marker=0.000)
ambiguous_1               -> human-written    p_ai=0.2839  (llm=0.20, stylometric=0.613, marker=0.000)
ambiguous_2               -> uncertain        p_ai=0.3114  (llm=0.20, stylometric=0.705, marker=0.000)
extreme_ai                -> uncertain        p_ai=0.7457  (llm=0.85, stylometric=0.402, marker=1.000)
genuinely_mixed_signal    -> human-written    p_ai=0.1721  (llm=0.20, stylometric=0.240, marker=0.000)
maximally_ai_stress_test  -> ai-generated     p_ai=0.9101  (llm=0.90, stylometric=0.867, marker=1.000)

--- milestone-doc test set ---
clearly_ai_paragraph          -> uncertain      p_ai=0.6543  (llm=0.80, stylometric=0.181, marker=1.000)
clearly_human_ramen_review    -> human-written  p_ai=0.1000  (llm=0.20, stylometric=0.000, marker=0.000)
borderline_formal_econ_text   -> human-written  p_ai=0.2099  (llm=0.20, stylometric=0.366, marker=0.000)
borderline_lightly_edited_ai  -> human-written  p_ai=0.2031  (llm=0.30, stylometric=0.177, marker=0.000)
```

Findings, including two I didn't expect going in and one genuine calibration bug this testing
caught:

1. **Clear human cases score near the human extreme** (0.05–0.28) and clear cliché-loaded
   "AI-styled" cases score high on the marker signal every time (1.000) — the marker signal is
   reliable when clichés are actually present, and never false-positives on the human/ambiguous
   samples (0.000 across the board).
2. **A real calibration bug, found by tabulating raw stylometric output across ~15 samples**: the
   type-token-ratio (vocabulary diversity) half of the stylometric signal was dead weight for
   almost every submission. TTR sat in a narrow 0.82–0.90 band for *all* normal prose regardless
   of authorship — human or AI-styled — and only dropped meaningfully for deliberately mechanical
   repetition (0.386 on the stress-test sample). Averaging it 50/50 with the coefficient-of-
   variation (CV) component, which actually spread out meaningfully (0.0–0.66) between the two
   groups, was silently diluting the more useful half of the signal. Fixed by reweighting the
   internal combination to `0.75 * cv_score + 0.25 * ttr_score` (`signals.py::stylometric_signal`)
   — TTR still fires for genuine mechanical repetition, but no longer drags down ordinary text.
   After the fix, `borderline_formal_human`'s stylometric score correctly rose (0.244 → 0.366),
   matching the milestone doc's own prediction that formal, structurally-uniform academic writing
   "may score mid-high on stylometrics" — and `ambiguous_2` correctly moved from a falsely
   confident "human-written" into "uncertain."
3. **The cliché-heavy "obviously AI" and "clearly AI" samples still land in "uncertain," not
   "high-confidence AI," even after the fix.** Both `obviously_ai_1` (0.72) and the milestone
   doc's own `clearly_ai_paragraph` (0.65) sit close to but under the 0.75 threshold. This isn't
   the stylometric bug — my hand-written cliché-stuffed paragraphs and the milestone doc's example
   both have genuinely varied sentence lengths (sounding AI-*ish* lexically doesn't automatically
   make prose structurally uniform), and the LLM signal itself rates them moderately (0.8), not
   maximally, confident. Because the bands are asymmetric and require convergence, one
   strongly-agreeing signal (marker) plus one moderately-agreeing signal (LLM) isn't enough to
   cross 0.75 on its own. `maximally_ai_stress_test` (deliberately uniform structure *and* maximal
   cliché density) confirms the "high-confidence AI" band is reachable when signals genuinely
   agree (0.91) — this is the system behaving as designed: conservative about accusations by
   default, not a bug to keep chasing.
4. **The `borderline_lightly_edited_ai` sample from the milestone doc lands confidently human
   (0.20), not mid-range as the doc anticipated.** Investigated directly: none of the three
   signals detect anything AI-like in it — no clichés (marker=0), moderate sentence variety
   (stylometric=0.177), and the LLM itself rates it 70% likely human. This text genuinely doesn't
   present any of the surface tells this pipeline looks for; a more sophisticated detector (e.g.
   one using perplexity/burstiness against a real language model, which is out of scope for this
   project's infra budget) might do better here. Documented as a known limitation rather than
   force-fit.
5. **The LLM signal alone is noisy run-to-run.** `obviously_ai_2` scored `llm=0.7`, then `0.2`,
   then `0.3` across three separate runs on the identical input, at `temperature=0`. That
   instability is itself the strongest argument for not relying on a single signal — the
   stylometric and marker signals held steady across all runs and kept the combined verdict from
   swinging as wildly as the LLM signal alone would have.

## Appeals workflow

`POST /submissions/<id>/appeal` with `{"reasoning": "..."}`:
1. Looks up the submission (404 if missing).
2. Inserts a row into `appeals` (submission_id, reasoning, timestamp).
3. Sets `submissions.status = "under_review"`.
4. Writes an `audit_log` entry (`event_type="appeal"`) that references the *original* verdict and
   confidence alongside the new reasoning, so the log preserves the full history of a contested
   decision.

Automated re-classification is intentionally not implemented (per spec) — a human reviewer acts
on the queue exposed by `GET /appeals`, which shows every appeal alongside the original
submission's content, verdict, confidence, and label (see [API](#get-appeals) above) — everything
needed to decide the appeal without a second lookup.

Verified end-to-end:
```
$ curl -X POST .../submissions/1/appeal -d '{"reasoning": "I wrote this myself..."}'
{"appeal_id": 1, "submission_id": 1, "status": "under_review", ...}

$ curl .../submissions/1
{"id": 1, "status": "under_review", ...}

$ curl .../appeals
[{"appeal_id": 1, "submission_id": 1, "original_verdict": "uncertain",
  "original_confidence": 0.7233, "reasoning": "I wrote this myself...",
  "status": "under_review", ...}]
```

## Rate limiting

Applied to `POST /submissions` via Flask-Limiter, keyed by remote IP:

**10 requests/minute, 100 requests/day.**

Reasoning:
- A legitimate creator interactively drafting and resubmitting rarely exceeds a handful of
  submissions per minute — 10/min leaves headroom for normal interactive use (submit, tweak,
  resubmit) while still blocking scripted burst-flooding of the classification endpoint.
- 100/day caps sustained scraping/abuse from a single source across a working session without
  meaningfully punishing a genuinely prolific single user.

Verified two ways. A clean burst of 12 rapid requests against a fresh limiter window:
```
201 201 201 201 201 201 201 201 201 201 429 429
```
And, in a separate run where 3 submissions had already been made earlier in the same minute
before firing 12 more rapid requests:
```
201 201 201 201 201 201 201 429 429 429 429 429
```
7 succeeded (bringing the running total to 3 + 7 = 10) before the remaining 5 were rejected with
`429` — confirming the limit is tracked cumulatively per IP across the whole minute window, not
just reset per burst.

## Audit log

Every submission and every appeal writes a structured `audit_log` row (timestamp, event_type,
submission_id, verdict, confidence, signals, note). Real entries from `GET /log` after one
submission + human-styled submission + an appeal on the first:

```json
[
  {
    "id": 3,
    "event_type": "appeal",
    "submission_id": 1,
    "timestamp": "2026-07-05T09:39:35.705692+00:00",
    "verdict": "uncertain",
    "confidence": 0.7233,
    "note": "I wrote this myself as a caption draft; the phrasing just happens to be formal because it was for a work report."
  },
  {
    "id": 2,
    "event_type": "submission",
    "submission_id": 2,
    "timestamp": "2026-07-05T09:35:39.734981+00:00",
    "verdict": "human-written",
    "confidence": 0.8088,
    "note": null
  },
  {
    "id": 1,
    "event_type": "submission",
    "submission_id": 1,
    "timestamp": "2026-07-05T09:35:38.230561+00:00",
    "verdict": "uncertain",
    "confidence": 0.7233,
    "note": null
  }
]
```

(`signals` field, containing the full per-signal breakdown, omitted above for brevity — it's
present on every real entry returned by `GET /log`.)

## Known limitations

Two specific, signal-tied cases this system would likely get wrong (not generic "needs more
data" — see `planning.md`'s Anticipated edge cases section for a third):

1. **Poems or lyrics with intentional repetition and simple vocabulary.**
   `stylometric_signal` splits sentences on `.!?`. A poem written with a repeated refrain and
   short, uniform lines produces *low* sentence-length variance and *low* type-token ratio —
   exactly the numeric pattern the CV and TTR sub-scores treat as AI-like uniformity — even though
   repetition-as-craft is a deliberate human literary choice, not a statistical accident. The
   marker signal wouldn't rescue this case (poems rarely contain phrases like "in conclusion"),
   so a human-written poem in this style could plausibly get pulled toward "uncertain" or worse
   purely because of its structure, not its content.
2. **Very short submissions (roughly under 10 words or a single sentence).**
   `stylometric_signal` explicitly falls back to a neutral `0.5` when `sentence_count < 2` or
   `word_count < 10` — there isn't enough data to measure variance or vocabulary diversity
   meaningfully. That means the verdict for very short text rests almost entirely on the LLM and
   marker signals, and testing showed the LLM signal alone is noisy run-to-run on identical input
   (`obviously_ai_2` scored `llm=0.7`, then `0.2`, then `0.3` across separate runs) — so short
   submissions are the least-corroborated case this system handles, structurally, not just
   anecdotally.

## Spec reflection

**Where the spec helped**: deciding the confidence-band thresholds (0.75 / 0.30, asymmetric) and
the exact label text in `planning.md` *before* writing `scoring.py` meant there was no ambiguity
to resolve mid-implementation — `classify()` and `build_label()` were direct translations of
already-made decisions, not decisions made in code. That separation is also why the asymmetric
banding (the direct response to the false-positive-is-worse framing in the assignment) survived
implementation unchanged; it was locked in before any real signal output existed to second-guess it.

**Where the implementation diverged from the spec, and why**: the original Milestone 1 API sketch
only listed four endpoints (`POST /submissions`, `GET /submissions/<id>`,
`POST /submissions/<id>/appeal`, `GET /log`) — it didn't include a dedicated appeals queue.
Milestone 2's explicit question ("what would a human reviewer see when they open the appeal
queue?") exposed that gap: `GET /log` and `GET /submissions/<id>` could answer it only
indirectly, by filtering a general-purpose log or looking up one submission at a time. `GET
/appeals` was added mid-build specifically because writing out the answer to that spec question
made the missing piece concrete instead of leaving it implicit.

## AI usage

This project was built with Claude Code (Sonnet 5) as the implementation agent, working directly
from the `planning.md` spec and architecture diagram written before any code existed. Two specific
instances where generated output needed correction after testing, not before:

1. **Stylometric signal weighting.** The first implementation of `stylometric_signal` averaged its
   two sub-metrics (sentence-length coefficient of variation and type-token ratio) 50/50. Testing
   it across roughly 15 real human/AI-styled samples (both hand-written calibration samples and
   the Milestone 4 test set) showed TTR sat in a flat 0.82–0.90 band for essentially all normal
   prose regardless of authorship, contributing nothing except for one deliberately-repetitive
   stress-test sample. I revised the combination to `0.75 * cv_score + 0.25 * ttr_score` after
   tabulating that data — the even split was a reasonable-looking default that silently diluted
   the more useful half of the signal, and it only surfaced by printing raw per-signal values
   across many samples rather than trusting the combined score.
2. **Calibration sample extremity.** The first hand-written "obviously AI-generated" calibration
   samples (cliché-loaded paragraphs) never crossed the 0.75 high-confidence-AI threshold — they
   landed in "uncertain" because the underlying sentences still had genuine structural variety
   despite sounding AI-*ish* lexically. Rather than lowering the threshold to force a match (which
   would have undermined the deliberately conservative asymmetric design), I added a new,
   deliberately mechanical `maximally_ai_stress_test` sample (uniform sentence length, repeated
   phrase templates) specifically to verify the high-confidence-AI band was reachable in practice,
   not just in theory — a case of overriding the instinct to "fix" the threshold instead of
   recognizing the samples themselves were the wrong test.

## Portfolio walkthrough

Not recorded as part of this session — a screen-capture walkthrough is something to record
yourself. Suggested script, keyed to what's already running and tested:
1. Start the server (`python app.py`), show the four/five routes briefly in `app.py`.
2. Submit one clearly-human and one cliché-loaded text via curl, show the two different labels
   come back.
3. File an appeal on one of them, `GET /submissions/<id>` to show `status: under_review`, then
   `GET /appeals` to show the reviewer-queue view.
4. Fire the 12-rapid-request loop, show the `429`s appear after 10.
5. `GET /log`, scroll through a few entries, point out the per-signal breakdown in one of them.
6. Say one sentence on the asymmetric confidence bands and why (false positives are worse than
   false negatives on a creative platform).

## Stretch feature implemented: ensemble detection

Three signals (semantic / structural / lexical, see table above) combined via a documented fixed
weighting (0.5 / 0.3 / 0.2 for LLM / stylometric / marker), with graceful weight re-normalization
if a signal is unavailable (`scoring.combine_signals`). Not implemented in this submission:
analytics dashboard, provenance certificate, multi-modal support — deferred to keep the required
features solid within the project's time budget (see [planning.md](planning.md#stretch-feature-ensemble-detection)).

## Project structure

```
app.py       Flask routes, rate limiting
config.py    env vars, signal weights, confidence thresholds, rate limits
signals.py   llm_signal(), stylometric_signal(), marker_signal()
scoring.py   combine_signals(), classify(), build_label()
db.py        SQLite schema + CRUD (submissions, appeals, audit_log)
tests/       pytest suite + calibration_samples.py (manual live-pipeline check)
planning.md  architecture diagram + design rationale
```
