# Setting up logins with a researcher (for the hub admin)

Each researcher has a private workspace in the agent container: their own browser and their own Claude sign-in.
Research a person starts uses that person's logins only. Workspaces are created the first time someone presses
**Sign in**; there is room for nine.

## First session with a researcher (about 15 minutes)

Have ready: their Claude account (Pro or higher), their LinkedIn, Live Alumni, PitchBook, Tracxn and Tofler logins, and the phone or
mailbox that receives their codes.

1. They open the dashboard on their own computer and go to **My logins**.
2. **They** press **Sign in** and type their own passwords. You should not need to know them.
3. Claude first, then the other five. If Claude's page offers a button to approve access, they press it. If it shows a
   code instead of finishing, close the tab and press **Sign in** again.
4. Finish with **Check all logins now**. All six rows should say **Signed in**.
5. Research one alum they already know, and compare.

Turn on "Remember me" or "Keep me signed in" wherever a site offers it. "Sign in with Google" may refuse to work in
this browser; use the site's own email and password.

## What stops research, and what to do

| The dashboard says | Meaning | What to do |
|---|---|---|
| Needs signing in | That site or Claude signed them out | They press **Sign in**. Research resumes by itself |
| Stopped by a human check | A site wants proof that a person is there (CAPTCHA) | They press **Pass the check** on that source's box and complete it in the window. Research carries on by itself. It is best done straight away: a site may forget it within minutes |
| Security check on a site they sign in to | The same, or a code sent to them | They press **Sign in** and complete it in the window |
| Usage limit reached | Their Claude plan's limit is used up | Nothing. It is tried again every 30 minutes |
| Salesforce | The n8n workflow that reads Salesforce failed; no researcher's login is involved | The reason is in its box. See `docs/salesforce-setup.md` |
| The research service is not running | The agent container is down | On the server: `systemctl --user start donor-hub-agent` |
| A source failed twice | Site down or changed, or the page could not be read | Press **Try again**. If it keeps failing, the page reader may need fixing, or the source can be switched off |

**Switching a source off** (admin only, at the bottom of **My logins**) lets all research go on without it. The result
records that the source was not checked. Switch it on again when it works.

## Rules to know

- Claude's research and the person's own Claude use share one plan limit. Five checks run at once, so a Pro limit
  can run out; measure this in the pilot before planning volumes.
- **LinkedIn does not allow automated access** and may restrict an account that does it. Live Alumni, PitchBook, Tracxn and Tofler
  licences may also forbid automated use or use by more than the named person: get each vendor's answer in writing.
  Go slowly. If LinkedIn shows a warning, switch it off and paste by hand.
- One workspace per person. Do not sign two people in to one, or one person's account in to another's.
- When someone leaves: sign them out of every site from their window, and change shared passwords. Their login files
  stay in the container's `profiles` volume until removed.
