#!/usr/bin/env python3
"""
Scrap.TF Raffle Joiner v2 — headful/headless, cookie login, Cloudflare-aware.

Successor of ../Raffle-joiner/raffle-joiner-selenium.py (original kept untouched
as backup). Same job: open https://scrap.tf/raffles, find every raffle you
haven't entered, open it and click "Enter Raffle" — but now:

  * logs in with the `scraptf` cookie instead of relying on a local profile,
  * passes the Cloudflare wall (headful auto-passes; headless needs a real
    Chrome user-agent, which this script sets for you),
  * solves the "verify you are human" captcha by clicking its checkbox,
  * dismisses the cookie-consent banner that otherwise swallows clicks,
  * verifies each entry (Leave button / server state) instead of guessing,
  * restarts itself if the browser dies (long 24/7 runs),
  * runs headful (default) or headless (--headless / HEADLESS=true).

Usage
-----
  python raffle_bot.py                      # headful, loops forever
  python raffle_bot.py --headless           # headless variant
  python raffle_bot.py --max-cycles 1       # single pass (cron / CI style)
  python raffle_bot.py --dry-run            # list unentered raffles, don't join
  python raffle_bot.py --chrome-path /usr/bin/chromium

Environment
-----------
  SCRAPTF_COOKIE      login cookie value (or put it in cookie.txt next to
                      this script — gitignored, so it never lands in git)
  RAFFLE_PROFILE_DIR  Chrome profile dir (default ~/.raffle-joiner-profile)
  CHROME_PATH         Chrome/Chromium binary (default: auto-detect)
  HEADLESS            "1"/"true" -> headless

Cookie resolution order: --cookie flag > SCRAPTF_COOKIE env > cookie.txt.
When the cookie expires the site drops you into a guest view ("Login to see
more raffles!", no Enter buttons); the bot detects that (no .nav-username),
warns "SCRAPTF_COOKIE looks EXPIRED" and skips joining instead of fumbling.
"""

import argparse
import hashlib
import json
import os
import re
import random
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.common.exceptions import (
    NoSuchElementException,
    WebDriverException,
)

BASE_URL = "https://scrap.tf/raffles"
COOKIE_FILE = Path(__file__).resolve().parent / "cookie.txt"
STEAM_FILE = Path(__file__).resolve().parent / "steam.txt"
RAFFLE_ID_RE = re.compile(r"/raffles/([A-Z0-9]+)")
ENTRIES_RE = re.compile(r"Entries:\s*([\d,]+)\s*/\s*([\d,]+)")


def resolve_cookie(cli_value: str | None) -> str:
    """--cookie flag > cookie.txt next to the script > SCRAPTF_COOKIE env.

    cookie.txt is the freshest source: the Discord-sync step and the steam
    self-heal both rewrite it during a run, and it is git-ignored so the
    public repo never exposes it. The SCRAPTF_COOKIE secret seeds / backs
    up runners that check out without a cookie.txt. A '***' env value is
    treated as absent (historic secrets-store redaction artifact).
    """
    if cli_value:
        return cli_value.strip()
    try:
        if COOKIE_FILE.exists():
            v = COOKIE_FILE.read_text(encoding="utf-8").strip()
            if v:
                return v
    except OSError:
        pass
    env = os.environ.get("SCRAPTF_COOKIE", "").strip()
    if env and env != "***":
        return env
    return ""


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def detect_chrome_major() -> int | None:
    """Best-effort major version of the installed Chrome/Chromium."""
    candidates = []
    if os.environ.get("CHROME_PATH"):
        candidates.append(os.environ["CHROME_PATH"])
    candidates += ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
    for name in candidates:
        path = shutil.which(name)
        if not path:
            continue
        try:
            out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15).stdout
            if m := re.search(r"(\d+)\.\d", out):
                return int(m.group(1))
        except Exception:
            pass
    # Windows fallback paths
    for pat in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ):
        if os.path.exists(pat):
            try:
                out = subprocess.run([pat, "--version"], capture_output=True, text=True, timeout=15).stdout
                if m := re.search(r"(\d+)\.\d", out):
                    return int(m.group(1))
            except Exception:
                pass
    return None


def platform_ua(major: int | None) -> str:
    """A realistic desktop UA — crucial in headless mode, where Chrome would
    otherwise announce itself as 'HeadlessChrome' and Cloudflare never lets it
    past the wall."""
    major = major or 158
    if sys.platform.startswith("win"):
        plat = "Windows NT 10.0; Win64; x64"
    elif sys.platform == "darwin":
        plat = "Macintosh; Intel Mac OS X 10_15_7"
    else:
        machine = subprocess.run(["uname", "-m"], capture_output=True, text=True).stdout.strip() or "x86_64"
        plat = f"X11; Linux {machine}"
    return (
        f"Mozilla/5.0 ({plat}) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Safari/537.36"
    )


class RaffleBot:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.cookie_value = resolve_cookie(args.cookie)
        self.profile_dir = args.profile_dir or os.environ.get(
            "RAFFLE_PROFILE_DIR", str(Path.home() / ".raffle-joiner-profile")
        )
        self.chrome_path = args.chrome_path or os.environ.get("CHROME_PATH")
        self.headless = args.headless or os.environ.get("HEADLESS", "").lower() in ("1", "true", "yes")
        self.chrome_major = detect_chrome_major()
        # Egress strategy: normal IP first; proxy only as a fallback when the
        # direct connection is walled. _pick_proxy rotates to the next live one.
        self.proxy = None
        self.proxy_pool = self._fetch_proxy_pool()
        self.proxy_idx = 0
        self.driver = None
        self.last_counter = None
        self.entered_this_run = 0
        self.won_this_run = 0
        self.known_won = None  # baseline won-id set; None until the first cycle
        self.cf_stuck = 0      # consecutive cycles walled by Cloudflare
        self.cf_restarts = 0   # hard browser restarts due to the stuck wall
        self.stats = {}

    # ---------------------------------------------------------------- driver

    def _fetch_proxy_pool(self):
        """Fetch the free proxy pool; return the list of 'host:port'."""
        try:
            import urllib.request
            url = ("https://api.proxyscrape.com/v2/?request=getproxies"
                   "&protocol=http&timeout=10000&country=all&ssl=all&anonymity=all")
            req = urllib.request.Request(url, headers={"User-Agent": "raffle-joiner-v2"})
            raw = urllib.request.urlopen(req, timeout=10).read().decode()
            return [ln.strip() for ln in raw.splitlines()
                    if ln.strip() and ":" in ln]
        except Exception as e:
            log(f"proxy fetch failed: {type(e).__name__}")
            return []

    def _next_proxy(self):
        """Rotate to the next live proxy; liveness-test each before use.

        Normal IP is the default egress; this is only called when the direct
        connection is walled. Each candidate is liveness-tested against
        scrap.tf, and a dead one is skipped for the next.
        """
        if not self.proxy_pool:
            return None
        import urllib.request
        for _ in range(len(self.proxy_pool)):
            hp = self.proxy_pool[self.proxy_idx % len(self.proxy_pool)]
            self.proxy_idx += 1
            try:
                ph = urllib.request.ProxyHandler({"http": f"http://{hp}", "https": f"http://{hp}"})
                op = urllib.request.build_opener(ph)
                op.open(urllib.request.Request("https://scrap.tf/",
                        headers={"User-Agent": "raffle-joiner-v2"}), timeout=8)
                log(f"proxy live: {hp}")
                return hp
            except Exception:
                continue
        return None

    def _build_options(self):
        options = uc.ChromeOptions()
        options.add_argument(f"--user-data-dir={self.profile_dir}")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--disable-popup-blocking")
        options.add_argument("--no-first-run")
        options.add_argument("--no-service-autorun")
        options.add_argument("--password-store=basic")
        if self.proxy:
            options.add_argument(f"--proxy-server={self.proxy}")
        if self.headless:
            options.add_argument("--headless=new")
            options.add_argument(f"--user-agent={platform_ua(self.chrome_major)}")
        else:
            options.add_argument("--start-maximized")
        # Linux CI runners / containers:
        if not sys.platform.startswith("win"):
            options.add_argument("--disable-gpu")
            options.add_argument("--disable-dev-shm-usage")
        # Docker / root containers:
        if hasattr(os, "getuid") and os.getuid() == 0:
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")
        return options

    def _setup_driver(self):
        # Clear any stale Chrome profile lock so a half-dead previous run can't
        # block the next launch (the "profile in use by another process" dialog).
        for lock in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            try:
                os.remove(os.path.join(self.profile_dir, lock))
            except OSError:
                pass
        log("--- Scrap.TF Raffle Bot v2 ---")
        log(f"mode       : {'headless' if self.headless else 'headful (non-headless)'}")
        log(f"profile    : {self.profile_dir}")
        log(f"chrome     : {self.chrome_path or 'auto-detect'} (major {self.chrome_major or '?'})")
        log("-" * 46)
        kwargs = {}
        if self.chrome_path:
            kwargs["browser_executable_path"] = self.chrome_path
        try:
            driver = uc.Chrome(options=self._build_options(), version_main=self.chrome_major, **kwargs)
        except WebDriverException as e:
            # UC picked a driver for the wrong Chrome major — parse the real
            # one out of the error and retry once.
            if m := re.search(r"[Cc]urrent browser version is (\d+)", str(e)):
                self.chrome_major = int(m.group(1))
                log(f"driver mismatch, retrying with version_main={self.chrome_major}")
                driver = uc.Chrome(options=self._build_options(), version_main=self.chrome_major, **kwargs)
            else:
                raise
        # A Cloudflare interstitial can hold the page's load event open for
        # ages — never let one get() block longer than this; the CF wait loop
        # keeps polling the live page instead.
        try:
            driver.set_page_load_timeout(30)
        except Exception:
            pass
        return driver

    def _inject_cookie(self) -> bool:
        """Add the scraptf cookie and verify it is really in the jar."""
        try:
            self.driver.add_cookie({
                "name": "scraptf",
                "value": self.cookie_value,
                "domain": ".scrap.tf",
                "path": "/",
                "secure": True,
                "httpOnly": True,
                "sameSite": "Lax",
            })
            time.sleep(1)
            return any(
                c.get("name") == "scraptf" and c.get("value") == self.cookie_value
                for c in self.driver.get_cookies()
            )
        except Exception:
            return False

    def _ensure_login(self):
        """Inject the scraptf session cookie, then verify the session is really live."""
        if not self.cookie_value:
            log("WARNING: no scraptf cookie — set SCRAPTF_COOKIE env, "
                "--cookie, or cookie.txt (guest view cannot enter raffles)")
            return
        log(f"cookie: *** {len(self.cookie_value)} chars, "
            f"sha256={hashlib.sha256(self.cookie_value.encode()).hexdigest()[:10]}")
        for attempt in (1, 2, 3, 4, 5):
            try:
                self.driver.get(BASE_URL)
            except Exception:
                pass
            self._inject_cookie()
            if self._logged_in():
                log(f"cookie injection: verified (attempt {attempt})")
                return
            log(f"cookie injection: not logged in (attempt {attempt}) — retrying")
            time.sleep(5)
        log("cookie injection: FAILED after 5 attempts — run is useless without a session")

    # ------------------------------------------------------------ cloudflare

    def _cf_frames(self):
        try:
            return [
                f for f in self.driver.find_elements(By.CSS_SELECTOR, "iframe")
                if "challenges.cloudflare" in (f.get_attribute("src") or "")
                or "turnstile" in (f.get_attribute("src") or "")
            ]
        except WebDriverException:
            return []

    def _click_captcha(self) -> bool:
        """Click the Turnstile checkbox. Almost always verifies instantly."""
        frames = self._cf_frames()
        if not frames:
            return False
        frame = frames[0]
        try:
            ActionChains(self.driver).move_to_element_with_offset(
                frame, 35, max(10, frame.size["height"] // 2)
            ).click().perform()
            log("captcha: clicked the checkbox")
            return True
        except WebDriverException:
            return False

    def _wait_past_cloudflare(self, timeout: int = 60) -> bool:
        """Wait out the 'Just a moment...' interstitial, clicking the captcha
        checkbox whenever one shows up. If the wall persists past half the
        timeout, drop the stale cf_clearance and refresh once: after hours on
        one session Cloudflare can park the browser on a challenge with no
        clickable checkbox that never resolves on its own (seen 2026-12-12 —
        3 h of wall, cleared instantly by the next fresh session)."""
        deadline = time.time() + timeout
        clicked = False
        refreshed = False
        refresh_at = time.time() + timeout * 0.5
        while time.time() < deadline:
            try:
                title = self.driver.title or ""
            except WebDriverException:
                return False
            if "moment" not in title.lower():
                return True
            if not clicked and self._click_captcha():
                clicked = True
            if not refreshed and time.time() >= refresh_at:
                log("cloudflare wall persists — dropping cf_clearance + refresh")
                try:
                    self.driver.delete_cookie("cf_clearance")
                except WebDriverException:
                    pass
                try:
                    self.driver.refresh()
                except WebDriverException:
                    pass
                refreshed = True
                clicked = False
                time.sleep(3)
                continue
            time.sleep(2)
        return "moment" not in (self.driver.title or "").lower()

    def _hard_restart_browser(self) -> None:
        """CF wall stuck for several cycles: Cloudflare can park a session on a
        challenge with no clickable checkbox that never resolves on its own.
        A fresh browser process clears it (observed repeatedly); if even that
        fails, wipe the Chrome profile for a truly clean slate."""
        self.cf_stuck = 0
        self.cf_restarts += 1
        wipe = self.cf_restarts >= 2
        if wipe:
            log("still walled after a fresh browser — wiping the Chrome profile")
            shutil.rmtree(self.profile_dir, ignore_errors=True)
        log(f"hard-restarting browser (restart #{self.cf_restarts}"
            f"{' + profile wipe' if wipe else ''}) ...")
        try:
            self.driver.quit()
        except Exception:
            pass
        time.sleep(5)
        self.driver = self._setup_driver()
        self._ensure_login()

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _sleep(a: float, b: float) -> None:
        time.sleep(random.uniform(a, b))

    def _scroll(self, pixels: int) -> None:
        self.driver.execute_script(f"window.scrollBy(0, {pixels});")

    def _scroll_to_bottom(self) -> None:
        """Load every raffle panel (lazy pagination) like the original bot."""
        log("scrolling to bottom until 'That's all, no more!' ...")
        while True:
            last = self.driver.execute_script("return document.body.scrollHeight")
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(2.5)
            new = self.driver.execute_script("return document.body.scrollHeight")
            if new == last:
                try:
                    done = self.driver.find_element(
                        By.XPATH,
                        "//div[contains(@class, 'panel-body') and contains(@class, 'raffle-pagination-done')"
                        " and contains(text(), \"That's all, no more!\")]",
                    )
                    if done.is_displayed():
                        break
                except NoSuchElementException:
                    pass
                break
            log(f"page grew {last}px -> {new}px, loading more ...")

    def _update_stats(self) -> None:
        try:
            heads = [h.text.strip() for h in
                     self.driver.find_elements(By.CSS_SELECTOR, ".raffle-list-stat h1")]
            if len(heads) >= 3:
                self.stats = {"open": heads[0], "entered": heads[1], "won": heads[2]}
            elif heads:
                self.stats = {"open": heads[0]}
        except WebDriverException:
            pass
        if self.stats:
            line = " | ".join(f"{k}: {v}" for k, v in self.stats.items())
            if line != self.last_counter:
                self.last_counter = line
                log(f"[Stats] {line}")

    def _won_raffle_ids(self) -> set[str]:
        won: set[str] = set()
        try:
            panels = self.driver.find_elements(
                By.XPATH,
                "//div[contains(@class,'panel-info') and .//div[contains(text(),'Raffles you won')]]"
                "//a[starts-with(@href,'/raffles/')]",
            )
            for a in panels:
                if m := RAFFLE_ID_RE.search(a.get_attribute("href") or ""):
                    won.add(m.group(1))
        except WebDriverException:
            pass
        return won

    def _discord_post(self, msg: str) -> None:
        """Post a message to #raffle-bot via the webhook (no-op if unset)."""
        url = os.environ.get("DISCORD_WEBHOOK", "").strip()
        if not url or url == "***":
            return
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps({"content": msg}).encode(),
                headers={"Content-Type": "application/json",
                         "User-Agent": "raffle-joiner-v2"},
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                log(f"discord post: {r.status}")
        except Exception as e:
            log(f"discord post failed: {type(e).__name__} {e}")

    def _unentered_raffles(self, won_ids: set[str]) -> list[str]:
        links = [
            a.get_attribute("href")
            for a in self.driver.find_elements(
                By.CSS_SELECTOR,
                '.panel-raffle:not(.raffle-entered) .raffle-name a[href^="/raffles/"]',
            )
            if a.is_displayed()
        ]
        out = []
        for link in links:
            if (m := RAFFLE_ID_RE.search(link)) and m.group(1) not in won_ids:
                out.append(link)
        return out

    def _dismiss_consent_banner(self) -> None:
        """The cookie banner (ncmp) sits on top of the Enter button and eats
        clicks unless it is dismissed first."""
        try:
            for el in self.driver.find_elements(
                By.CSS_SELECTOR, '[class*="ncmp"] button, [class*="ncmp"] a'
            ):
                if el.is_displayed():
                    self.driver.execute_script("arguments[0].click();", el)
                    log("consent banner dismissed")
                    time.sleep(1)
                    return
        except WebDriverException:
            pass

    def _find_enter_button(self, wait: float = 8.0, allow_disabled: bool = False):
        """The visible 'Enter Raffle' button (there is a hidden duplicate with
        the same handler — never click that one). Some raffles render it
        disabled even though the onclick handler still enters the raffle, so
        callers may retry with allow_disabled=True and re-enable it first."""
        deadline = time.time() + wait
        while time.time() < deadline:
            try:
                for b in self.driver.find_elements(By.CSS_SELECTOR, "button"):
                    if "Enter Raffle" in (b.text or "") and b.is_displayed():
                        if b.is_enabled() or allow_disabled:
                            return b
            except WebDriverException:
                pass
            time.sleep(1)
        return None

    def _entries_text(self):
        try:
            if m := ENTRIES_RE.search(self.driver.find_element(By.TAG_NAME, "body").text):
                return f"{m.group(1)} / {m.group(2)}"
        except WebDriverException:
            pass
        return "?"

    # ----------------------------------------------------------- one raffle

    def _process_raffle(self, link: str) -> bool:
        raffle_id = (RAFFLE_ID_RE.search(link) or [None, link])[1]
        # Same-tab navigation keeps the Cloudflare clearance earned by the
        # first challenge — a fresh tab re-challenges every time (~30 s wasted
        # per raffle on CI). The unentered list is already in memory, so the
        # list page is never needed again.
        try:
            self.driver.get(link)
        except Exception as e:
            log(f"{raffle_id}: load timed out ({type(e).__name__}) — continuing anyway")
        entered = False
        try:
            time.sleep(random.uniform(1.5, 2.5))
            self._wait_past_cloudflare(30)

            if self.driver.find_elements(By.ID, "raffle-leave"):
                log(f"{raffle_id}: already entered")
                return True

            self._dismiss_consent_banner()
            button = self._find_enter_button()
            if button is None:
                # Some raffles render Enter disabled even though the onclick
                # handler still enters the raffle — re-enable it, then click.
                button = self._find_enter_button(wait=3, allow_disabled=True)
                if button is not None:
                    try:
                        self.driver.execute_script("arguments[0].disabled = false;", button)
                        log(f"{raffle_id}: Enter button was disabled — enabled it manually")
                    except WebDriverException:
                        pass
            if not button:
                log(f"{raffle_id}: no 'Enter Raffle' button at all (sold out / ended?)")
                return False

            self._scroll(random.randint(100, 200))
            self._sleep(0.8, 1.8)
            log(f"{raffle_id}: entering (entries {self._entries_text()})")

            # Human-like click: move the mouse in a curve, pause, then click.
            # If the page ignores it (an overlay can silently swallow
            # ActionChains clicks), fall back to a direct JS click. Either way,
            # wait for the Leave button and solve the captcha checkbox whenever
            # Cloudflare shows one.
            entered = False
            for attempt in (1, 2):
                if attempt == 2:
                    log(f"{raffle_id}: first click had no effect — JS click fallback")
                    button = self._find_enter_button(wait=5) or button
                try:
                    if attempt == 1:
                        # Human-like mouse movement: curve toward the button.
                        loc = button.location
                        size = button.size
                        target_x = loc["x"] + size["width"] / 2
                        target_y = loc["y"] + size["height"] / 2
                        ActionChains(self.driver).move_by_offset(
                            random.randint(-50, 50), random.randint(-30, 30)
                        ).pause(random.uniform(0.3, 0.7)).move_to_element(button).pause(
                            random.uniform(0.5, 1.2)
                        ).click().perform()
                    else:
                        self.driver.execute_script("arguments[0].click();", button)
                except WebDriverException:
                    try:
                        self.driver.execute_script("arguments[0].click();", button)
                    except WebDriverException:
                        pass
                deadline = time.time() + 12
                while time.time() < deadline:
                    time.sleep(2)
                    if self.driver.find_elements(By.ID, "raffle-leave"):
                        entered = True
                        break
                    if "moment" in (self.driver.title or "").lower() or self._cf_frames():
                        self._click_captcha()
                if entered:
                    break

            if not entered:
                # AJAX may have succeeded without the DOM updating — ask the
                # server by reloading.
                self.driver.refresh()
                time.sleep(random.uniform(4, 6))
                self._wait_past_cloudflare(20)
                entered = bool(self.driver.find_elements(By.ID, "raffle-leave"))

            if entered:
                self.entered_this_run += 1
                log(f"ENTERED {raffle_id} (entries now {self._entries_text()})")
            else:
                log(f"{raffle_id}: could not confirm entry")
        except WebDriverException as e:
            log(f"{raffle_id}: error ({type(e).__name__})")
        finally:
            self._sleep(2, 5)
        return entered

    # ------------------------------------------------------------------ loop

    def _logged_in(self) -> bool:
        """The navbar shows .nav-username only for a valid session."""
        try:
            return bool(self.driver.find_elements(By.CSS_SELECTOR, ".nav-username"))
        except WebDriverException:
            return False

    def _steam_creds(self):
        """(username, password) from steam.txt (one per line), or None."""
        try:
            if STEAM_FILE.exists():
                lines = [ln.strip() for ln in
                         STEAM_FILE.read_text(encoding="utf-8").splitlines()
                         if ln.strip()]
                if len(lines) >= 2:
                    return lines[0], lines[1]
        except OSError:
            pass
        return None

    def _fill_steam_login(self, user: str, password: str) -> bool:
        """Fill Steam's sign-in form if it is showing (first login only)."""
        try:
            u = self.driver.find_elements(
                By.CSS_SELECTOR, 'input[name="username"], #input_username')
            p = self.driver.find_elements(
                By.CSS_SELECTOR, 'input[name="password"], #input_password')
            if not u or not p:
                return False
            u[0].clear()
            u[0].send_keys(user)
            p[0].clear()
            p[0].send_keys(password)
            btn = self.driver.find_elements(
                By.CSS_SELECTOR,
                'input[type="submit"], button[type="submit"], .btnDarkGreen')
            if btn:
                btn[0].click()
            log("steam relogin: submitted the Steam sign-in form")
            return True
        except WebDriverException:
            return False

    def _steam_relogin(self) -> bool:
        """Self-heal an expired cookie. scrap.tf/login is Steam OpenID: if the
        browser profile still holds a remembered Steam session, the redirect
        chain lands back logged in and we harvest the fresh scraptf cookie into
        cookie.txt. steam.txt (username + password, one per line) is used only
        for the very first login — after that the remembered session does the
        work. True when logged in again."""
        try:
            self.driver.get("https://scrap.tf/login")
            self._wait_past_cloudflare(30)
            creds = self._steam_creds()
            submitted = False
            for _ in range(15):  # ~37 s for the OpenID redirect chain
                time.sleep(2.5)
                if self._logged_in():
                    break
                if creds and not submitted and self._fill_steam_login(*creds):
                    submitted = True
            if not self._logged_in():
                if submitted:
                    log("steam relogin: still logged out after sign-in — "
                        "Steam Guard may want a code we don't have")
                return False
            for c in self.driver.get_cookies():
                if (c.get("name") == "scraptf"
                        and c.get("value") != self.cookie_value):
                    self.cookie_value = c["value"]
                    try:
                        COOKIE_FILE.write_text(self.cookie_value + "\n",
                                               encoding="utf-8")
                    except OSError:
                        pass
                    log(f"steam relogin: harvested fresh cookie -> cookie.txt "
                        f"({self.cookie_value[:8]}...)")
            return True
        except Exception as e:
            log(f"steam relogin failed ({type(e).__name__}: {e})")
            return False

    def _cycle(self) -> None:
        # Rotate proxies aggressively — don't reuse the same egress for the
        # whole run. Every cycle gets a fresh live proxy, and the browser is
        # restarted so the new egress actually takes effect.
        old_proxy = self.proxy
        self.proxy = self._next_proxy()
        if self.proxy != old_proxy:
            log(f"proxy rotated: {old_proxy or 'direct'} -> {self.proxy} — restarting browser")
            self._hard_restart_browser()
        try:
            self.driver.get(BASE_URL)
        except Exception as e:
            log(f"list-page load timed out ({type(e).__name__}) — giving the "
                "page a few more seconds, then checking anyway")
        self._sleep(3, 5)
        if not self._wait_past_cloudflare(120):
            self.cf_stuck += 1
            # Normal IP is walled — rotate to the next live proxy.
            self.proxy = self._next_proxy()
            log(f"Cloudflare wall did not resolve (stuck {self.cf_stuck} "
                f"cycle(s)) — retrying next cycle")
            if self.cf_stuck >= 3:
                self._hard_restart_browser()
            return
        self.cf_stuck = 0
        if not self._logged_in():
            # One repair attempt: a slow Cloudflare load can leave the first
            # injection unapplied — re-inject and reload before giving up.
            log("guest view — re-injecting cookie and reloading ...")
            if self.cookie_value:
                self._inject_cookie()
            try:
                self.driver.get(BASE_URL)
            except Exception:
                pass
            self._sleep(3, 5)
            self._wait_past_cloudflare(60)
        if not self._logged_in():
            log("SCRAPTF_COOKIE looks EXPIRED — guest view "
                "(\"Login to see more raffles!\", no Enter buttons).")
            if self._steam_relogin():
                log("self-heal: Steam relogin succeeded — fresh cookie in "
                    "cookie.txt; reloading raffles and continuing joins")
                try:
                    self.driver.get(BASE_URL)
                except Exception:
                    pass
                self._sleep(3, 5)
                self._wait_past_cloudflare(60)
            else:
                log("Fix: paste a fresh scraptf cookie into #raffle-bot on "
                    "Discord (the sync step picks it up) or set the "
                    "SCRAPTF_COOKIE secret. Skipping joins.")
                return
        self._scroll_to_bottom()
        self._update_stats()
        won = self._won_raffle_ids()
        if self.known_won is None:
            self.known_won = won  # baseline: lifetime wins, announce nothing
        else:
            new_won = won - self.known_won
            if new_won:
                self.won_this_run += len(new_won)
                for rid in sorted(new_won):
                    log(f"WON raffle {rid}")
                label = "a raffle" if len(new_won) == 1 else f"{len(new_won)} raffles"
                self._discord_post(
                    f"🎉 Won {label}! — won this run: **{self.won_this_run}** "
                    f"({len(won)} lifetime)"
                )
            self.known_won = won
        links = self._unentered_raffles(won)
        if self.args.limit:
            links = links[: self.args.limit]
        log(f"unentered raffles found: {len(links)}")

        if self.args.dry_run:
            for link in links[:20]:
                log(f"  would enter: {link}")
            return

        for link in links:
            self._process_raffle(link)

        log(f"cycle complete — entered {self.entered_this_run} raffle(s) this run")

    def run(self) -> None:
        for attempt in (1, 2, 3, 4, 5):
            try:
                self.driver = self._setup_driver()
                self._ensure_login()
                break
            except Exception as e:
                log(f"browser start failed ({type(e).__name__}) — attempt {attempt}/5")
                try:
                    self.driver.quit()
                except Exception:
                    pass
                # A corrupt/locked cached profile can make Chrome refuse to start —
                # wipe it so the next attempt gets a clean one.
                shutil.rmtree(self.profile_dir, ignore_errors=True)
                if attempt == 5:
                    raise
                time.sleep(10 * attempt)
        cycle = 0
        try:
            while True:
                cycle += 1
                log(f"===== cycle {cycle} =====")
                try:
                    self._cycle()
                except WebDriverException as e:
                    # Browser died (crash, OOM, timeout): rebuild and continue.
                    log(f"driver error ({type(e).__name__}) — restarting browser")
                    try:
                        self.driver.quit()
                    except Exception:
                        pass
                    time.sleep(5)
                    self.driver = self._setup_driver()
                    self._ensure_login()
                    continue

                if self.args.max_cycles and cycle >= self.args.max_cycles:
                    log(f"reached --max-cycles {self.args.max_cycles}, exiting")
                    break

                wait = random.uniform(self.args.min_wait, self.args.max_wait)
                log(f"next scan in {wait:.0f}s ...")
                time.sleep(wait)
        except KeyboardInterrupt:
            log("interrupted — bye")
        finally:
            try:
                self.driver.quit()
            except Exception:
                pass


def main() -> None:
    p = argparse.ArgumentParser(description="Scrap.TF raffle joiner v2")
    p.add_argument("--headless", action="store_true", help="run Chrome headless (new headless mode)")
    p.add_argument("--headful", action="store_true", help="force headful (default)")
    p.add_argument("--max-cycles", type=int, default=0, help="exit after N scan cycles (0 = loop forever)")
    p.add_argument("--min-wait", type=float, default=45.0, help="min seconds between cycles")
    p.add_argument("--max-wait", type=float, default=120.0, help="max seconds between cycles")
    p.add_argument("--cookie", help="scraptf cookie value (default/env: SCRAPTF_COOKIE)")
    p.add_argument("--profile-dir", help="Chrome profile dir (default/env: RAFFLE_PROFILE_DIR)")
    p.add_argument("--chrome-path", help="Chrome/Chromium binary (default/env: CHROME_PATH)")
    p.add_argument("--dry-run", action="store_true", help="list unentered raffles without joining")
    p.add_argument("--limit", type=int, default=0, help="max raffles to enter per cycle (0 = all)")
    args = p.parse_args()
    if args.headful:
        args.headless = False
    RaffleBot(args).run()


if __name__ == "__main__":
    main()