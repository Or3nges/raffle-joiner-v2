"""Verify the bot's joins by the site's own counters (~45 s, headless Chrome).

Injects cookie.txt, loads https://scrap.tf/raffles and prints:
  user   - .nav-username (None = guest view = cookie expired)
  stats  - the three .raffle-list-stat h1 panels: "open X/Y" (entered in X of
           Y open raffles; unentered = Y - X), lifetime entered, won
  page1  - panels/entered on the first list page

Usage: python verify_counters.py
"""
import time
from pathlib import Path

import undetected_chromedriver as uc

COOKIE_FILE = Path(__file__).resolve().parent / "cookie.txt"
PROFILE = Path.home() / ".raffle-joiner-verify-profile"
# Keep in sync with the installed Chrome major (UC pins the matching driver):
CHROME_MAJOR = 158
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")


def main() -> None:
    cookie = COOKIE_FILE.read_text().strip()
    opts = uc.ChromeOptions()
    opts.add_argument("--window-size=1920,1080")
    opts.add_argument(f"--user-data-dir={PROFILE}")
    opts.add_argument("--headless=new")  # new headless + real UA clears Cloudflare
    opts.add_argument(f"--user-agent={UA}")
    d = uc.Chrome(options=opts, version_main=CHROME_MAJOR)
    d.set_page_load_timeout(30)
    try:
        d.get("https://scrap.tf/raffles")
        time.sleep(3)
        d.add_cookie({"name": "scraptf", "value": cookie, "domain": ".scrap.tf",
                      "path": "/", "secure": True, "httpOnly": True,
                      "sameSite": "Lax"})
        d.get("https://scrap.tf/raffles")
        for _ in range(20):
            time.sleep(2)
            if "moment" not in d.title.lower():
                break
        time.sleep(2)
        user = d.execute_script(
            "const e=document.querySelector('.nav-username');"
            "return e?e.textContent.trim():null")
        stats = d.execute_script(
            "return [...document.querySelectorAll('.raffle-list-stat h1')]"
            ".map(e=>e.textContent.trim())")
        page = d.execute_script(
            "const p=[...document.querySelectorAll('.panel-raffle')];"
            "return {panels_on_page: p.length, entered_on_page:"
            " p.filter(x=>x.classList.contains('raffle-entered')).length};")
        print(f"user:  {user}")
        print(f"stats: {stats}")
        print(f"page1: {page}")
        print(f"unentered on page 1: "
              f"{page['panels_on_page'] - page['entered_on_page']}")
    finally:
        d.quit()


if __name__ == "__main__":
    main()