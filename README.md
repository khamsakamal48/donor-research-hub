# Donor Research hub: production deployment

The donor research dashboard for the Donor Relations team, behind Microsoft 365 sign-in. This repository holds only what the production
server needs.

| Container | What it does | Memory limit |
|---|---|---|
| `donor-hub-app` | Dashboard, API and rules engine. The only one that reaches the database | 512 MB |
| `donor-hub-agent` | Claude and a private browser for each researcher, using their own sign-ins | 1.5 GB |
| `donor-hub-lookups` | Salesforce (read-only, through n8n), exchange rates, SEC filings | 256 MB |

They run under `sudo podman` beside n8n and use n8n's Postgres. Nginx on the server handles the domain and HTTPS.

**Other guides:** [Microsoft sign-in](docs/entra-setup.md) · [Salesforce](docs/salesforce-setup.md) ·
[Setting up a researcher's logins](docs/logins-guide.md) · [For researchers](docs/researcher-guide.md) ·
[Running it day to day](docs/operations.md)

## Deploy it

Seven steps.

- **Server** commands run over SSH as the `fedora` user, with `sudo` where it is written. Plain `podman` does not show the hub.
- **Laptop** commands run in a copy of this repository on a computer with Docker. The images are built there, because building them needs
  more memory than the server can spare.
- `<ssh host>` is whatever you type after `ssh` to reach the server.
- **No real alumni data until step 7 is done.** Step 5's `check.sh` tests what cannot be tested anywhere else, so do not skip it.

### Step 1. Look at the server, and start the memory log

**Laptop** (only committed code is sent):

```bash
bash deploy/podman/ship.sh <ssh host> files
```

**Server:**

```bash
sudo bash ~/donor-hub/install.sh memory
df -h /var                               # 20 GB or more free
nginx -v                                 # 1.25.1 or newer
sudo podman ps --format '{{.Names}}  {{.Networks}}  {{.Ports}}'
```

You should see: *The memory log is running*. Leave it for a day before step 3 if you can. IT will want to see the server **before** the hub.

The last command should list `n8n-postgres` on the network `n8n-production_n8n-net`. If the names differ, use yours below.

### Step 2. The database

The hub gets its own database and login inside n8n's Postgres. n8n's data is not touched, and Postgres is not restarted.

```bash
PGU=$(sudo podman exec n8n-postgres printenv POSTGRES_USER); PGU=${PGU:-postgres}; echo "$PGU"
sudo podman exec n8n-postgres psql -U "$PGU" -d postgres -c 'show server_version'     # 14 or newer
sudo podman exec n8n-postgres psql -U "$PGU" -d postgres -c '\du' -c '\l'             # hub_app and donor_hub must not be there yet
sudo podman exec -i n8n-postgres psql -U "$PGU" -d postgres -v ON_ERROR_STOP=1 < ~/donor-hub/init.sql
openssl rand -hex 24                                                                  # the hub's database password: keep it for step 4
sudo podman exec -it n8n-postgres psql -U "$PGU" -d postgres -c '\password hub_app'   # paste it twice
```

n8n's own database login is Postgres's administrator, so whoever can use that login, in n8n or on the server, can read the alumni data too.
Keep it to people who may see it.

### Step 3. Send and install the hub

**Laptop** (about 2.4 GB to upload; run it again if the connection drops):

```bash
bash deploy/podman/ship.sh <ssh host>
```

**Server:**

```bash
sudo bash ~/donor-hub/install.sh
sudo bash ~/donor-hub/install.sh postgres-network n8n-production_n8n-net
```

You should see: *Version … is ready*, *Settings made*, *Installed, not started*, *The hub will join …*. Only the dashboard joins that network, not the
research browser.

### Step 4. Microsoft sign-in and the settings

1. Follow `docs/entra-setup.md`. It needs someone who can approve apps in the institute's Microsoft account, and your final domain name.
2. Fill in the settings:

```bash
sudo nano /etc/donor-hub/hub.env         # every CHANGE_ME
sudo nano /etc/donor-hub/lookups.env     # SALESFORCE_WEBHOOK_SECRET (docs/salesforce-setup.md)
```

Write values without quotes. These files hold passwords: do not copy them off the server or into a chat.

### Step 5. Start and check

```bash
sudo bash ~/donor-hub/install.sh start
sudo bash ~/donor-hub/check.sh                # after about a minute
```

`start` tests the settings and the database first and starts nothing if either is wrong. `check.sh` should end with *All good*. Most
failures say what to run next.

To look at the dashboard before the domain exists, run on the **laptop** `ssh -L 8090:127.0.0.1:8090 <ssh host>` and open
http://127.0.0.1:8090. It should ask for Microsoft sign-in. Signing in only works from step 6, at the real address.

### Step 6. Domain, certificate and Nginx

Point the domain at the server first, then on the **server**:

```bash
sudo setsebool -P httpd_can_network_connect 1        # lets Nginx reach the hub. This applies to all of Nginx
sudo dnf install -y certbot python3-certbot-nginx
sudo certbot certonly --nginx -d <domain> --deploy-hook 'systemctl reload nginx'
sudo systemctl enable --now certbot-renew.timer      # renews the certificate by itself
sed 's/hub.example.org/<domain>/g' ~/donor-hub/donor-hub.conf | sudo tee /etc/nginx/conf.d/donor-hub.conf >/dev/null
sudo nginx -t && sudo systemctl reload nginx
sudo firewall-cmd --list-services                    # http and https; never 8090 or 8091
```

If `nginx -t` complains, your other sites are still running as before. Remove `/etc/nginx/conf.d/donor-hub.conf` until it is sorted out,
because Nginx would not start with it after a reboot. If the institute gives you a certificate instead, skip the three certbot lines and
put its paths in the file. A cloud provider's own firewall must allow 443 too.

Then check, from the laptop:

1. `https://<domain>` in a private window asks for Microsoft sign-in and shows no data.
2. You can sign in, and **My logins** does not say the research service is off.

### Step 7. Restart test

This takes everything on the server down for a minute or two, so choose a quiet time.

```bash
sudo reboot
# log in again after 2 minutes
sudo bash ~/donor-hub/check.sh
```

All good, and the other services are back: the server is ready. Real data comes next, then the researcher's logins (`docs/logins-guide.md`).

## Everyday commands

| To | Run on the server |
|---|---|
| Check everything | `sudo bash ~/donor-hub/check.sh` |
| See what the agent is doing | `sudo podman logs --tail 100 -f donor-hub-agent` |
| See why a service won't start | `sudo journalctl -u donor-hub-app -n 50` |
| Restart after changing settings | `sudo bash ~/donor-hub/install.sh start` |
| Stop only the research service | `sudo systemctl stop donor-hub-agent` |
| Stop all of the hub | `sudo systemctl stop donor-hub-app donor-hub-lookups donor-hub-agent` |

A stopped service starts again at the next reboot. If n8n's containers are ever taken down and created again, run
`sudo bash ~/donor-hub/install.sh start` afterwards.

### When to stop the research service

**Stop it if another service on the server slows down, or if `free -m` shows under 200 MB available for 5 minutes.** The dashboard keeps
working. Checks that were running are repeated once you start it again.

### Memory, and asking IT for more

```bash
sudo python3 /usr/local/lib/donor-hub/memory_log.py report --days 7
```

This prints one page and saves it beside the log in `/var/lib/donor-hub/memory/`. It compares the server before the hub, with the hub
idle, and during research. It holds no names and no research, so it can be sent as it is. It says plainly when there was no shortage.

What to expect: in a rehearsal on the laptop (27 Dec 2026) with the server's limits and fictional sites, the research service used all of
its 1.5 GB and up to 0.8 GB of swap, and no program was stopped. The test took 9 minutes, against 6 minutes 38 seconds the same
evening with 4 GB and five checks at once. Real sites may need more. The server had 1.6 GB available before the hub, so expect research to be slow.

The limit of one check at a time counts checks of sources. Reading what was collected is a separate Claude run and can go on beside it.

### After more memory is added

Allow about 1 GB for each check at once, and leave 1 GB of the server free. For a server with 16 GB:

```bash
sudo mkdir -p /etc/containers/systemd/donor-hub-agent.container.d
sudo tee /etc/containers/systemd/donor-hub-agent.container.d/memory.conf >/dev/null <<'EOF'
[Container]
Memory=8g
PodmanArgs=--memory-swap=10g
EOF
sudo sed -i 's/^AGENT_MAX_SESSIONS=.*/AGENT_MAX_SESSIONS=5/' /etc/donor-hub/agent.env
sudo systemctl daemon-reload && sudo systemctl restart donor-hub-agent
sudo bash ~/donor-hub/check.sh                # shows the new limit
```

With 8 GB: `Memory=3g`, `--memory-swap=5g`, and 2 checks. Updates leave these changes alone.

### Updating and going back

1. **Server:** back up the database (below).
2. **Laptop:** commit, then `bash deploy/podman/ship.sh <ssh host>`.
3. **Server:** `sudo bash ~/donor-hub/install.sh`, then `sudo bash ~/donor-hub/install.sh start`, then `sudo bash ~/donor-hub/check.sh`.

Checks that were running are cut off and repeated. Logins and settings stay.

To go back: `sudo bash ~/donor-hub/install.sh rollback <commit>`. Without a commit it lists the versions. Going back does not undo changes the
newer version made to the database tables; if the older version then fails, restore the backup.

Each version takes several GB. Keep the last two: `sudo podman images`, then `sudo podman rmi localhost/donor-hub-agent:<old commit>` and the same
for the other two.

### Backing up the database

```bash
mkdir -p ~/backups && chmod 700 ~/backups
PGU=$(sudo podman exec n8n-postgres printenv POSTGRES_USER)
(umask 077; sudo podman exec n8n-postgres pg_dump -U "${PGU:-postgres}" -Fc donor_hub > ~/backups/donor_hub-$(date +%F).dump)
ls -lh ~/backups                         # today's file, and not 0 bytes
```

The file holds real alumni data once that is loaded: keep it on the server. Automatic backups and a tested restore come before the
researcher starts.

Do **not** add the `donor-hub-profiles` volume to any backup. Whoever holds a copy can act as the researcher on every site. If it is lost,
they sign in once more.

## Data protection (DPDP Act 2023)

Never commit alumni data or passwords: `.gitignore` blocks spreadsheets, data files and `.env` files. The real settings exist only in
`/etc/donor-hub` on the server.
