# Executive Programs

A generic, content-free executive-programs engine. The kernel (track schema,
six-session calendar, 5x20 rubric, faculty modes and prompts, Markdown export,
JSON backup/restore) holds structure only. All track material lives in YAML
domain packs read at run time under `track.v1`.

## Run

```sh
pip install -c constraints.txt -r requirements.txt
export PLATFORM_TOKEN=...        # required
export STORAGE_PATH=./data
python -c "from app.migrations import upgrade_head; upgrade_head()"
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The console is served at `/`; `/health` is fail-closed on the disk, database
and migration head; `/metrics` publishes request count and latency.

## Domain packs

`app/factory/standards/domain_packs/executive_programs/coo.v1.yaml` and
`ceo.v1.yaml` are 16-week, nine-hours-a-week tracks. Add a track by dropping
another `track.v1` YAML document in that directory; no code changes.

## Capabilities

Every declared capability has `POST /v1/<id>`, `GET /v1/<id>` and
`GET /v1/<id>/<record_id>`. The route authenticates the tenant, validates the
payload against the capability's own model, calls the handler, and persists
only when the handler did not refuse. Handlers never write to the store.

## Single-file tool

`app/factory/standards/skills/single_file_tool.md` is the skill contract;
`python -m app.factory.build.single_file_tool --spec spec.json --data data.yaml
--out out.html` generates a phone-ready HTML tool, and
`lint_single_file_tool` returns one finding per broken gate.

## Tests

```sh
python -m pytest tests -m "not pilot"   # code phase
python -m pytest tests -m pilot         # booted product
python scripts/acceptance.py --self-check
```
