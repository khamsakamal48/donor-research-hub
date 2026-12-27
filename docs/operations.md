# Running the hub day to day

Installing, updating, checking and backing up are in the [README](../README.md).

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
| Everything stays at "Checking sources" | `sudo bash ~/donor-hub/check.sh`, then `sudo podman logs --tail 100 donor-hub-agent`. |
| Sign-in tab says the window has closed | The 30 minutes ended. Press **Sign in** again |
| A site says "Signed in" but is not, or the reverse | Its pages changed. Addresses and hosts are in `collectors/agent/sites.py`, detection in `pages.py` |
| Research pauses at Salesforce | Open its box: the reason is there. `docs/salesforce-setup.md` |
| "Claude could not look" beside a job | The reason is there. A lookup is never repeated by itself: press **Try again**. It has its own table (`core.lookup`) and does not pause research |
| A number looks wrong | Click the box, read its formula and working, follow **Comes from**. Correct the fact, or use **Rule looks wrong** |

## Backups and retention

Back up the `donor_hub` database (see the README). To drop raw evidence files (PDFs,
screenshots) six months after approval while keeping the text, facts and quotes: `select raw.purge_files(6);`
(schedule it monthly).

The `donor-hub-profiles` volume holds everyone's signed-in sessions. Anyone who has a copy can act as them: treat it like a
password store, and keep it out of ordinary backups. If it is lost, everyone signs in once more.

## Keeping the research browser current

Sites distrust an old browser, and it misses security fixes. Once a month, change the date in `CHROME_AS_OF` in
`collectors/agent/Dockerfile`, commit it, and update as usual (see the README).

Saved logins cannot go back to an older browser. If the new version has to be rolled back, researchers may need to sign in again.
