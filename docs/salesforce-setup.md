# Salesforce data, through n8n (read-only)

The hub gets each alum's Salesforce record from one n8n workflow: **Salesforce record of one alum (read-only)**. It is the only
way in. The hub has no Salesforce sign-in of its own.

```
collector-web ──(webhook: Salesforce ID, RE ID)──► n8n ──(fixed GET queries)──► Salesforce
              ◄──────────── one answer ───────────
```

- **Fixed.** Every person gets the same queries: one to find the account, then 15 sent at the same time and joined into one
  answer (about a second). Only the two IDs change, and the workflow checks that they
  look like IDs before using them.
- **Claude makes no requests.** The call is ordinary code (`collectors/web/salesforce.py`). Claude only reads the saved answer
  afterwards. The webhook's key is given to collector-web alone, not to the container Claude runs in.
- **Read-only.** Both Salesforce nodes are GET. A test on the saved copy (`n8n/salesforce-record.json`) fails if one is not.
  Never add a Salesforce create, update or delete node to this workflow.
- **Nothing kept in n8n.** Execution data is not saved, so donor records do not stay in its log.

## Setting it up

| What | Where |
|---|---|
| Salesforce sign-in | n8n credential `Salesforce account - Kamal` |
| Webhook key | n8n credential `Donor Hub webhook key` (header `X-Donor-Hub-Key`) |
| The same key for the hub | `SALESFORCE_WEBHOOK_SECRET` in `~/.config/donor-hub/lookups.env` on the server, or `~/.config/donor-hub/local.env` on the laptop |

To change the key: `openssl rand -hex 32`, put it in both places, then start the hub again.

The Salesforce credential belongs to an administrator, so Salesforce itself would allow changes; what prevents them is that the
workflow only has GET nodes. Limit who can edit it. A read-only Salesforce user in that credential would close the gap, with
nothing to change in the hub.

## Sending corrections to the database team

Salesforce is never changed from here. When a researcher presses **Review and send**, the hub posts the list to a second n8n
workflow, **Salesforce update request to the database team** (`n8n/database-update.json`), which emails it.operations@iitbacr.com and
so opens a ticket. It uses the same webhook key and Kamal's Outlook credential; mail sent from it.operations itself would be ignored
by the ticketing system. The address is fixed in the node *Write the email*. A request with `"test": true` goes to Kamal only.

Listed: jobs and background details the researcher corrected, rejected as wrong, or kept from another source when Salesforce lacks
them. Never listed: pay, stakes, net worth, or duplicates. If Salesforce still says the old thing at the next research, the
fact carries a note of what was decided last time.

## Changing what is read

Add the field, or a new line for a new object, in the node *List the queries*, then use it in `collectors/web/salesforce.py`. Download the workflow over
`n8n/salesforce-record.json` and run `pytest collectors/web/tests`.

## Using it from another workflow

Add an **Execute Workflow** node that calls this workflow with `id` (a Salesforce ID or an RE ID). Leave `view` out for the full
record, or set it to `dossier` for the `crm_*` fields the HNI Dossier skill uses. It needs no key or Salesforce credential of its own.

**Moving the HNI Dossier skill from Raiser's Edge** (not done yet). The skill calls the workflow *HNI Dossier – Tool Runner
(webhook)*, so that is the only place to change; the skill's script and key stay the same:

1. In that workflow open the node `get_re_profile` and choose the workflow *Salesforce record of one alum (read-only)*.
2. Set `id` to `{{ String($json.body.args.id) }}` and `view` to `dossier`. Publish.
3. If the connector version is used too, make the same change in *HNI Dossier – Claude Tools (MCP)*.
4. To go back, choose *HNI Dossier – Tool: get_re_profile* again.

What differs from Raiser's Edge: no profile photo (the skill already falls back to LinkedIn); notes moved from Raiser's Edge
say "date unknown"; old prospects and actions are not in Salesforce; amounts of foreign gifts are rupees on the day, with the
original beside them. Pledges and opportunities carry their own `currency`. Doubtful exchange rates are listed in `crm_giving_notes`.

## When it goes wrong

Research pauses at Salesforce and its box gives the reason. A failed or cut-off query is never reported as "nothing found".

| It says | Do this |
|---|---|
| Not active in n8n | Publish the workflow |
| n8n refused the hub's key | The two copies of the key differ |
| `INVALID_FIELD` or `INVALID_TYPE` | A field was renamed or hidden in Salesforce. Correct the query it names |
| Workflow failed (HTTP 500) | Tried again by itself twice. Then check the Salesforce credential in n8n |

## What is read, and how

| In the hub | From Salesforce |
|---|---|
| Who it is | Matched on Salesforce ID, then RE ID (`Alumni_ID_Number`, `Non_Alumni_Id`). Never on name. A match by RE ID saves the Salesforce ID |
| Person | Location (city, state, country), batch and batch leaders, chapter, account owner, interests, affiliations, family's profession |
| Education, employment | Person Education, Person Employment |
| Giving | Paid gifts at their rupee value on the day, by cause; the latest 40. Salesforce's own totals convert at another rate, so the hub adds up the gifts itself |
| Pledges | Promised, paid, written off, outstanding ("unknown" where Salesforce has no paid amount) |
| Opportunities | Stage, amount, close date, next step. None is normal: old RE prospects were not moved |
| Conversations | Staff notes, meetings, calls, emails. Tasks that say nothing beyond their title are only counted |
| Also | Awards, event registrations, chapter roles, soft credits, donors from the same batch and hostel |

- **Notes moved from Raiser's Edge lost their dates.** They show as "date unknown", never with the day they were moved.
- **Exchange rates are stored as dollars per rupee** (0.0138, not 72), also beside gifts already recorded in rupees. A foreign gift
  whose rate is 1 or more, or with no rupee value, is left out of the total, and the record says so.
- **Not read:** phone, email, PAN and street address. They are also removed from notes, though a street address written
  inside a note cannot be recognised reliably.
