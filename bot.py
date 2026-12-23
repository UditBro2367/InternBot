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
EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "")
SEEN_FILE = Path("seen_jobs.json")

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; InternshipTrackerBot/2.0)"}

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
INTERN_SIGNALS = ["intern", "internship", "trainee", "fresher", "entry level", "entry-level"]

# Experienced / senior roles block karne ke liye
EXPERIENCE_BLOCK_PATTERNS = [
    r"\bsenior\b",
    r"\bsr\.?\b",
    r"\blead\b",
    r"\bmanager\b",
    r"\bprincipal\b",
    r"\bstaff\b",
    r"\barchitect\b",
    r"\bdirector\b",
    r"\bhead of\b",
    r"\bvp\b",
    r"\b\d+\s*\+\s*(?:yrs|years|year)\b",
    r"\b(?:2|3|4|5|6|7|8|9|10)\s*(?:-|to)\s*\d+\s*(?:yrs|years|year)\b",
    r"\bminimum\s+[2-9]\s+years\b",
]

PAID_SIGNALS = [
    "paid", "stipend", "₹", "rs.", "inr", "lpa", "$", "usd",
    "/month", "/hr", "per month", "compensation", "salary"
]
UNPAID_SIGNALS = ["unpaid", "no stipend", "without stipend", "volunteer"]

NCR_CITIES = ["noida", "ghaziabad", "delhi", "new delhi", "ncr"]
HYBRID_SIGNALS = ["hybrid", "work from office", "wfo", "on-site", "onsite"]
WFH_SIGNALS = ["work from home", "wfh", "remote", "100% remote", "anywhere"]

YOUR_SKILLS = [
    "python", "sql", "tensorflow", "deep learning",
    "docker", "git", "data structures", "machine learning"
]

# Optional: Apne target companies ke Greenhouse/Lever board slugs add kar sakte ho
GREENHOUSE_BOARDS: list[str] = []
LEVER_BOARDS: list[str] = []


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


def is_experienced_role(text: str) -> bool:
    return any(re.search(pat, text) for pat in EXPERIENCE_BLOCK_PATTERNS)


def evaluate_job(job: dict) -> dict | None:
    full_text = f"{job['title']} {job['location']} {job['description']}".lower()

    if is_experienced_role(full_text):
        return None
    if not any(i in full_text for i in INTERN_SIGNALS):
        return None
    if not any(r in full_text for r in ROLE_KEYWORDS):
        return None
    if any(u in full_text for u in UNPAID_SIGNALS):
        return None

    has_explicit_pay = any(p in full_text for p in PAID_SIGNALS)
    work_mode = classify_location(full_text)
    if not work_mode:
        return None

    matched_skills = [s for s in YOUR_SKILLS if s in full_text]
    return {
        **job,
        "work_mode": work_mode,
        "pay_status": "Paid / Stipend Mentioned" if has_explicit_pay else "Not specified (No unpaid tag)",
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


def fetch_platform_rss_feeds() -> list[dict]:
    """LinkedIn, Naukri, Internshala, Wellfound aur NCR/WFH queries via Google News RSS."""
    queries = [
        'site:linkedin.com/jobs (intern OR internship OR fresher) ("machine learning" OR "data science" OR "data analyst") (Noida OR Ghaziabad OR Delhi OR remote)',
        'site:naukri.com (intern OR internship OR fresher) ("machine learning" OR "data science" OR "data analytics") (Noida OR Ghaziabad OR Delhi OR remote)',
        'site:internshala.com ("machine learning" OR "data science" OR "data analytics") ("work from home" OR Noida OR Delhi OR Ghaziabad)',
        'site:wellfound.com (intern OR internship) ("machine learning" OR "data science" OR "data analyst") (India OR remote OR Delhi)',
        '("machine learning intern" OR "data science intern" OR "data analytics intern") (Noida OR Ghaziabad OR Delhi) hybrid',
        '("machine learning intern" OR "data science intern" OR "data analytics intern") "work from home" India',
    ]
    jobs = []
    for q in queries:
        rss_url = f"https://news.google.com/rss/search?q={quote_plus(q)}+when:3d&hl=en-IN&gl=IN&ceid=IN:en"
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
                    "source": source,
                })
            time.sleep(1)
        except Exception as e:
            print(f"RSS fetch error: {e}")
    return jobs


def fetch_greenhouse_boards() -> list[dict]:
    jobs = []
    for slug in GREENHOUSE_BOARDS:
        try:
            r = requests.get(
                f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
                headers=HEADERS,
                timeout=15,
            )
            for item in r.json().get("jobs", []):
                loc = (item.get("location") or {}).get("name", "")
                jobs.append({
                    "title": item.get("title", ""),
                    "company": slug,
                    "location": loc,
                    "url": item.get("absolute_url", ""),
                    "description": clean_html(item.get("content", "")),
                    "source": f"Greenhouse:{slug}",
                })
        except Exception as e:
            print(f"Greenhouse error ({slug}): {e}")
    return jobs


def fetch_lever_boards() -> list[dict]:
    jobs = []
    for slug in LEVER_BOARDS:
        try:
            r = requests.get(
                f"https://api.lever.co/v0/postings/{slug}?mode=json",
                headers=HEADERS,
                timeout=15,
            )
            for item in r.json():
                loc = (item.get("categories") or {}).get("location", "")
                jobs.append({
                    "title": item.get("text", ""),
                    "company": slug,
                    "location": loc,
                    "url": item.get("hostedUrl", ""),
                    "description": clean_html(item.get("descriptionPlain", "")),
                    "source": f"Lever:{slug}",
                })
        except Exception as e:
            print(f"Lever error ({slug}): {e}")
    return jobs


def send_telegram_text(text: str) -> None:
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


def send_telegram(job: dict) -> None:
    skills_str = ", ".join(s.title() for s in job["matched_skills"]) or "General ML/DS"
    text = (
        f"🚀 <b>New Fresher Internship Alert</b>\n\n"
        f"<b>Role:</b> {job['title']}\n"
        f"<b>Platform/Company:</b> {job['company']}\n"
        f"<b>Mode:</b> {job['work_mode']}\n"
        f"<b>Pay Info:</b> {job['pay_status']}\n"
        f"<b>Stack Match:</b> {skills_str}\n\n"
        f"🔗 <a href=\"{job['url']}\">View & Apply</a>"
    )
    send_telegram_text(text)


def main() -> None:
    seen = load_seen()
    candidates = (
        fetch_remotive()
        + fetch_arbeitnow()
        + fetch_platform_rss_feeds()
        + fetch_greenhouse_boards()
        + fetch_lever_boards()
    )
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
    summary = f"Checked {len(candidates)} listings. Sent {sent} new fresher alert(s)."
    print(summary)

    if EVENT_NAME == "workflow_dispatch" and sent == 0:
        send_telegram_text(f"✅ <b>InternBot Test Successful</b>\n{summary}")


if __name__ == "__main__":
    main()
