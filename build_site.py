import json
import re
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

# Direct official ATS slugs (Greenhouse, Lever, Ashby) — add more anytime
COMPANIES = {
    "greenhouse": [
        "stripe", "anthropic", "databricks", "cloudflare", "gitlab",
        "postman", "razorpay", "browserstack", "scaleai", "mongodb",
        "figma", "airbnb", "coinbase", "discord", "dropbox",
        "elastic", "hubspot", "twilio", "okta", "brex",
        "gusto", "intercom", "robinhood", "doordash", "instacart",
    ],
    "lever": [
        "palantir", "spotify", "netflix", "atlassian", "plaid",
        "twitch", "kaltura", "zoox", "wealthfront", "ro",
    ],
    "ashby": [
        "openai", "linear", "vercel", "ramp", "replit",
        "cursor", "perplexity", "harvey", "vanta", "ashby",
        "notion", "loom", "supabase", "modal", "elevenlabs",
    ],
}

# Filters tailored to your B.Tech CSE (Python/C++/Java/AI/DSA) profile
INTERN_REGEX = re.compile(r"\b(intern|internship|student|trainee|co-op|apprentice)\b", re.I)
TECH_EXCLUDE = re.compile(
    r"\b(sales|sdr|bdr|hr|human resources|recruiter|recruiting|marketing|finance|legal|accounting|operations|mba|phd|design|counsel)\b",
    re.I,
)
SCAM_FLAGS = re.compile(r"\b(unpaid|training fee|registration fee|certificate fee|campus ambassador)\b", re.I)

YOUR_SKILLS = [
    ("python", 18), ("c++", 16), ("java", 14), ("javascript", 10),
    ("sql", 10), ("git", 8), ("llm", 18), ("ai", 12), ("machine learning", 14),
    ("backend", 14), ("software", 12), ("data", 10), ("api", 8), ("dsa", 10),
]

HEADERS = {"User-Agent": "InternshipFinderBot/1.0"}


def clean_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", " ", raw or "").replace("\n", " ").strip()


def score_job(title: str, location: str, desc: str) -> dict:
    text = f"{title} {location} {desc}".lower()
    if SCAM_FLAGS.search(text):
        return None

    score = 20  # base score for verified direct ATS listing
    matched = []
    for kw, pts in YOUR_SKILLS:
        if re.search(rf"\b{re.escape(kw)}\b", text):
            score += pts
            matched.append(kw.upper() if kw in ("sql", "ai", "llm", "api", "dsa") else kw.title())

    is_remote = any(w in text for w in ("remote", "work from home", "wfh", "anywhere", "distributed"))
    is_india = any(w in text for w in ("india", "bengaluru", "bangalore", "hyderabad", "gurugram", "gurgaon", "noida", "pune", "mumbai", "delhi", "apac"))
    us_only = any(w in text for w in ("us citizen", "security clearance", "must be authorized to work in the us", "no sponsorship"))

    if is_remote:
        score += 15
    if is_india:
        score += 20
    if us_only and not is_india:
        score -= 25

    score = max(5, min(100, score))
    return {
        "score": score,
        "remote": is_remote,
        "india_friendly": is_india or (is_remote and not us_only),
        "matched_skills": matched[:5],
    }


def fetch_greenhouse(slug: str) -> list[dict]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return []
        out = []
        for j in r.json().get("jobs", []):
            title = j.get("title", "")
            if not INTERN_REGEX.search(title) or TECH_EXCLUDE.search(title):
                continue
            loc = (j.get("location") or {}).get("name", "Not specified")
            desc = clean_html(j.get("content", ""))[:1800]
            meta = score_job(title, loc, desc)
            if not meta:
                continue
            out.append({
                "source": "Greenhouse",
                "company": slug.replace("-", " ").title(),
                "title": title,
                "location": loc,
                "compensation": "Check posting",
                "apply_url": j.get("absolute_url", ""),
                "updated_at": (j.get("updated_at") or "")[:10],
                **meta,
            })
        return out
    except Exception:
        return []


def fetch_lever(slug: str) -> list[dict]:
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200 or not isinstance(r.json(), list):
            return []
        out = []
        for j in r.json():
            title = j.get("text", "")
            if not INTERN_REGEX.search(title) or TECH_EXCLUDE.search(title):
                continue
            loc = (j.get("categories") or {}).get("location", "Not specified")
            desc = (j.get("descriptionPlain") or "")[:1800]
            meta = score_job(title, loc, desc)
            if not meta:
                continue
            out.append({
                "source": "Lever",
                "company": slug.replace("-", " ").title(),
                "title": title,
                "location": loc,
                "compensation": "Check posting",
                "apply_url": j.get("hostedUrl", ""),
                "updated_at": datetime.now().strftime("%Y-%m-%d"),
                **meta,
            })
        return out
    except Exception:
        return []


def fetch_ashby(slug: str) -> list[dict]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return []
        out = []
        for j in r.json().get("jobs", []):
            title = j.get("title", "")
            if not INTERN_REGEX.search(title) or TECH_EXCLUDE.search(title):
                continue
            loc = j.get("location", "Not specified")
            desc = (j.get("descriptionPlain") or "")[:1800]
            meta = score_job(title, loc, desc)
            if not meta:
                continue
            if j.get("isRemote"):
                meta["remote"] = True
            comp = (j.get("compensation") or {}).get("compensationTierSummary") or "Check posting"
            out.append({
                "source": "Ashby",
                "company": slug.replace("-", " ").title(),
                "title": title,
                "location": loc,
                "compensation": comp,
                "apply_url": j.get("applyUrl") or j.get("jobUrl", ""),
                "updated_at": (j.get("publishedAt") or "")[:10],
                **meta,
            })
        return out
    except Exception:
        return []


def main():
    print("Fetching live direct-ATS internships...")
    tasks = []
    results = []
    with ThreadPoolExecutor(max_workers=15) as pool:
        for s in COMPANIES["greenhouse"]:
            tasks.append(pool.submit(fetch_greenhouse, s))
        for s in COMPANIES["lever"]:
            tasks.append(pool.submit(fetch_lever, s))
        for s in COMPANIES["ashby"]:
            tasks.append(pool.submit(fetch_ashby, s))
        for f in as_completed(tasks):
            results.extend(f.result())

    seen = set()
    unique = []
    for job in results:
        if job["apply_url"] and job["apply_url"] not in seen:
            seen.add(job["apply_url"])
            unique.append(job)

    unique.sort(key=lambda x: (x["score"], x["remote"], x["india_friendly"]), reverse=True)

    with open("jobs.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "updated": datetime.now().strftime("%Y-%m-%d %H:%M IST"),
                "count": len(unique),
                "jobs": unique,
            },
            f,
            indent=2,
            ensure_ascii=False,
        )
    print(f"Done! Saved {len(unique)} verified direct-apply internships to jobs.json")


if __name__ == "__main__":
    main()