# SerialTraders Buckshots: complete AWS deployment guide

This records the deployment completed on **11 November 2026**, from creating
the server to the successful HTTPS checks. It also explains how to connect the
Android app and maintain the server afterward.

Commands marked **PC** run in your computer's terminal. Commands marked **AWS**
run after SSH login, where the prompt starts with `ubuntu@ip-172-31-39-160`.
Run each step in order and stop if a command fails. Installation steps are for
a new server; they are not the steps for updating an existing deployment.

## 1. What we deployed

```text
                    AWS EC2: Ubuntu + Docker
Deriv candles --> worker --> Python indicator engine --> SQLite database
                                                           |
                                                       FastAPI
                                                           |
                                                  Caddy HTTPS proxy
                                                   /              \
                                    Admin dashboard                Android app
                                    Password required              Read-only API

Deriv public live ticks --------------------------------------> Android prices
```

- **EC2** is the always-on computer replacing your PC as the backend host.
- **Docker `app`** serves the FastAPI API and admin website on port 8001.
- **Docker `worker`** downloads closed candles and runs the indicator engine.
- **SQLite** stores candles, signals and metadata in a shared Docker volume.
- **Caddy**, installed on the EC2 host, handles HTTPS and the admin password.
- **DuckDNS** points `serialbucks.duckdns.org` at the EC2 public IP.
- The Android app reads signals from AWS and obtains market quotes separately
  from Deriv's public tick stream. It does not run the Python indicator.

Closing your PC, closing SSH or disconnecting the phone does not stop these
AWS services. Stopping EC2 or its Docker worker does stop data collection.

## 2. Deployment details we used

| Item | Recorded value |
|---|---|
| Instance name | `SerialTraders_buckshots` |
| Instance ID | `i-0971fec6f1737b16d` |
| AWS region / availability zone | `us-east-1` / `us-east-1d` |
| Selected operating system | Ubuntu Server 26.04 LTS, 64-bit x86 |
| Running instance type | `t2.small` |
| SSH username | `ubuntu` |
| Public IPv4 at deployment | `34.207.77.103` |
| Private IPv4 | `172.31.39.160` |
| Security group | `launch-wizard-1` |
| Local EC2 login-key filename | `jk.pem` |
| GitHub repository | `jacksonjkk/SerialTraders_Buckshots` |
| Repository folder on AWS | `/home/ubuntu/SerialTraders_Buckshots` |
| Public HTTPS address | `https://serialbucks.duckdns.org` |
| Admin username | `admin` |
| Docker version reported | `29.9.3` |
| Docker Compose version reported | `v5.7.1` |

We initially discussed `t3.small`, but the instance you actually launched and
reported was **`t2.small`**. We recommended 20 GiB gp3 storage with encryption;
the final storage size and encryption setting were not confirmed in the
terminal output. Verify those in the EC2 console rather than assuming them.

No private keys, admin password, GitHub token or DuckDNS token belong in this
document or the repository.

## 3. Prepare the project for GitHub

Keep source code, Docker files, web assets, tests, documentation and Android
source/build configuration. Exclude local credentials and generated data:

```text
.env and private credential files
*.pem, *.key, *.keystore, *.jks
signals.db, signals.db-wal, signals.db-shm
ee.txt and generated reports/
Python caches and virtual environments
Android build/, .gradle/, local.properties, APK/AAB files
```

Keep `.env.example` with blank credentials. Keep `.gitignore`, `.dockerignore`
and the Android Gradle wrapper, including its wrapper JAR.

The project was successfully uploaded before the AWS clone. The successful
clone later downloaded approximately **223.95 KiB** of Git objects. The coding
environment itself could not push because it could not resolve GitHub; the
later successful AWS clone confirmed that the repository was available there.

The Android folder is excluded from the backend Docker image. It remains a
separate project in the same GitHub repository.

## 4. Create the EC2 server

In **AWS Console → EC2 → Launch instance**:

1. Set the name to `SerialTraders_buckshots`.
2. Select Ubuntu Server 26.04 LTS and **64-bit x86**.
3. Select the instance size. The completed deployment used `t2.small`.
4. Create/select the EC2 key pair and download its `.pem` file. Your file was
   named `jk.pem`.
5. Use the default VPC/subnet selection and enable a public IPv4 address.
6. Choose suitable EBS storage; our recommendation was 20 GiB gp3, encrypted.
7. Create the security group with the rules below.
8. Launch one instance. Wait for **Running** and all status checks to pass.

Inbound security-group rules:

| Type | Protocol | Port | Source |
|---|---|---:|---|
| SSH | TCP | 22 | **My IP**, your public IPv4 with `/32` |
| HTTP | TCP | 80 | `0.0.0.0/0` |
| HTTPS | TCP | 443 | `0.0.0.0/0` |

**Do not add a public inbound rule for port 8001.** The Compose configuration
publishes that port on the host, but the AWS security group must keep it closed
to the internet. Public requests enter through Caddy on 80/443.

HTTP/HTTPS intentionally allow internet clients. SSH remains restricted to
your IP. If your internet connection changes, update the SSH rule's **My IP**.

The instance, EBS storage and public IPv4 may incur charges. Do not assume
this deployment is free; check the account's billing/credit eligibility and
AWS estimate. See [EC2 setup guidance](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/EC2_GetStarted.html).

## 5. Connect to AWS using SSH

**PC**, from the directory containing `jk.pem`:

```bash
chmod 400 jk.pem
ssh -o ConnectTimeout=15 -i jk.pem ubuntu@34.207.77.103
```

The first SSH connection asks whether you trust the host. Confirm the address
is your EC2 instance and verify its host key if necessary, then accept it. This
adds the host to the PC's known-hosts file. We accepted the first-connection
prompt and reached the Ubuntu shell.

Successful login looks like:

```text
ubuntu@ip-172-31-39-160:~$
```

### The timeout we encountered

Initially, SSH timed out while the instance checks were still initializing.
We waited until the instance reported **2/2 checks passed**, checked the public
IP and SSH source rule, then connected successfully. That sequence does not
prove which single setting caused the earlier timeout.

For another timeout, check:

1. Instance is Running and status checks passed.
2. You are using its current public IPv4.
3. Its attached security group allows TCP 22 from your current public IP.
4. Your local network/VPN permits SSH.
5. Its subnet has an internet-gateway route if the earlier checks are correct.

`Permission denied (publickey)` is a different problem: SSH reached the server,
but the username/key was not accepted. Use `ubuntu` and the EC2 key selected at
launch. [AWS SSH troubleshooting](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/TroubleshootingInstancesConnecting.html)

## 6. Install Docker and Compose

Run these on **AWS**, not on your PC. These follow
[Docker's official Ubuntu repository instructions](https://docs.docker.com/engine/install/ubuntu/).

Install prerequisites and the repository signing key:

```bash
sudo apt update
sudo apt install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
```

Add the Docker repository:

```bash
. /etc/os-release

sudo tee /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
```

Install and start Docker:

```bash
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker --version
sudo docker compose version
```

The versions you reported were Docker **29.9.3** and Compose **v5.7.1**.
New installations can receive newer versions.

## 7. Give AWS read-only access to the GitHub repository

HTTPS cloning first failed because GitHub did not accept the password used.
We switched to a repository-scoped SSH deploy key. This is **different from
`jk.pem`**: the EC2 key lets your PC log into AWS; the deploy key lets AWS read
GitHub. See [GitHub deploy keys](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys).

On **AWS**, generate a new key if it does not already exist:

```bash
ssh-keygen -t ed25519 -C "buckshots-aws" -f ~/.ssh/buckshots_github -N ""
cat ~/.ssh/buckshots_github.pub
```

Do not overwrite the existing key when repeating this guide. To reuse it,
skip generation and display its `.pub` file.

In GitHub, open **SerialTraders_Buckshots → Settings → Deploy keys → Add deploy
key**. Give it the title `AWS server`, paste the entire `ssh-ed25519 ...` line,
and leave **Allow write access** unchecked. Save it.

Only the public `.pub` file is copied to GitHub. The private key remains on AWS.

Clone from **AWS**:

```bash
git clone -c core.sshCommand="ssh -i /home/ubuntu/.ssh/buckshots_github -o IdentitiesOnly=yes" git@github.com:jacksonjkk/SerialTraders_Buckshots.git
cd ~/SerialTraders_Buckshots
ls
```

The clone option saves this SSH command in the repository's local Git config,
so later `git pull` commands can reuse the same deploy key.

We initially saw GitHub `Permission denied (publickey)`. After the public key
was correctly added, the clone succeeded and the expected Docker/Python/web/
Android files appeared.

To diagnose another GitHub-key failure:

```bash
ssh -T -i ~/.ssh/buckshots_github -o IdentitiesOnly=yes git@github.com
```

A message saying authentication succeeded but GitHub does not provide shell
access is normal. Check the exact public key and repository permissions if
authentication fails.

## 8. Build and start both Docker services

On **AWS**, in the project folder:

```bash
cd ~/SerialTraders_Buckshots
sudo docker compose up -d --build
```

After the initial build, check:

```bash
sudo docker compose ps
sudo docker compose logs --tail=30 worker
curl -sS http://127.0.0.1:8001/health
```

What you confirmed:

```text
app:    Up
worker: Up (healthy)
Live shadow worker watching: EUR/USD
EUR/USD: M15 731 bars, 1 signals, stage CHOCH
```

The local health response was:

```json
{"ok":true,"mode":"shadow","engine_version":"buckshots-smc-v6.4-shadow"}
```

The worker defaults to EUR/USD when the database/watchlist is empty. Its
configured sleep interval is 60 seconds **after** a refresh finishes, so the
total cycle can take longer than one minute.

The worker healthcheck currently checks only that the database exists and has
content. **Healthy does not by itself prove fresh candles**. Use worker logs
and `/api/status` to verify candle timestamps.

Because database files are excluded from Git, cloning did not copy your PC's
database to AWS. The new server fetched its own history. A historical signal
created by that replay is not necessarily a signal generated at deployment time.

## 9. The temporary SSH tunnel we used

Before configuring HTTPS, we opened the AWS dashboard privately through SSH.

On your **PC**, in a second terminal:

```bash
ssh -i jk.pem -N -L 8002:127.0.0.1:8001 ubuntu@34.207.77.103
```

While that command remains running, open on the **PC**:

```text
http://localhost:8002
```

This forwards PC port 8002 to AWS port 8001. It is the AWS dashboard, not the
local PC Docker deployment. The terminal stays blank because `-N` runs the
tunnel without opening a remote shell. It is not stuck.

Ctrl+C closes only the tunnel. It does not stop the AWS containers. After the
public HTTPS setup works, this tunnel is optional and not required by Android.

## 10. Point DuckDNS to AWS

We used the free subdomain **`serialbucks.duckdns.org`**.

1. Sign into [DuckDNS](https://www.duckdns.org/).
2. Add the subdomain `serialbucks` if setting it up for the first time.
3. Set its IPv4 address to `34.207.77.103` and save/update.
4. On AWS, verify it resolves:

```bash
getent ahostsv4 serialbucks.duckdns.org
```

It should resolve to the current EC2 public IP. Correct DNS before trying to
issue the HTTPS certificate if the address is different.

DuckDNS supplies DNS, not hosting or the certificate. EC2 hosts the app and
Caddy supplies HTTPS. [DuckDNS service description](https://www.duckdns.org/about.jsp)

The DNS record was set manually. We did **not** configure an automatic DuckDNS
updater or confirm that an Elastic IP was attached. A normal EC2 stop/start can
change its assigned public IPv4, requiring the DuckDNS record and SSH address
to be updated. A reboot normally retains that address. See
[AWS instance-state details](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-lifecycle.html).

## 11. Install Caddy on AWS

Caddy runs directly on the host, alongside Docker. Install it using
[Caddy's official Ubuntu package instructions](https://caddyserver.com/docs/install#debian-ubuntu-raspbian):

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl gnupg

curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg

curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt | sudo tee /etc/apt/sources.list.d/caddy-stable.list

sudo chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg
sudo apt update
sudo apt install -y caddy
```

Ports 80 and 443 must reach this server. Caddy uses the hostname to obtain and
renew the public certificate and redirects HTTP to HTTPS.
[Automatic HTTPS documentation](https://caddyserver.com/docs/automatic-https)

## 12. Set the admin password and routing policy

Run this section in **one AWS shell session**. Generate the password hash:

```bash
BUCKSHOTS_ADMIN_HASH=$(caddy hash-password)
```

Type the admin password at the prompt. Input is hidden. Remember it; the
username is **`admin`**. The plaintext password is not written into the Caddyfile.
Do not open a different SSH session between generating the variable and using
it below.

Write `/etc/caddy/Caddyfile`:

```bash
sudo tee /etc/caddy/Caddyfile > /dev/null <<EOF
serialbucks.duckdns.org {
    encode gzip

    @mobile {
        method GET
        path /health /api/status /api/signals /api/signals/*
    }

    handle @mobile {
        reverse_proxy 127.0.0.1:8001
    }

    handle {
        basic_auth {
            admin $BUCKSHOTS_ADMIN_HASH
        }
        reverse_proxy 127.0.0.1:8001
    }
}
EOF

unset BUCKSHOTS_ADMIN_HASH
```

This deliberately uses an unquoted heredoc delimiter so the shell inserts the
generated hash. The password itself is not inserted. Do not paste this block
with an empty/unset hash variable.

Validate it; proceed to reload only if validation succeeds:

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable --now caddy
sudo systemctl reload caddy
```

The routing policy is:

| Request | Access |
|---|---|
| `GET /health` | Public |
| `GET /api/status` | Public |
| `GET /api/signals` and signal details | Public |
| Admin page, static UI, charts, docs, sync/replay and other routes | Admin password required |

This is a **password-protected admin dashboard with a public read-only signal
API**. It is not a subscriber login system: anyone knowing the public signal
endpoint can currently read the feed. Paid/private user access requires another
authentication layer.

The protection is supplied by Caddy; FastAPI itself still has no user/admin
authentication. Keeping port 8001 closed publicly prevents bypassing Caddy.
[Caddy Basic Authentication](https://caddyserver.com/docs/caddyfile/directives/basic_auth)

## 13. Verify the completed HTTPS deployment

On **AWS**:

```bash
curl -I https://serialbucks.duckdns.org
curl -sS https://serialbucks.duckdns.org/health
```

Your actual responses were:

```text
HTTP/2 401
server: Caddy
www-authenticate: Basic realm="restricted"
```

```json
{"ok":true,"mode":"shadow","engine_version":"buckshots-smc-v6.4-shadow"}
```

The **401 is expected** for an unauthenticated dashboard request. It confirms
the login challenge is active. The successful HTTPS health response confirms
the hostname/certificate/proxy/backend path worked at the time of that test.
It does not by itself prove every market-data pair is fresh.

To inspect the feed:

```bash
curl -sS https://serialbucks.duckdns.org/api/status
curl -sS 'https://serialbucks.duckdns.org/api/signals?limit=200'
```

Inspect each pair's latest candle timestamp and last replay time. Individual
signals retain their original opened/closed times; a current replay can contain
older entries and exits.

## 14. Use the admin dashboard

From your PC browser, open:

```text
https://serialbucks.duckdns.org
```

Enter username `admin` and the password you created. The SSH tunnel is no
longer required to use this address.

To add more watched pairs:

1. Open **Pairs**.
2. Select the desired pairs and choose **Sync selected**.
3. Wait for the fetch/replay results and resolve any reported failures.
4. On AWS, restart the worker so it reads the saved watchlist:

```bash
cd ~/SerialTraders_Buckshots
sudo docker compose restart worker
sudo docker compose logs --tail=30 worker
```

Look for `Live shadow worker watching: ...` with the desired pairs. The worker
loads its watchlist at startup; changing it in the UI does not update an already
running worker automatically in this version.

The last confirmed worker log in the conversation showed **EUR/USD only**.
Additional AWS pair subscriptions were not subsequently verified.

## 15. Point the Android app at AWS

On the phone, open **Settings → Change server** and enter:

```text
https://serialbucks.duckdns.org
```

The Android app does not need the admin password because its read-only
endpoints are public under the Caddy policy above. It does not need `jk.pem`,
the GitHub deploy key or a Deriv account API key.

With this URL, it can use ordinary Wi-Fi/mobile internet independently of:

- the USB cable and `adb reverse` connection;
- the PC's Docker containers;
- the temporary SSH tunnel on PC port 8002.

The successful public HTTPS backend checks were confirmed. A successful phone
connection to the new AWS URL was instructed but not explicitly confirmed in
the conversation, so test it on the device. If it shows Preview, connect the
server to exit sample-data mode.

The app polls signals while open and streams quotes separately. Background
push notifications are not implemented in this version. The backend's health
response still says `mode: shadow`; removing the word from the mobile UI did not
change its bar-based fill/exit model or place real broker orders.

## 16. Routine server commands

All commands here run on **AWS** in the project folder:

```bash
cd ~/SerialTraders_Buckshots
```

| Task | Command |
|---|---|
| Container status | `sudo docker compose ps` |
| Recent worker output | `sudo docker compose logs --tail=50 worker` |
| Follow worker output | `sudo docker compose logs -f worker` |
| Recent API output | `sudo docker compose logs --tail=50 app` |
| Restart worker | `sudo docker compose restart worker` |
| Restart API | `sudo docker compose restart app` |
| Caddy service status | `sudo systemctl status caddy --no-pager` |
| Caddy recent logs | `sudo journalctl -u caddy -n 50 --no-pager` |
| Host disk space | `df -h` |
| Container resource use | `sudo docker stats --no-stream` |

Ctrl+C exits a following-log command; it does not stop detached containers.
Closing SSH also leaves them running. Docker and Caddy were enabled as system
services, and Compose uses `restart: unless-stopped` for the app and worker.

If you deliberately stop a container, start it again explicitly; do not assume
`unless-stopped` will undo an intentional stop.

## 17. Deploy future code updates

First commit/push your source changes to GitHub from your development machine.
Then on **AWS**:

```bash
cd ~/SerialTraders_Buckshots
git status --short
git pull --ff-only
```

If pulling fails or reports conflicting local changes, resolve those before
continuing. Do not force-reset changes simply to make deployment proceed.

After a successful pull:

```bash
sudo docker compose up -d --build
sudo docker compose ps
sudo docker compose logs --tail=30 worker
curl -sS https://serialbucks.duckdns.org/health
```

The database volume survives ordinary rebuilds/recreations. The Caddyfile is
on the host outside the Git repository, so pulling code does not overwrite it.
Refresh the browser after web updates. Android source changes require a new
APK build/install; updating AWS does not replace the installed Android binary.

## 18. Database persistence and backups

Inside both containers, the database is `/data/signals.db`. The named Compose
volume is `signals_data`; Docker prefixes its actual name with the Compose
project name. Inspect it instead of assuming the prefix:

```bash
sudo docker volume ls
```

**Do not use `docker compose down -v` for routine maintenance.** The `-v` option
removes the project's volumes and can delete your database.

The following is a recommended backup procedure, **not something we already
ran during deployment**. SQLite's backup API creates a consistent copy while
the worker may be writing:

```bash
cd ~/SerialTraders_Buckshots
sudo docker compose exec -T app python - <<'PY'
from pathlib import Path
from datetime import datetime, timezone
import sqlite3

folder = Path('/data/backups')
folder.mkdir(exist_ok=True)
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
target = folder / f'signals-{stamp}.db'
source = sqlite3.connect('file:/data/signals.db?mode=ro', uri=True)
backup = sqlite3.connect(target)
try:
    source.backup(backup)
finally:
    backup.close()
    source.close()
print(target)
PY
```

Use the printed filename to copy it out of the container, then download or
store it off the instance:

```bash
mkdir -p ~/buckshots-backups
sudo docker compose cp app:/data/backups/signals-TIMESTAMP.db ~/buckshots-backups/
```

Replace `TIMESTAMP` with the actual filename. Keeping a backup in the same EBS
volume is not protection against losing that whole volume. EBS snapshots or
off-instance backups should be configured separately. They were not configured
or verified in this conversation.

Check EBS **Delete on termination** before terminating the EC2 instance if you
intend to retain its disk. Storage retention and backups are separate controls.
[AWS volume-retention guidance](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/preserving-volumes-on-termination.html)

## 19. Troubleshooting after deployment

| Symptom | Check / action |
|---|---|
| SSH times out | Current public IP, Running/status checks, SSH My IP rule, local network, subnet routing. |
| AWS SSH public-key error | `ubuntu`, correct `jk.pem`, permissions `400`, launch key pair. |
| GitHub public-key error | Correct `buckshots_github.pub` added to this repository's deploy keys; test `ssh -T`. |
| Tunnel terminal is blank | Expected with `-N`; keep it open while using `localhost:8002`. |
| HTTPS dashboard returns 401 | Expected before providing admin credentials. |
| Public `/health` returns 401 | Public route matcher may be missing; inspect the Caddyfile. |
| 502 Bad Gateway | Caddy is reachable but cannot reach the API. Check `docker compose ps`, app logs and local port-8001 `/health`. |
| Certificate/DNS error | Correct DuckDNS IP, public ports 80/443, Caddy logs; do not disable certificate verification in the app. |
| Health passes but no new signals | Inspect candle timestamps, watched pairs, engine stage and rejection reasons; health is not a trading signal. |
| Only EUR/USD updates | Sync other pairs, then restart the worker and verify its startup watchlist. |
| Android works only over USB | Replace its `127.0.0.1`/PC server setting with `https://serialbucks.duckdns.org`. |
| Android shows sample cards | Exit Preview by connecting the AWS server. |
| Quote says delayed/unavailable | Check phone internet and Deriv stream; a quote stream and backend signal feed are separate connections. |
| Site fails after EC2 stop/start | Recheck public IP and update DuckDNS; verify services restarted. |

## 20. What is completed and what remains

**Confirmed completed:**

- EC2 running with passing checks and successful SSH access.
- Docker/Compose installation and successful repository clone with deploy key.
- API and worker containers running; EUR/USD candles/signals fetched.
- Temporary private dashboard tunnel working.
- DuckDNS hostname, Caddy HTTPS and admin password challenge working.
- Public HTTPS `/health` returned the expected backend JSON.

**Configured or explained, but not fully confirmed on the phone/server:**

- Android switching to the AWS HTTPS URL and successfully loading its feed.
- Additional AWS watched pairs beyond EUR/USD.
- Final EBS storage size/encryption and retention settings.

**Not part of the completed deployment:**

- Subscriber authentication, payments and per-user permissions.
- Android background push notifications.
- Automatic DuckDNS IP updates or a verified static Elastic IP assignment.
- Scheduled off-instance database backups, alerting or high availability.
- Guaranteed full history recovery after long downtime or measured Pine/Python
  signal parity. Cloud hosting does not by itself establish indicator accuracy.

The working public endpoint is **https://serialbucks.duckdns.org**. The
dashboard uses the `admin` login; read-only mobile endpoints are public in this
first deployment.
