# Unified Donor Research hub

One place, behind Microsoft 365 sign-in, for the whole donor research pipeline:

1. **Sources**: Prominent Alums 2026, Propensity Scoring and offline Excel files put people into the pipeline.
2. **Research**: for each person, every source (Salesforce, Live Alumni, LinkedIn, PitchBook,
   Tracxn, Tofler, Hurun, filings, news and the rest) is checked, most of them by Claude driving a browser in
   parallel. If a source cannot be opened, research pauses before anything is read or calculated, and repeats only that
   source once it is fixed. A person who is simply not on a site does not pause it.
3. **Facts**: Claude reads the collected evidence and proposes facts, each with the sentence it came from. A
   researcher checks only those that can change the net worth, or that Claude was unsure about; the rest are accepted
   automatically and stay correctable. Every correction is kept and taught back to Claude.
4. **Calculation**: a rules engine (code, not Claude) works out net worth, band, liquidity, confidence and gift
   capacity from the confirmed facts, using a versioned ruleset that cites the SOP for each rule. The same facts
   and ruleset always give the same number.
5. **Approval**: the Head of DR approves or returns the result. Rule changes go through a review queue and a new
   ruleset version.

Every result is shown as a graph (sources → facts → each calculation step → net worth → band) where any box can
be clicked to see its formula, its working, the rule behind it and the evidence, and can be questioned.

## Layout

| Folder | What it is |
|---|---|
| `process-sdk/` | `research_process`: the contract between the hub and a research process, the registry and the conformance kit. |
| `processes/hni-networth/` | The current research process as one swappable block: stages, sources, fact keys, routes, bands, the brief, and the adapter to the engine. See `docs/research-process.md`. |
| `engine/` | The rules engine (`donor_engine`) and `rulesets/v*.yaml` used by the HNI process. Pure Python, no I/O. Tests in `engine/tests`. |
| `hub-api/` | FastAPI app: Postgres schemas `raw` / `facts` / `core`, research workflow, Claude extraction, SSO. |
| `hub-web/` | React + React Flow dashboard: three funnel tabs (Pipeline, Net worth research, Banding) plus Methodology. |
| `feeds/` | Feed contract plus `hub-feed` (builds a feed from Prominent Alums / Propensity) and `hub-push`. |
| `hub-mcp/` | MCP server so Claude can do data work in the hub through its API (read, start research, propose facts, add pipeline sources). See `docs/mcp.md`. |
| `collectors/web` | Salesforce (through one fixed n8n workflow, see `docs/salesforce-setup.md`), exchange rates and the SEC filings index. |
| `collectors/agent` | The agent container: Claude Code and a private browser for each researcher, using their own logins. |
| `collectors/browser` | The earlier scripted browser collector. No longer used. |
| `collectors/onprem` | The earlier connector to the campus Raiser's Edge database. Not used by new research (process 1.2 on). |
| `n8n/` | `salesforce-record.json`: the workflow that reads Salesforce. The other two are earlier ones, no longer needed; n8n can also receive the pause alerts (`ALERT_WEBHOOK`). |
| `deploy/` | The hub image, the laptop setup (Docker Compose), the server setup (`podman/`, see `docs/server-podman.md`), nginx config, database init. |
| `docs/` | `entra-setup.md` (sign-in), `salesforce-setup.md` (read-only Salesforce), `operations.md` (laptop and server set-up, running it), `logins-guide.md` (admin), `researcher-guide.md` (one page for researchers), `research-process.md` (changing the process), `mcp.md` (Claude access). |

## Data protection (DPDP Act 2023)

No alumni data is ever committed: `.gitignore` blocks spreadsheets, parquet, JSON (other than config) and briefs.
Feeds travel straight into Postgres; `hub-push` deletes its local copy after a successful push. Raw evidence
files can be purged N months after approval with `select raw.purge_files(N);` (the facts and quotes stay).
Secrets live only in `.env` files.

## Development

```bash
# Python (venv outside OneDrive: OneDrive cannot hold the symlinks a venv needs)
uv venv ~/.venvs/donor-hub && uv pip install --python ~/.venvs/donor-hub -e process-sdk -e engine -e processes/hni-networth -e feeds -e hub-mcp -e "hub-api[dev]"

# A throwaway Postgres
docker run -d --rm --name donorhub-testdb -e POSTGRES_PASSWORD=hub -e POSTGRES_USER=hub_app \
  -e POSTGRES_DB=donor_hub -p 127.0.0.1:55432:5432 --tmpfs /var/lib/postgresql/data postgres:16-alpine

# Tests
~/.venvs/donor-hub/bin/pytest -q engine/tests processes/hni-networth/tests
~/.venvs/donor-hub/bin/pytest -q collectors/web/tests      # against a stand-in for n8n
HUB_TEST_DATABASE_URL=postgresql://hub_app:hub@127.0.0.1:55432/donor_hub ~/.venvs/donor-hub/bin/pytest -q hub-api/tests

# Fictional demo data (refuses to touch a database that already has people)
cd hub-api && HUB_DATABASE_URL=postgresql://hub_app:hub@127.0.0.1:55432/donor_hub ~/.venvs/donor-hub/bin/python scripts/demo_seed.py

# A demo on this laptop that keeps its data (own database, 127.0.0.1 only): seed first, then push the real feeds
bash scripts/demo.sh seed && bash scripts/demo.sh      # http://127.0.0.1:8765

# Web app: build in a copy outside OneDrive (node_modules in OneDrive is extremely slow)
rsync -a --delete --exclude node_modules --exclude dist hub-web/ ~/.cache/donor-hub/web/
(cd ~/.cache/donor-hub/web && npm ci && npm run build)

# Run (dev sign-in: a user switcher replaces Microsoft 365)
cd hub-api && HUB_AUTH_MODE=dev HUB_DATABASE_URL=postgresql://hub_app:hub@127.0.0.1:55432/donor_hub \
  HUB_STATIC_DIR=~/.cache/donor-hub/web/dist ~/.venvs/donor-hub/bin/uvicorn hub.main:app --port 8765
```

The whole setup in containers, with Claude and the browsers: `bash scripts/local.sh build && bash scripts/local.sh`.
Its end-to-end test uses fictional sites and a stand-in for Claude: `~/.venvs/donor-hub/bin/python collectors/agent/tests/e2e.py`.

## Deployment

See `docs/operations.md`: this laptop first, then the server.
