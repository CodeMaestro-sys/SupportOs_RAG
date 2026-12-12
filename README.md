# SupportOps: evidence-backed reply drafting for support agents

<!-- After you push, add the build badge here, replacing USER and REPO:
![tests](https://github.com/USER/REPO/actions/workflows/tests.yml/badge.svg) -->

SupportOps helps a support agent at a small online store answer repetitive customer questions. It retrieves the relevant
passages of the store's policy documents, drafts a reply that cites them, **checks every sentence of the draft against
that evidence**, and shows the agent what is and isn't backed. When the documents don't cover a question, it refuses to
draft instead of guessing. When a message is too vague, it asks one clarifying question. The agent reviews, edits and
resolves the ticket in a small web app.

It is a portfolio project (one developer, about five weeks) built as a small product: a data pipeline, a retrieval and
drafting pipeline, a verification step, a REST API with a database, a review screen, tests, continuous integration, and
a measured evaluation against a baseline.


![Review screen](C:\Users\User\Desktop\ML PROJECTS\RAG\docs\screenshot\review_screen.png) 

## The problem

Small teams answer the same questions again and again (refunds, delivery, account access) by searching documentation and
old tickets by hand. Helpdesk tools already draft replies with AI. Their weakness is that a fluent draft looks right even
when the evidence behind it is thin, outdated or missing, and the agent has no quick way to tell. SupportOps is built
around one idea: **an agent can trust a draft only if the system shows what each sentence rests on, and says "not enough
evidence" when there is none.**

## What it does

1. **Retrieve.** The customer's message is matched against 67 passages from 18 policy documents using dense embeddings.
2. **Draft.** A language model writes a reply using only those passages, citing each one `[1]`, `[2]`. It may answer,
   ask one clarifying question, or reply `NOT_ENOUGH_EVIDENCE`.
3. **Verify.** A *different* model labels each sentence `supported`, `unsupported` or `not_factual`. A separate rule
   check flags numbers, emails and web addresses that appear in no passage. Fixed boilerplate (greetings, hand-offs) is
   not checked.
4. **Review.** The agent sees the draft sentence by sentence (green, red, grey), the evidence, and similar resolved
   tickets for context. They accept, edit or replace the reply and resolve the ticket. The edit is recorded.

```mermaid
flowchart LR
    M["Customer message"] --> R["Retrieve passages<br/>dense embeddings"]
    R --> D["Draft with citations<br/>Gemini, prompt C"]
    D -->|answered| V["Verify every sentence<br/>second model + number and contact check"]
    D -->|clarifying question| S["Agent review screen"]
    D -->|not enough evidence| S
    V --> S
    S --> X["Accept, edit or replace<br/>reply recorded"]
    M -.-> P["Similar resolved tickets<br/>shown to the agent only"]
    P -.-> S
```

## Results

The table below was measured on a held-out test split that was not touched during development, with all settings
frozen before the run. The baseline is BM25 over whole documents (top 2), a plain prompt, no citations, no abstaining,
and no verification: it always answers.

| Measurement | Baseline | SupportOps |
|---|---|---|
| Right document among the passages shown to the model (92 test tickets) | 39 of 92 = **42%** (95% CI 33 to 53%) | 87 of 92 = **95%** (95% CI 88 to 98%) |
| Questions the documents do **not** cover that it answered (23 tickets) | 23 of 23 = **100%** | 0 of 23 = **0%** (95% CI 0 to 14%) |
| Answerable test tickets: answered / clarifying question / refused | 92 / 0 / 0 | 67 / 7 / 18 |
| Answered drafts citing the right document | not applicable | 64 of 67 = 96% |
| Unsupported sentences, 20 paired tickets labelled by hand | 7 of 75 factual sentences, in 7 of 20 drafts | 0 of 56, in 0 of 20 drafts |
| Unsupported sentences by the verifier, all answered test drafts | 19 of 92 drafts (21%) | 6 of 67 drafts (9%) |

Retrieval on a development sample (1,137 past-ticket questions that were used while tuning, so this is not a clean
test; hit@5 and MRR): BM25 0.749 and 0.543, dense embeddings over passages **0.970 and 0.832**, equal-weight hybrid
0.885 and 0.697. A second slice of 1,140 questions gave the same pattern.

How to read these:

- **The two clear results** are retrieval (the confidence intervals do not overlap) and abstention (the baseline
  answered every question the documents cannot answer; SupportOps answered none).
- **Fewer unsupported sentences is a real but smaller effect.** On the 20 hand-labelled tickets the baseline had more
  unsupported sentences in 7 tickets and SupportOps in none (exact sign test p of about 0.016). On all test drafts the
  verifier's rates overlap (21% against 9% of drafts). The baseline's unsupported sentences are mostly steps that are true
  in the knowledge base but are not in the evidence the model was given, which is the failure the project targets.
- **There is a cost.** SupportOps declined or asked a question on 27% of answerable tickets. On the 20 paired tickets the
  baseline's draft was judged more helpful in 4 and SupportOps's in 1.

**The verifier itself.** On drafts with deliberately planted errors (22 across four types) it caught all 22 with 0 false
alarms on 213 clean factual sentences. On real drafts, 7 of the 9 sentences it flagged were truly unsupported (the other
2 were offers of help). An audit of 25 sentences that both the verifier and the first hand labelling called supported
found none that were unsupported (the 95% upper bound on a miss rate is about 13%). Its recall on real drafts could not
be measured more precisely than that.

## What didn't work

- **Hybrid retrieval.** Combining BM25 with embeddings was worse than embeddings alone on this corpus, and no weight in
  a sweep beat dense-only. With 18 documents, the keyword signal adds noise.
- **A retrieval-score threshold for abstaining.** Scores for answerable and unanswerable questions overlapped too much:
  a threshold that refused 60% of unanswerable tickets also refused 20% of answerable ones. The decision now rests on the
  drafting model, with a lenient floor tested and removed.
- **Giving past tickets to the drafting model.** Retrieval of similar tickets worked (the top match had the right
  intent in 45 of 46 dev tickets), but 5 of 34 drafts then contained a sentence the policy does not support, against 0 of
  35 without them. Past tickets are shown to the agent as context and kept out of the prompt.
- **My first hand labels.** They were more lenient than the rubric (true-in-the-knowledge-base counted as supported). I
  adjudicated 9 disputed sentences after seeing the verifier's output. Both the original and the adjudicated numbers
  are in `results/`, and the audit trail is in `results/label_adjudication.md`.

## Limitations

- **Synthetic data.** The customer questions and past replies come from the Bitext customer-support dataset, which is
  synthetic and templated. Test questions are paraphrases from the same generator as the past tickets, so real traffic
  would be harder.
- **The knowledge base is small and written for this project.** The 18 policy documents were drafted with AI
  assistance. The intent-to-document mapping is the retrieval ground truth.
- **Small samples.** The hand-labelled comparison covers 20 tickets, and only tickets that both systems answered. That
  leaves out tickets where SupportOps refused, which are probably where the baseline did worst. The labelling sheets were
  only partly blind.
- **Labels adjusted after seeing results.** See above; both versions are reported.
- **A fairly weak baseline.** It does not separate how much of the gain comes from retrieval, from the prompt, or from
  verification. An ablation (dense retrieval with the plain prompt) is future work.
- **An LLM checks an LLM.** A different model does the checking, but both can share blind spots, and planted errors are
  easier than real ones.
- **Known data quirk.** A few questions in the original dataset mention account tiers such as "Premium" or "Basic" as
  plain text. The policy documents define no tiers, so these are sometimes refused or answered with a question
  (3 of 46 dev tickets).
- **Free-tier models.** Drafts and checks use Google's free Gemini tier, which has request limits and may use inputs to
  improve Google products. Only synthetic data is sent. Model names change, so every result row records the model used.
- Abstain questions come from only four intents (newsletter, cancellation fee, switching accounts, reviews).

## Run it

Python 3.12 or newer. From the project root:

```bash
pip install -r requirements.txt
cp .env.example .env            # then put your Gemini API key and model name in .env
python scripts/prepare_all.py   # download, split, clean, load the data, then verify it
```

`prepare_all.py` ends with `DATA UNCHANGED` when the rebuilt data is byte-identical to the data behind the results
(file hashes in `results/data_manifest.json`; the dataset version is in `results/data_source.json`).

Start the two servers in two terminals:

```bash
python -m uvicorn api:app --reload --app-dir src      # API: http://127.0.0.1:8000/docs
python -m streamlit run ui/streamlit_app.py           # review screen: http://localhost:8501
```

Run the tests (91; they use fake models, so they need no API key and run in seconds):

```bash
python -m pytest tests -q
```

The tests also run on every push (GitHub Actions, `.github/workflows/tests.yml`).

### `.env`

```
GEMINI_API_KEY=your-key-here
GEMINI_MODEL=model-used-for-drafting
VERIFIER_MODEL=model-used-for-checking
DRAFTER_MIN_INTERVAL=4.5      # seconds between calls: 60 / requests per minute, plus a margin
VERIFIER_MIN_INTERVAL=4.5
```

The key stays out of Git (`.env` is ignored). Every model call is cached on disk (`data/llm_cache.db`), so re-running an
experiment costs no quota.

## API

| Endpoint | Purpose |
|---|---|
| `POST /tickets`, `GET /tickets`, `GET /tickets/{id}` | create, list (filter by status) and read tickets |
| `POST /tickets/{id}/draft` | retrieve, draft and verify; stores the result and moves the ticket to review |
| `GET /tickets/{id}/draft` | the latest draft with its evidence and sentence labels |
| `GET /tickets/{id}/similar` | similar resolved tickets, for context |
| `POST /tickets/{id}/resolve` | `accepted`, `edited` or `rejected`, with the final text and a similarity score |
| `GET /tickets/{id}/resolution`, `GET /health` | the resolution; liveness |

Errors are explicit: 404 for unknown tickets, 409 for resolving twice, 422 for invalid input, 502 when the model fails.
Application data (tickets, drafts, resolutions) lives in `data/app.db`; the reference data that scripts rebuild lives in
`data/supportops.db`, so rebuilding never erases agent activity.

## Repository layout

```
src/        retrieval, drafting, verification, pipeline, API, databases
ui/         Streamlit review screen and its API client
scripts/    data pipeline (download, split, clean, load, manifest), evaluation and analysis scripts
tests/      91 pytest tests (fake models, no network)
data/docs/  the 18 policy documents and the intent-to-document mapping
results/    measurements, labels, the data manifest and the adjudication trail
docs/       the requirements specification (SRS)
```

## Evaluation scripts

| Script | What it does |
|---|---|
| `scripts/rerun_metrics.py` | retrieval and drafting measurements on the frozen data |
| `scripts/past_tickets_experiment.py` | the past-tickets-in-the-prompt experiment |
| `scripts/plant_errors.py`, `scripts/evaluate_verifier.py` | planted-error test of the verifier |
| `scripts/final_evaluation.py` | baseline against SupportOps on the test split (run once), plus blind labelling sheets |
| `scripts/final_eval_labels.py`, `scripts/adjudicate_labels.py` | hand labels against the verifier; adjudication with an audit trail |

## Data and licence notes

The customer questions come from the Bitext customer-support dataset on Hugging Face; check its licence terms before
reusing or redistributing any data derived from it. The data itself is not stored in this repository.