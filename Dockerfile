# Headless container for the Scrap.TF raffle bot.
# Works on any Docker host: Northflank (free Sandbox), Render, Koyeb,
# Fly.io, your own VPS, ...
FROM python:3.11-slim

ENV DEBIAN_FRONTEND=noninteractive

# Google Chrome stable (.deb pulls its own library dependencies)
RUN apt-get update \
    && apt-get install -y --no-install-recommends wget gnupg ca-certificates fonts-liberation \
    && wget -q -O /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb \
    && apt-get install -y /tmp/chrome.deb \
    && rm -rf /var/lib/apt/lists/* /tmp/chrome.deb

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY raffle_bot.py .

# Headless by default (tiny free containers); profile in /tmp is ephemeral —
# mount a volume at /tmp/raffle-profile to keep Cloudflare's cf_clearance.
ENV HEADLESS=true \
    RAFFLE_PROFILE_DIR=/tmp/raffle-profile

# Loops forever by default. For cron-style hosts (Render cron jobs) use:
#   command: ["python", "raffle_bot.py", "--headless", "--max-cycles", "1"]
CMD ["python", "raffle_bot.py", "--headless"]