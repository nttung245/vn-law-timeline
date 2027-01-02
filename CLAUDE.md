# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Answers "which provision of Vietnamese law was in force on day X?" by reading documents from vbpl.vn and extracting which provisions each document changes, and from when.

`docs/kien-truc.html` is the full architecture, and much of it (Aurora, the Bedrock and LoRA flows, the agent) is design, not code. What exists is the `vnlaw` package, the `vbpl_daily` DAG, the dbt project and the Terraform for the S3, Glue and Athena data lake. Read that page before adding a component: it records the chosen design, the rejected alternatives and the reasons.

Its roadmap (section `lo-trinh`) sets the order of work. Steps 1 and 2 are in progress side by side: labelling `dev` and fixing the regex baseline, and moving the data flow to AWS (S3, Iceberg tables on Athena, dbt). Step 3 extracts with an LLM called on Bedrock and keeps regex running as a cross-check. Step 4 fine-tunes Qwen3-4B with LoRA; the training happens even if a ready-made model is already good enough, and only deploying the result is conditional.

## Commands

```bash
uv sync
uv run pytest
uv run pytest tests/test_pipeline.py::test_running_a_day_twice_changes_nothing
uv run ruff check . && uv run ruff format --check .

# Extraction quality. Labels are still unreviewed drafts, hence the flag.
uv run vnlaw score regex dev --mistakes --include-unreviewed

# The whole DAG without Airflow. Makes real, slow requests to vbpl.vn.
uv run vnlaw daily --root <scratch dir>

# DAG and dbt check. Airflow is not in the dev environment, only in the image.
docker build -t vnlaw . && docker run --rm -i vnlaw python - < tests/check_dags.py

# Rebuild provision_versions on Athena and run its tests. Needs AWS and VNLAW_BUCKET; CI only runs `dbt parse`.
uv run --group dbt dbt build --project-dir dbt --profiles-dir dbt

terraform fmt -check -recursive infra
terraform -chdir=infra/envs/dev init -backend=false -lockfile=readonly && terraform -chdir=infra/envs/dev validate  # same for infra/bootstrap
```

`uv run --extra lake vnlaw score bedrock dev --model deepseek.v3.2 --include-unreviewed` calls a paid model on Bedrock with the signed-in AWS account; tell the user the cost first. `score claude dev --model claude-haiku-5-5` asks through the local Claude Code and uses the user's plan. Answers are saved in `data/answers` per model and reused until the prompt or the article changes. They vary between identical calls (F1 moved by 0.02 even at temperature 0), so compare prompts over several runs with `--run N`.

Claude's answers are for scoring only. Anthropic's terms do not allow training a model on them, so they must never become labels for `train`.

`score llm` needs `VNLAW_LLM_BASE_URL` and `VNLAW_LLM_MODEL` pointing at an OpenAI-style API (optional `VNLAW_LLM_API_KEY`).

CI does not check F1. After touching `regex_baseline.py`, `refs.py`, `parse.py` or the LLM prompt, compare `score` on `dev` before and after.

`score` reads the parsed JSON in `evals/changes/<set>/docs`, not HTML, so a parser change only shows up after `uv run vnlaw fetch dev` rewrites those files. Pages cached in `data/raw` are re-parsed offline; the rest of the sample is downloaded, so use `--limit` to stay within what is cached.

## Architecture

Two paths share the same parser, extractor and checks:

- **Evaluation** (`cli.py`): `sample` → `fetch` → `draft` → hand labelling → `score`, on files in `evals/changes/{dev,test}`.
- **Daily run** (`daily.py`): `restore`, then the six steps of `pipeline.py` (`find` → `fetch` → `parse` → `extract` → `check` → `reconcile`), then `publish` and `versions`, on files under a data root (`VNLAW_DATA` in the cluster, `data/daily` locally). It always uses the regex extractor; the LLM extractor is reachable only through `score`.

The types that connect everything:

- `Document` (`documents.py`) is a flat list of `Paragraph`s, each carrying the ID of the provision it sits in. `quoted` marks new wording being inserted into another law. Extractors skip or trim quoted text, because an instruction-like phrase inside it is not an instruction of this document.
- **Provision IDs** look like `dieu-15.khoan-7.diem-a`, and a change target is `128/2025/NĐ-CP#dieu-15.khoan-7`. Build each level with `documents.label()`: point "đ" becomes `diem-dd`, while the generic `fold()` would collide it with "d".
- `ChangeEvent` (`changes/schema.py`) is one change. Extractors copy the date *rule* from the text (`same_as_source`, `on_date`, `days_after_issue`) and only `resolve_date()` turns it into a date, so date errors trace to one place.
- `problems()` (`changes/check.py`) is the code-only gate. In the pipeline, an event with any problem goes to `review/` instead of `changes/`.
- `score.py` counts a change as correct only when action, target and date all match.

`regex_baseline.py` depends on nesting: each line leaves a `Context` (target document and provision) that its child lines inherit, since "a) Sửa đổi điểm b" only makes sense under "2. … khoản 2 Điều 7".

**AWS** is touched only by `restore`, `publish` and `versions`, and only when `VNLAW_BUCKET` is set; otherwise these steps skip. In the cluster they sign in through IAM Roles Anywhere with the role in `infra/envs/dev/cluster.tf`, which allows only what these steps need: a step that calls a new AWS API needs that permission added there. `publish` calls `lake.py`, which copies the HTML to S3 and writes `change_events` with a single `MERGE` that also deletes changes a document no longer makes. Rows are keyed by document, extractor, action and target, so results of different extractor versions sit side by side: always filter on `extractor`, or read the dbt view `current_changes`, which takes the version named in that document's `documents` row (the one loaded last). The version is a hash of `regex_baseline.py` and `refs.py`, recorded by `extract`, so even a comment edit there starts a new set of rows. The unit tests fake AWS and do not check the SQL itself, so run a changed query against a temporary table (`Lake.table`, `Lake.documents`) before loading real data.

**dbt** (`dbt/`) turns those two tables into `provision_versions`, one row per provision per date range, with `valid_to` exclusive. The DAG's last step, `versions`, rebuilds it with the data tests but without the unit tests, so run those yourself after changing the SQL. In the image dbt has its own Python 3.12 environment (`VNLAW_DBT`), installed from `uv.lock`. A new table or a renamed model also needs the role in `cluster.tf` to allow deleting it. A change reaches every provision it contains (repealing an article ends its clauses) and every level above it (an amended clause gives its article a new version, without ending it). Each rule has a unit test in `models/unit_tests.yml`; change them together. `changes_contradict` warns instead of failing, because a hit usually means the extractor misread a document. Provincial documents are left out, since their numbers repeat between provinces.

**The cluster's disk is scratch space.** What must survive a deleted cluster is under `pipeline/` in the bucket: `state.json` (which documents were processed) and one archive per day. Without `state.json` a new cluster looks only at yesterday and silently misses the days it was off. `publish` writes it last, and with an S3 condition on the version that `restore` read, so two clusters running at once get a `StateConflict` instead of overwriting each other.

### Pipeline invariants

Each step runs in its own pod and communicates only through files. Rerunning a step or a whole day must give the same result, which relies on:

- `found.json` is fixed once written for a day, and fetched pages are not fetched again;
- `parse`, `extract` and `check` delete their own output and redo it;
- published files and `state.json` (created by the first `find`) change only in `reconcile`, after every found document has an outcome (`LostDocuments` otherwise);
- all writes go through `_write`/`write_text`, which write a temporary file and rename it.

A bad document is recorded under `errors/` and does not stop the batch. `SourceDown` and `SourceChanged` stop the run when the failures look like vbpl.vn itself is down or redesigned.

The DAG file holds only schedule and order, generated from `daily.STEPS`, so steps are added or reordered there. `tests/check_dags.py` compares the two.

### Deployment

Package code must run on Python 3.12 (dev, CI) and 3.13 (the Airflow image).

The cluster is configured in a second repository, [vn-law-timeline-gitops](https://github.com/nttung245/vn-law-timeline-gitops), normally checked out beside this one at `../vn-law-timeline-gitops`. Read its `README.md` before changing anything about how the DAG runs in the cluster.

1. A merge to `main` here that touches the image's inputs pushes `ghcr.io/nttung245/vn-law-timeline:<short sha>`. The cluster does not change yet.
2. Setting `defaultAirflowTag` in the GitOps repo's `apps/airflow/values.yaml` to that sha deploys it. Argo CD applies that repo's `main` automatically, so a merge there is a deployment, and a revert is the rollback.

That same `values.yaml` sets what each step's pod gets: `VNLAW_DATA`, the data volume and the memory limit. A step that needs a new environment variable, secret or more memory needs a pull request in both repos. Cluster changes are made through git, never with `kubectl apply` or `helm install`.

## Rules specific to this project

- **vbpl.vn access** goes through `ingest/vbpl.py`, which enforces robots.txt and the 2-second delay. `/api/` is off limits. Tests use `httpx.MockTransport` or a fake `Site`, never the network.
- **The `test` set is held out.** Tune regex and prompts on `dev` only. `test` is scored once, at the end of step 4, for every candidate together, and nothing is tuned from its mistakes.
- **`train` is for LoRA only** (`vnlaw sample-train`), from fields other than labour; `dev` doubles as its validation set. The daily lake also holds a few `dev` and `test` documents: leave them out when lake data is used to tune the regex or to train. `tests/test_train_set.py` checks the lists.
- **Gold labels are written by hand** from the source text, never pre-filled from extractor output, which would bias the evaluation. `reviewed: yes` records that a person checked the file, so leave that change to the user; `reviewed: ai` means models labelled it independently and agreed. Read `evals/changes/README.md` for the format and labelling conventions before editing a label.
- **Language:** comments, docstrings, CLI output, error messages and docs are in Vietnamese; identifiers, test names and commit messages are in English.
