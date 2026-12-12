# Scrap.TF Raffle Joiner — v2 (hosted / headless-ready)

Rewritten version of [`../Raffle-joiner`](../Raffle-joiner) — the original
folder is untouched as your backup (its files are copied here for reference
too). Same job: open **https://scrap.tf/raffles**, find every raffle you
haven't entered, open it and click **Enter Raffle** — including solving the
Cloudflare captcha by clicking its checkbox.

## Quick start (local)

```bash
pip install -r requirements.txt

python raffle_bot.py                        # headful Chromium, loops forever
python raffle_bot.py --headless             # headless variant
python raffle_bot.py --max-cycles 1 --limit 5   # one pass, 5 raffles
python raffle_bot.py --dry-run              # list what it would enter, join nothing
```

Needs Python 3.10+, Google Chrome (or Chromium) and internet.
`undetected-chromedriver` downloads the matching ChromeDriver by itself.

## What v2 fixes vs. the original

| Problem seen in the original | Fix in v2 |
|---|---|
| Login lives in a local `C:\MyChromeBot` profile | `scraptf` cookie injected at start (env/flag) — works on any host |
| UC grabbed ChromeDriver 159 while Chrome is 158 → session fails | auto-detects the Chrome major, retries with `version_main` |
| Headless Chrome announces `HeadlessChrome` → Cloudflare never passes | headless mode overrides the user-agent → CF clears in seconds |
| Consent banner (`ncmp__banner`) swallows the Enter-button click | banner is dismissed before clicking |
| `next(buttons…)` can click the *hidden* duplicate button | only the visible button is clicked; a disabled one is re-enabled first (its handler still works) |
| "Just a moment…" interstitial / captcha ignored | waits for Cloudflare and clicks the Turnstile checkbox (verifies instantly) |
| Entry success guessed from `#raffle-leave` alone | polls for the Leave button, solves captcha, then re-checks the server after a reload |
| One browser crash kills the whole run | driver is rebuilt automatically and the cookie re-injected |
| Fresh tabs per raffle re-challenge Cloudflare (~30 s wasted each on CI) | each raffle opens in the SAME tab — `cf_clearance` carries over (~14 s/raffle) |

## Hosting it online for free

### Option 1 — GitHub Actions (no card, no server) · `.github/workflows/raffle-bot.yml`
- Free: unlimited minutes on a **public** repo (2 000 min/month on private).
- **Marathon model:** each run loops ~5 h 50 m (`--max-cycles 0`, job timeout
  350) — scanning + joining every 45-120 s — so one dispatch covers ~6 h even
  if nothing else triggers. An off-peak hourly cron (`7,37`) is insurance: it
  cancels + refreshes the live run (`cancel-in-progress`). GitHub's cron is
  cold on new repos (0 fires in 3.5 h of testing) — the marathon + a Hermes
  watchdog on your PC cover the gaps; manual = Actions tab → "Run workflow".
- While a run is live, the *noVNC stream* step prints a URL — open it in any
  browser to **watch the real Chrome window** work.
- Cookie: the `SCRAPTF_COOKIE` Actions secret seeds it; `cookie.txt` (next to
  the script, **git-ignored**) is the freshest source — the Discord-sync step
  and the steam self-heal rewrite it mid-run, and it never enters the public
  repo. Run logs are kept as artifacts; the ~150-raffle backlog took ~36 min.
- **Every run reports to Discord** — see "Discord run reports" below.

### Option 2 — Oracle Cloud "Always Free" VM (best for 24/7 headful) · `deploy/oracle-setup.sh`
- Free forever: up to 4 ARM OCPUs / 24 GB RAM (or 2 AMD micro VMs); one card
  verification at signup.
- On the VM: `bash deploy/oracle-setup.sh <your-repo-url>` → installs Chrome,
  runs the bot **headful 24/7** under systemd on a virtual display and serves
  a noVNC page: `http://<VM-IP>:6080/vnc.html` — watch it click raffles from
  anywhere. (Open TCP 6080 in the OCI security list.)

### Option 3 — Docker hosts for the headless variant · `Dockerfile`
- `docker build -t raffle-bot . && docker run -e SCRAPTF_COOKIE=*** raffle-bot`
- Free homes: **Northflank** Sandbox (always-on, ~$20/mo resources, card),
  **Render** free tier (spins down when idle — better as a cron job:
  `--headless --max-cycles 1`), **Koyeb** free instance (512 MB — tight but
  works with `--no-sandbox`, which the bot adds automatically as root).

### Also fine
- Google Cloud **e2-micro** always-free VM (1 GB RAM → run `--headless`).
- Any cheap VPS: same code, `--headful` or `--headless`.

**Recommendation:** GitHub Actions for zero-maintenance scheduled runs;
Oracle Cloud Always Free if you want the bot always-on *and* a live view of
the headful browser.

## Configuration

| Env var | Flag | Default | Meaning |
|---|---|---|---|
| `SCRAPTF_COOKIE` | `--cookie` | `cookie.txt` next to the script (git-ignored) | `scraptf` login cookie value — cookie.txt wins when present; a `***` env counts as absent |
| `RAFFLE_PROFILE_DIR` | `--profile-dir` | `~/.raffle-joiner-profile` | Chrome profile (caches `cf_clearance` between runs) |
| `CHROME_PATH` | `--chrome-path` | auto-detect | Chrome/Chromium binary |
| `HEADLESS` | `--headless` | off | headless mode |
| — | `--max-cycles N` | 0 (forever) | exit after N scan cycles |
| — | `--limit N` | 0 (all) | cap raffles entered per cycle |
| — | `--min-wait` / `--max-wait` | 45 / 120 s | random pause between scans |
| — | `--dry-run` | off | list unentered raffles without joining |

## The cookie: expiry & secrecy

**Where it lives:** the `scraptf` value is seeded by the `SCRAPTF_COOKIE`
Actions **secret** and written to `cookie.txt` next to the script — **both are
git-ignored**, so this public repo exposes only code. `resolve_cookie` prefers
`cookie.txt` when it exists (it's the freshest copy: the Discord-sync step and
the steam self-heal rewrite it during a run) and falls back to the secret.

**What leaks if the public repo is read:** nothing sensitive — the cookie, the
Discord bot token, and the webhook URL all live in GitHub Actions secrets
(`SCRAPTF_COOKIE`, `DISCORD_TOKEN`, `DISCORD_WEBHOOK`), invisible to visitors.
The cookie itself is one scrap.tf session token: no email, no payments,
~30-day life, replaced whenever you log in again.

**When it expires:** the bot's per-cycle hits keep scrap.tf's session sliding,
so this is rare — it takes long idle or the ~30-day server-side cap. When it
does, scrap.tf drops you into a guest view
("Login to see more raffles!", no Enter buttons). The bot detects this
(missing `.nav-username`), re-injects once, then logs `SCRAPTF_COOKIE looks
EXPIRED` and skips joining instead of fumbling through raffles. Fix — paste a
fresh `scraptf` value into **`#raffle-bot`** on Discord; the run's "Sync cookie
from Discord" step reads it, writes `cookie.txt`, and persists it to the
secret. (Or: DevTools → Application → Cookies → copy `scraptf` → `gh secret
set SCRAPTF_COOKIE`.) The next run picks it up automatically.

**Self-heal (implemented — dormant on GitHub):** `scrap.tf/login` is Steam
OpenID — if the browser profile holds a *remembered* Steam session, the bot
re-authenticates with no password and no 2FA prompt, then harvests a fresh
cookie into the `SCRAPTF_COOKIE` secret; `steam.txt` (username+password) is an
optional first-login seed. **But the runner logs in by injecting the cookie,
which bypasses Steam OpenID — so no remembered session ever exists in its
profile and self-heal stays dormant there.** On GitHub the cookie rides on
sliding renewal + the Discord handoff; self-heal only matters on a persistent
host (Oracle VM) that did a real Steam login once.

## Discord run reports

Every finished (or cancelled/timed-out) run posts to **`#raffle-bot`**:
`Entered: x/x open raffles`, lifetime entries, raffles won, the joins from
that run, and the run URL — plus a ⚠️ line when the cookie looks expired.

**One-time setup (done):**
1. Channel `#raffle-bot` created.
2. A webhook (Channel ⚙️ → Integrations → Webhooks) → its URL is the
   `DISCORD_WEBHOOK` **secret** (a git-ignored `discord.txt` is a fallback).
3. A Discord **bot** ("raffle", client `1581296474732625954`) whose token is
   the `DISCORD_TOKEN` **secret** — the bot *reads* `#raffle-bot` for the
   cookie hand-off. **It must be invited to the server** (OAuth2 → permissions:
   View Channel, Send Messages, Read Message History) before the sync step works.

The post step resolves the URL as: secret → `discord.txt` → live raw-fetch —
so a run that is already running will post once the URL is pushed.

## Notes
- The profile dir caches Cloudflare's `cf_clearance`, so repeat runs on the
  same host skip most challenges. Ephemeral hosts (Docker) re-earn it each
  run — headful passes in seconds, headless needs the UA override (built in).
- `main.py`, `post.py`, `raffle-joiner-selenium.py` (and the old `cookies.json`
  dump) are copies of the originals, kept for reference; the cookie/token files
  are git-ignored, so only the code is public.
- **Verify joins by counters:** the three `.raffle-list-stat h1` panels are
  `open X/Y` (you're entered in X of Y open raffles), lifetime `entered`, and
  `won`. A ~40-line headless probe that injects `cookie.txt` and dumps those
  panels answers "did the entries go up?" in ~45 s. First full backlog pass
  (2026-12-12): 150 unentered → 149 joined + 1 sold out in ~36 min.
- **GitHub Actions quirks:** a step's log only streams after the step
  completes; a job timeout/cancel ends as "cancelled"; `schedule` cron stayed
  cold on this new repo (0 fires across 13+ boundaries) — the marathon run +
  the PC-side watchdog are the engine, cron is insurance. A workflow that
  listens to itself via `workflow_run` can't be `workflow_dispatch`ed (HTTP
  422 "cannot listen to itself") — that's why there's no self-chaining.
- **Secret hygiene:** the runner's `SCRAPTF_COOKIE` env was literally `***`
  for months — not a broken secret store, but the workflow-write path masking
  the secrets expressions to `***` when saving the file (fixed with `sed`; the
  terminal preserves them, the patch/write path did not). Set secrets with
  `gh secret set` via a stdin pipe, and read values past log masking with
  `rev`/`base64`.