# Running the hub

| Guide | For |
|---|---|
| This page | Whoever runs the server or the laptop |
| `docs/logins-guide.md` | The admin: setting up a researcher's logins, and what to do when research pauses |
| `docs/researcher-guide.md` | Researchers: one page |

## How it fits together

```
Researcher's browser ──► hub (dashboard, database, rules engine)
                          ├── agent: one container. For each researcher a private browser and their own Claude sign-in
                          └── collector-web: Salesforce (through n8n, read-only), exchange rates and the SEC filings index
```

1. **Start research** puts the person in the hub's queue. The agent container asks the hub for work every few seconds.
2. *Who is this?* Salesforce, Live Alumni and LinkedIn are checked first.
3. *Fan out.* Claude then checks the other sources in parallel, driving the browser itself: it searches, reads,
   chooses the right person and saves the pages as evidence.
4. **The gate.** If any source could not be opened (signed out, blocked, down), research pauses here. Nothing is read
   or calculated. Once fixed, only that source is repeated. "Not found on this site" is an answer and does not pause.
5. Claude reads all the evidence once and proposes facts. Background facts and official exchange rates
   are accepted automatically; the researcher checks the rest and the route. The rules engine calculates.

Claude runs as the official Claude Code, signed in with each researcher's own plan. There is no API key.

## On this laptop (building and pilot)

```bash
bash scripts/local.sh build     # first time, and after a code change
bash scripts/local.sh           # backs up the database, starts everything: http://127.0.0.1:8765
bash scripts/local.sh stop      # data and logins are kept
```

Type `bash` in front: OneDrive does not keep the "executable" mark on files. This uses the same database as
`scripts/demo.sh`; run one or the other, not both. Backups go to `~/.local/share/donor-hub/backups`. The laptop version has no
real sign-in (a user switcher instead), so it stays on this laptop.

Salesforce needs `SALESFORCE_WEBHOOK_SECRET` in `~/.config/donor-hub/local.env` (see `docs/salesforce-setup.md`). Without it,
research pauses at Salesforce. For a trial you can paste what Salesforce shows, or switch it off (as Admin, at the bottom of
**My logins**).

## On the server

Needs: Linux with Docker and Compose, Postgres 14 or newer, nginx, a domain name, and 8 GB of memory or more free for the
agent (about 1 GB for each check running at once). It can be a cloud server; nothing on the campus network is needed.
Sites may challenge a cloud address more often: test each login early. **Do not load real alumni data until step 2 works.**

1. **Database.** As a superuser: `psql -f deploy/db/init.sql`, then `\password hub_app`. The hub creates its tables.
2. **Microsoft sign-in.** Follow `docs/entra-setup.md`. Give people the Researcher, Head of DR, Viewer or Admin role.
3. **Settings.** `cp deploy/.env.example deploy/.env && chmod 600 deploy/.env`, then fill it in. Make each token with
   `openssl rand -hex 32`.
4. **Start.** `docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build`
5. **Domain and nginx.** One domain carries both the dashboard and the sign-in windows.
   - DNS: point it at the server. Certificate: certbot, or the institute's.
   - Copy `deploy/nginx/donor-hub.conf` to `/etc/nginx/sites-enabled/`, set the domain and certificate paths, then
     `nginx -t && systemctl reload nginx`. It forwards `/` to the hub (127.0.0.1:8090) and `/relogin/` to the sign-in
     windows (127.0.0.1:8091), including the WebSocket that carries the screen.
   - Firewall: open 443 (and 80 for the redirect) only. 8090 and 8091 listen on the server itself; there is no VNC port.
   - Set `HUB_PUBLIC_URL=https://<domain>` in `deploy/.env`, so the sign-in cookie is only ever sent over HTTPS.
6. **Check it.** Sign in to the dashboard. **My logins** must not say the research service is off.
7. **Salesforce.** Put the n8n webhook key in `SALESFORCE_WEBHOOK_SECRET` (`docs/salesforce-setup.md`).
8. **Logins.** Set up each researcher with `docs/logins-guide.md`. Laptop logins do not move over; everyone signs in once
   on the server.
9. **Alerts (optional).** Set `ALERT_WEBHOOK` to an address that accepts `{"text", "url", "on"}`, such as an n8n flow that
   posts to Teams. The message has the research number and what is blocked, never a name.

**Updating:** back up the database, get the new code, run step 4 again. Running checks are cut off and repeated; logins stay.

## Refreshing a source

The analytics projects keep running in their own folders. After a refresh there, from a machine on the IIT
Bombay network with this repository and the feeds package installed:

```bash
export HUB_URL=https://<hub> HUB_FEED_TOKEN=<feed token>
hub-feed prominent-alums        # --root <project folder> if it is not in the usual OneDrive place
hub-feed propensity --top 2000  # reads the Propensity project's .env for its database login
hub-push <the folder hub-feed printed>
```

Away from the network, build the Propensity feed from its exported workbook instead (same source, so a later
live refresh replaces it): `hub-feed propensity --from-export <file.xlsx> --as-of 2026-12-01`.

People are matched on RE ID, then LinkedIn URL, never on name. "Check match" marks an ID listed twice by one source,
or two people with the same name and batch whose IDs do not settle whether they are the same person.

`hub-feed check <folder>` validates a feed without sending it. Pushing the same file twice does nothing. People
who drop out of a feed stay in the hub, marked as no longer listed by that source.

Offline Excel or CSV files are uploaded from the **Sources** page. The first file of a new layout asks which
column is which and saves that as a template; later files in that layout load in one click.

You can also ask Claude Code to "refresh the research pipeline": it runs the same two commands.

## When something goes wrong

| What you see | What to do |
|---|---|
| Research says **Paused** | It names the cause. See the table in `docs/logins-guide.md` |
| Everything stays at "Checking sources" | `docker compose … ps`, then `docker compose … logs --tail 100 agent hub` |
| Sign-in tab says the window has closed | The 30 minutes ended. Press **Sign in** again |
| A site says "Signed in" but is not, or the reverse | Its pages changed. Addresses and hosts are in `collectors/agent/sites.py`, detection in `pages.py` |
| Research pauses at Salesforce | Open its box: the reason is there. `docs/salesforce-setup.md` |
| "Claude could not look" beside a job | The reason is there. A lookup is never repeated by itself: press **Try again**. It has its own table (`core.lookup`) and does not pause research |
| A number looks wrong | Click the box, read its formula and working, follow **Comes from**. Correct the fact, or use **Rule looks wrong** |

Run the agent's own test (fictional sites, no real accounts, about 4 minutes):
`~/.venvs/donor-hub/bin/python collectors/agent/tests/e2e.py`

Try the hub with fictional people and a stand-in for Claude: `hub-api/scripts/demo_seed.py`, then `hub-api/scripts/demo_hub.py`.

## Backups and retention

Back up the `donor_hub` database with the server's usual Postgres backups. To drop raw evidence files (PDFs,
screenshots) six months after approval while keeping the text, facts and quotes: `select raw.purge_files(6);`
(schedule it monthly).

The `profiles` volume holds everyone's signed-in sessions. Anyone who has a copy can act as them: treat it like a
password store, and keep it out of ordinary backups. If it is lost, everyone signs in once more.

## Keeping the research browser current

Sites distrust an old browser, and it misses security fixes. Once a month, rebuild the agent with today's Chrome, then start it:

```
docker build --build-arg CHROME_AS_OF=$(date +%F) -t donor-hub-agent:latest -f collectors/agent/Dockerfile collectors
```

Run `collectors/agent/tests/e2e.py` before using it. Back up the `profiles` volume first, with the agent stopped: saved logins cannot go
back to an older browser. Such a backup holds everyone's sign-ins, so keep it private and delete it once the new version works.
