import hashlib
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote_plus
import requests

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
SEEN_FILE = Path("seen_jobs.json")

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; InternshipTrackerBot/1.0)"}

# 1. Role & Internship Filters
ROLE_KEYWORDS = [
    "machine learning",
    "data science",
    "data scientist",
    "data analytics",
    "data analyst",
    "deep learning",
    "ai intern",
    "ml intern",
]
INTERN_SIGNALS = ["intern", "internship", "trainee"]

# 2. Paid-Only Filter
PAID_SIGNALS = [
    "paid", "stipend", "₹", "rs.", "inr", "lpa", "$", "usd",
    "/month", "/hr", "per month", "compensation", "salary"
]
UNPAID_SIGNALS = ["unpaid", "no stipend", "without stipend", "volunteer"]

# 3. Location Rules: (Noida/Ghaziabad/Delhi + Hybrid) OR (Work From Home / Remote)
NCR_CITIES = ["noida", "ghaziabad", "delhi", "new delhi", "ncr"]
HYBRID_SIGNALS = ["hybrid", "work from office", "wfo", "on-site", "onsite"]
WFH_SIGNALS = ["work from home", "wfh", "remote", "100% remote", "anywhere"]

# 4. Your Tech Stack (used to score & highlight matching roles)
YOUR_SKILLS = [
    "python", "sql", "tensorflow", "deep learning",
    "docker", "git", "data structures", "machine learning"
]


def load_seen() -> set[str]:
    if SEEN_FILE.exists():
        return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
    return set()


def save_seen(seen: set[str]) -> None:
    SEEN_FILE.write_text(json.dumps(sorted(seen), indent=2), encoding="utf-8")


def clean_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", " ", raw or "").strip()


def make_id(title: str, company: str, url: str) -> str:
    base = f"{title.lower().strip()}|{company.lower().strip()}|{url.strip()}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def classify_location(text: str) -> str | None:
    """Returns 'WFH / Remote', 'Delhi NCR (Hybrid)', or None if rejected."""
    is_wfh = any(w in text for w in WFH_SIGNALS)
    is_ncr = any(c in text for c in NCR_CITIES)
    is_hybrid = any(h in text for h in HYBRID_SIGNALS)

    if is_wfh and not is_ncr:
        return "Work From Home (Remote)"
    if is_ncr and is_hybrid:
        return "Delhi / Noida / Ghaziabad (Hybrid)"
    if is_ncr and is_wfh:
        return "Delhi NCR / Hybrid-Remote"
    return None


def evaluate_job(job: dict) -> dict | None:
    full_text = f"{job['title']} {job['location']} {job['description']}".lower()

    # Must be an internship in ML / DS / Data Analytics
    if not any(i in full_text for i in INTERN_SIGNALS):
        return None
    if not any(r in full_text for r in ROLE_KEYWORDS):
        return None

    # Must be paid (exclude explicitly unpaid)
    if any(u in full_text for u in UNPAID_SIGNALS):
        return None
    if not any(p in full_text for p in PAID_SIGNALS):
        return None

    # Must match your location rules
    work_mode = classify_location(full_text)
    if not work_mode:
        return None

    matched_skills = [s for s in YOUR_SKILLS if s in full_text]
    return {
        **job,
        "work_mode": work_mode,
        "matched_skills": matched_skills,
    }


def fetch_remotive() -> list[dict]:
    jobs = []
    try:
        r = requests.get(
            "https://remotive.com/api/remote-jobs?category=data",
            headers=HEADERS,
            timeout=15,
        )
        for item in r.json().get("jobs", []):
            jobs.append({
                "title": item.get("title", ""),
                "company": item.get("company_name", "Unknown"),
                "location": item.get("candidate_required_location", "Remote"),
                "url": item.get("url", ""),
                "description": f"{item.get('salary', '')} paid {clean_html(item.get('description', ''))}",
                "source": "Remotive",
            })
    except Exception as e:
        print(f"Remotive fetch error: {e}")
    return jobs


def fetch_arbeitnow() -> list[dict]:
    jobs = []
    try:
        r = requests.get(
            "https://www.arbeitnow.com/api/job-board-api",
            headers=HEADERS,
            timeout=15,
        )
        for item in r.json().get("data", []):
            if not item.get("remote"):
                continue
            jobs.append({
                "title": item.get("title", ""),
                "company": item.get("company_name", "Unknown"),
                "location": item.get("location", "Remote"),
                "url": item.get("url", ""),
                "description": clean_html(item.get("description", "")),
                "source": "Arbeitnow",
            })
    except Exception as e:
        print(f"Arbeitnow fetch error: {e}")
    return jobs


def fetch_google_rss_feeds() -> list[dict]:
    """Queries fresh public job postings via RSS without scraping blocked portals."""
    queries = [
        '"machine learning intern" OR "data science intern" (Noida OR Ghaziabad OR Delhi) hybrid stipend',
        '"data analytics intern" OR "data analyst intern" (Noida OR Ghaziabad OR Delhi) hybrid paid',
        '"machine learning intern" OR "data science intern" "work from home" India stipend',
        '"data analytics intern" OR "data analyst intern" "work from home" India paid',
    ]
    jobs = []
    for q in queries:
        rss_url = f"https://news.google.com/rss/search?q={quote_plus(q)}+when:2d&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            r = requests.get(rss_url, headers=HEADERS, timeout=15)
            root = ET.fromstring(r.text)
            for item in root.findall("./channel/item")[:15]:
                title = item.findtext("title", "")
                link = item.findtext("link", "")
                desc = clean_html(item.findtext("description", ""))
                source = item.findtext("source", "Job Feed")
                jobs.append({
                    "title": title,
                    "company": source,
                    "location": q,
                    "url": link,
                    "description": f"{title} {desc}",
                    "source": "India Feed",
                })
            time.sleep(1)
        except Exception as e:
            print(f"RSS fetch error: {e}")
    return jobs


def send_telegram(job: dict) -> None:
    skills_str = ", ".join(s.title() for s in job["matched_skills"]) or "General ML/DS"
    text = (
        f"🚀 <b>New Paid Internship Alert</b>\n\n"
        f"<b>Role:</b> {job['title']}\n"
        f"<b>Company/Source:</b> {job['company']}\n"
        f"<b>Mode:</b> {job['work_mode']}\n"
        f"<b>Stack Match:</b> {skills_str}\n\n"
        f"🔗 <a href=\"{job['url']}\">View & Apply</a>"
    )
    resp = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={
            "chat_id": CHAT_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    resp.raise_for_status()


def main() -> None:
    seen = load_seen()
    candidates = fetch_remotive() + fetch_arbeitnow() + fetch_google_rss_feeds()
    sent = 0

    for raw in candidates:
        matched = evaluate_job(raw)
        if not matched:
            continue
        job_id = make_id(matched["title"], matched["company"], matched["url"])
        if job_id in seen:
            continue
        send_telegram(matched)
        seen.add(job_id)
        sent += 1
        time.sleep(1)

    save_seen(seen)
    print(f"Checked {len(candidates)} listings. Sent {sent} new alert(s).")


if __name__ == "__main__":
    main()
