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
| `next(buttons…)` can click the *hidden* duplicate button | only visible + enabled buttons are clicked |
| "Just a moment…" interstitial / captcha ignored | waits for Cloudflare and clicks the Turnstile checkbox (verifies instantly) |
| Entry success guessed from `#raffle-leave` alone | polls for the Leave button, solves captcha, then re-checks the server after a reload |
| One browser crash kills the whole run | driver is rebuilt automatically and the cookie re-injected |

## Hosting it online for free

### Option 1 — GitHub Actions (no card, no server) · `.github/workflows/raffle-bot.yml`
- Free: unlimited minutes on a **public** repo (2 000 min/month on private).
- Runs **headful** Chromium on Xvfb (`DISPLAY=:99`) every 30 min + on demand
  (Actions tab → "Run workflow").
- While a run is live, the *noVNC stream* step prints a URL — open it in any
  browser to **watch the real Chrome window** work.
- Cookie: repo secret `SCRAPTF_COOKIE` (Settings → Secrets and variables →
  Actions; the value is hidden from public repo viewers). Run logs are kept
  as artifacts.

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
| `SCRAPTF_COOKIE` | `--cookie` | `cookie.txt` next to the script (gitignored) | `scraptf` login cookie value |
| `RAFFLE_PROFILE_DIR` | `--profile-dir` | `~/.raffle-joiner-profile` | Chrome profile (caches `cf_clearance` between runs) |
| `CHROME_PATH` | `--chrome-path` | auto-detect | Chrome/Chromium binary |
| `HEADLESS` | `--headless` | off | headless mode |
| — | `--max-cycles N` | 0 (forever) | exit after N scan cycles |
| — | `--limit N` | 0 (all) | cap raffles entered per cycle |
| — | `--min-wait` / `--max-wait` | 45 / 120 s | random pause between scans |
| — | `--dry-run` | off | list unentered raffles without joining |

## The cookie: expiry & secrecy

**Where it lives:** the `SCRAPTF_COOKIE` GitHub repo secret (for Actions)
and/or `cookie.txt` next to the script (gitignored — never pushed). It is
*not* in any committed file or in the git history, so the public repo reveals
nothing. Even if it leaked, it's only a scrap.tf session for one game
account: no email, no payments, it dies after ~a month, and logging in again
replaces it.

**When it expires (~monthly):** scrap.tf drops you into a guest view
("Login to see more raffles!", no Enter buttons). The bot detects this
(missing `.nav-username`), logs `SCRAPTF_COOKIE looks EXPIRED` and skips
joining instead of fumbling through raffles. Fix — no code changes:

1. Log in to scrap.tf → DevTools → Application → Cookies → copy `scraptf`.
2. GitHub: repo → Settings → Secrets and variables → Actions → update
   `SCRAPTF_COOKIE` (or `gh secret set SCRAPTF_COOKIE --body <value>`).
3. Local: paste the new value into `cookie.txt`.
4. The next scheduled run picks it up automatically.

## Notes
- The profile dir caches Cloudflare's `cf_clearance`, so repeat runs on the
  same host skip most challenges. Ephemeral hosts (Docker) re-earn it each
  run — headful passes in seconds, headless needs the UA override (built in).
- `cookies.json`, `main.py`, `post.py`, `raffle-joiner-selenium.py` in this
  folder are copies of the originals, kept for reference.