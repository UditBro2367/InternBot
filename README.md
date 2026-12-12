# Paid ML / Data Science / Data Analytics Internship Telegram Bot

Automatically checks every 10 minutes for **paid** internships in **Machine Learning**, **Data Science**, and **Data Analytics** that are either:
- **Hybrid** in **Noida / Ghaziabad / Delhi NCR**
- **Work From Home (Remote)**

Highlights matching skills from your stack (**Python, SQL, TensorFlow, Deep Learning, Docker, Git, Data Structures**) and sends deduplicated alerts to Telegram.

## Repository Structure
- `bot.py` — Fetches listings, applies paid/location/role filters, scores skill matches, and sends Telegram alerts.
- `requirements.txt` — Python dependencies (`requests`).
- `seen_jobs.json` — Stores hashes of previously sent alerts so you never receive duplicates.
- `.github/workflows/tracker.yml` — GitHub Actions workflow scheduled every 10 minutes (`*/10 * * * *`).

## Setup Instructions
1. **Create a Telegram Bot:** Message `@BotFather` on Telegram, run `/newbot`, and save your **Bot Token**.
2. **Get Your Chat ID:** Message `@userinfobot` on Telegram to copy your numeric **Chat ID**, then open your new bot and send `/start`.
3. **Upload to a Public GitHub Repository:** Extract this ZIP and push all files (including the hidden `.github/workflows/tracker.yml` folder) to a **public** GitHub repo (public repos get unlimited free Actions minutes).
4. **Add GitHub Secrets:** In your repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
5. **Test Immediately:** Go to the **Actions** tab in your repo, select **Internship Telegram Tracker**, and click **Run workflow**.
