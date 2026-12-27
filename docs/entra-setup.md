# Microsoft 365 sign-in (Entra ID)

The hub uses two app registrations in the IIT Bombay tenant: one for the API and one for the web app.
Only people given one of the hub's roles can open it.

## 1. API app: "Donor Research Hub API"

1. Entra admin centre → App registrations → New registration. Name it *Donor Research Hub API*, single tenant,
   with no redirect URI.
2. **Expose an API** → set the Application ID URI (the default `api://<client-id>` is fine) → add a scope
   `access_as_user` (admins and users can consent).
3. **App roles** → create four roles (allowed member types: Users/Groups):

   | Display name | Value | Who |
   |---|---|---|
   | Researcher | `Researcher` | Research team: start research, confirm facts, calculate, submit |
   | Head of DR | `HeadDR` | Approves bands and rule changes |
   | Viewer | `Viewer` | Leadership: read only |
   | Admin | `Admin` | Switches a source off; sees whose logins need attention; everything else |

4. Enterprise applications → *Donor Research Hub API* → Properties → **Assignment required = Yes**. Then
   Users and groups → assign people (or an M365 group) to the roles.

## 2. Web app: "Donor Research Hub"

1. New registration, single tenant. Platform **Single-page application**, redirect URI
   `https://<hub domain>/`.
2. API permissions → Add → My APIs → *Donor Research Hub API* → `access_as_user` → grant admin consent.

## 3. Hub settings (`~/.config/donor-hub/hub.env` on the server)

```
ENTRA_TENANT_ID=<tenant id>
ENTRA_CLIENT_ID=<web app client id>
ENTRA_API_AUDIENCE=api://<api app client id>
```

The API checks every request's token: its signature (Microsoft's published keys), tenant, audience, expiry and
role. A token with no hub role gets "Your account has no role in the Donor Research hub".

## Local development

Set `HUB_AUTH_MODE=dev`. Sign-in is skipped and the top bar shows a user switcher (researcher, Head of DR,
viewer, admin) so every role can be tried. Never use dev mode on a reachable server.
