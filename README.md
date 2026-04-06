# Paper Recommender

A personal arXiv paper recommendation system. Fetches the latest papers, scores them against your research interests using an LLM + a learned ML preference model, and serves a clean web UI for reading and voting.

Works with **any supported LLM provider** — Anthropic, OpenAI, Gemini, DeepSeek, or Groq.

---

## Quick Start

**1. Clone and set up**
```bash
git clone <this-repo>
cd paper-recommender
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

**2. Configure**
```bash
cp .env.example .env
# Edit .env — set at least one LLM API key and ENABLE_RUN_NOW=true
```

**3. Set your research profile**

Start the app, visit **http://localhost:5001/profile** and fill in:
- Research interests (primary ranking signal)
- Papers you have authored (gives the LLM context on your style)
- Optionally: Google Scholar ID to auto-import publications

Scholar is **never called automatically** — only when you click "Sync from Scholar". All data stays in `data/papers.db` on your machine.

**4. Run**
```bash
# Terminal 1 — daily scheduler (fires at SCHEDULE_HOUR, default 8am)
python scheduler.py

# Terminal 2 — web UI
python app.py
# Open http://localhost:5001
```

---

## Fetch Logic

### Default (no date selected)

Each run fetches the **latest `ARXIV_MAX_RESULTS` papers** from arXiv sorted by submission date descending, with **no date filter**. arXiv naturally returns the most recently released papers first.

**Watermark deduplication:** the fetcher remembers the most recently stored paper from the previous run. On the next run it stops as soon as it encounters that paper, so only genuinely new papers are downloaded and sent to the LLM. This prevents re-processing the same papers and wasting tokens.

### Catching up on a past date

Use the **date picker** next to "Fetch & Re-rank" to request a specific past date. The fetcher pulls up to 1000 papers and filters to that date. If no papers are found for the exact date (e.g. arXiv processing delay over weekends), it automatically tries ±1 day and logs which dates were actually used.

### arXiv date note

arXiv stores `published` as the **author's submission date**, not the public release date. Papers submitted Friday appear on the website the following Monday, but their API date is Friday. Keep this in mind when selecting historical dates:

| You select | Papers you get |
|---|---|
| Thursday | Papers submitted Thursday (released Friday) |
| Friday | Papers submitted Friday (released following Monday) |
| Weekend | Usually empty — use Friday or Monday instead |

The default (no date) fetch avoids this entirely by just taking whatever arXiv serves as most recent.

### Volume

`ARXIV_MAX_RESULTS` (default `100`) controls how many papers are fetched per default run. The five tracked categories (`cs.AI`, `cs.LG`, `cs.CL`, `cs.CV`, `cs.IR`) together receive ~300–500 new papers on a typical weekday. Set to `500`–`1000` for broader coverage; more papers means more LLM calls and higher cost.

---

## Ranking Pipeline

Runs at `SCHEDULE_HOUR` every day, or on demand via the "Fetch & Re-rank" button.

```
1. Load profile       — interests + own papers from local DB
2. Fetch papers       — latest N new papers (watermark stops at last known paper)
3. Load signals       — topic / author / institution vote weights from DB
4. ML preference      — TF-IDF + Ridge Regression trained on your up/down votes
5. LLM relevance      — each paper scored 0–10 in batches of 25
6. Reputation score   — weight from tracked institutions (Settings page)
7. Composite score    — all signals combined, capped at 10.0, saved to DB
8. Daily digest       — one-sentence LLM summary + hot topics + highlights
9. Summaries          — LLM 3-sentence summary for top 20 papers
```

### Composite score formula

```
composite = llm_score       (0–10,  semantic relevance, dominates)
          + ml_score        (0–2,   TF-IDF Ridge trained on your votes)
          + reputation      (0–1.5, tracked-institution weight)
          + author_signal   (±1.0,  per-author vote history)
          + inst_signal     (±1.0,  per-institution vote history)
          + topic_signal    (±1.0,  keyword-level vote signals)
          → capped at 10.0, displayed with 1 decimal place
```

**LLM score calibration:** the prompt instructs the model to use the full 0–10 range, reserving 8+ for papers directly on your core topics, with ~60–70% of papers scoring 3–7. This prevents all scores clustering in a narrow range.

The ML and vote signals start at zero and improve as you vote on papers. The more you use the app, the more personalised the ranking becomes.

---

## Voting

Each paper has two buttons: **👍 Useful** and **👎 Not useful**.

Votes serve two purposes:
1. **Immediate signal** — updates per-author, per-institution, and per-topic weights used in the next pipeline run
2. **ML training data** — the TF-IDF + Ridge model trains on your votes to learn your content preferences (useful = 1.0, not useful = 0.0)

---

## Pages

| URL | Description |
|---|---|
| `/` | Daily paper feed — browse, read summaries, vote |
| `/paper/<id>` | Full paper view — abstract, summary, vote |
| `/profile` | Research interests, own papers, optional Scholar sync |
| `/settings` | Tracked institutions, clear data |
| `/history` | Vote history |

---

## Tracked Institutions

In **Settings** you can add institutions you want to follow. Each entry has:
- **Name** — display label
- **Pattern** — regex matched against the paper abstract (case-insensitive)
- **Weight** — score bonus added when matched (0–1.5 recommended)

Papers whose abstract mentions a tracked institution receive the institution's weight as a bonus on top of the LLM score. Patterns reload automatically after any Settings change.

---

## Configuration

All settings live in `.env`:

| Variable | Default | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | Anthropic API key |
| `OPENAI_API_KEY` | — | OpenAI API key |
| `GEMINI_API_KEY` | — | Google Gemini API key |
| `DEEPSEEK_API_KEY` | — | DeepSeek API key |
| `GROQ_API_KEY` | — | Groq API key |
| `LLM_MODEL` | *(provider default)* | Override model (e.g. `gpt-4o-mini`) |
| `SCHEDULE_HOUR` | `8` | Hour to run the daily pipeline (24h) |
| `ARXIV_MAX_RESULTS` | `100` | Papers fetched per default run |
| `ENABLE_RUN_NOW` | `false` | Set `true` to enable the on-demand button |
| `DB_PATH` | `data/papers.db` | SQLite database path |

The first API key found wins. Default models: `claude-sonnet-4-6` (Anthropic), `gpt-4o` (OpenAI), `gemini-2.0-flash` (Gemini), `deepseek-chat` (DeepSeek), `llama-3.3-70b-versatile` (Groq).

---

## Cost Estimate

Per run with `ARXIV_MAX_RESULTS=100`, using claude-sonnet-4-6:

| Step | Tokens |
|---|---|
| LLM ranking (100 papers, 4 batches) | ~10 000 input |
| Daily digest | ~1 000 input |
| Summaries (top 20) | ~8 000 input |
| **Total** | **~$0.05–0.10 / run** |

With `ARXIV_MAX_RESULTS=1000`, multiply ranking cost by ~10. Cheaper models (Gemini Flash, DeepSeek, Groq Llama) reduce cost to near zero.

---

## Project Structure

```
paper-recommender/
├── app.py                 # Flask web app + all routes
├── scheduler.py           # APScheduler daily job
├── config.py              # Settings loaded from .env
├── log_stream.py          # SSE live-log streaming to browser
├── db/
│   ├── database.py        # All SQLite access (get/save functions)
│   └── schema.sql         # DB schema (auto-applied on startup)
├── services/
│   ├── arxiv_fetcher.py   # arXiv fetch with watermark deduplication
│   ├── recommender.py     # Pipeline orchestration
│   ├── claude_service.py  # LLM calls: ranking, summarisation, digest, greeting
│   ├── llm_client.py      # Provider-agnostic completion wrapper
│   ├── ml_ranker.py       # TF-IDF + Ridge preference model (trained on votes)
│   ├── reputation.py      # Tracked-institution regex matching
│   └── scholar.py         # Local profile + optional Scholar sync
├── templates/             # Jinja2 HTML templates
├── static/                # CSS (style.css) + JS (main.js)
└── data/                  # SQLite DB — auto-created, gitignored
```

---

## Requirements

- Python 3.10+
- At least one LLM API key
