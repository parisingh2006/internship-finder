import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import requests

IST = timezone(timedelta(hours=5, minutes=30))
HEADERS = {"User-Agent": "DirectATS-Internship-Finder/6.0 (github.com/parisingh2006)"}
TIMEOUT = 12

COMPANIES = {
    "greenhouse": [
        "stripe", "airbnb", "figma", "databricks", "cloudflare", "gitlab",
        "elastic", "datadog", "mongodb", "twilio", "okta", "dropbox",
        "reddit", "discord", "coinbase", "robinhood", "brex", "plaid",
        "scaleai", "anthropic", "weightsandbiases", "huggingface", "vercel",
        "supabase", "netlify", "postman", "browserstack", "grafana",
        "cockroachlabs", "confluent", "hashicorp", "snyk", "duolingo",
        "coursera", "canva", "pinterest", "instacart", "doordash", "lyft",
        "chime", "affirm", "block", "gusto", "rippling", "intercom",
        "hubspot", "zendesk", "asana", "smartsheet", "braze", "gofundme",
        "planet", "anduril", "skydio", "mozilla", "wikimedia", "automattic",
        "sourcegraph", "linear", "airtable", "notion", "checkr", "deel",
        "remotecom", "mercury", "ramp", "benchling", "tempus", "nuro",
        "zscaler", "rubrik", "purestorage", "nutanix", "cohesity", "crowdstrike",
        # India / Global with India Engineering Hubs
        "phonepe", "razorpay", "cred", "meesho", "groww", "inmobi", "zomato",
        "swiggy", "tekion", "druva", "icertis", "chargebee", "freshworks",
        "mindtickle", "clevertap", "moengage", "harness",
    ],
    "lever": [
        "spotify", "palantir", "netflix", "niantic", "flexport", "lattice",
        "webflow", "zapier", "postman", "atlan", "plaid", "ro", "shieldai",
        "color", "bazaarvoice", "attentive", "drata", "vanta", "hevo",
        "fampay", "smallcase", "jupiter", "slice", "zeta",
    ],
    "ashby": [
        "openai", "perplexity", "cursor", "anthropic", "mistral", "cohere",
        "elevenlabs", "runway", "replit", "vapi", "langsmith", "modal",
        "together", "fireworks", "groq", "pinecone", "ray", "posthog",
        "resend", "cal", "mintlify", "clerk", "turso", "neon", "workos",
        "trigger", "inngest", "langchain", "llamaindex", "e2b", "sarvam",
        "krutrim", "composio", "devrev", "harness", "ramp", "deel",
    ],
    "smartrecruiters": [
        "Visa", "BoschGroup", "WesternDigital", "PubMatic", "Square",
        "DeliveryHero", "Skyscanner", "Adidas", "IKEA", "Siemens",
    ],
}

INTERN_RE = re.compile(
    r"\b(intern|internship|co-op|coop|student\s+researcher|apprentice|graduate\s+trainee|working\s+student|summer\s+analyst|campus\s+hire)\b",
    re.I,
)
EXCLUDE_RE = re.compile(
    r"\b(marketing|sales|recruiter|recruiting|talent\s+acquisition|hr\b|human\s+resources|legal|counsel|accounting|finance\s+intern|payroll|communications|public\s+relations|social\s+media|graphic\s+design|fashion|merchandising|copywriter|content\s+writer|event|facilities|office\s+manager|supply\s+chain|logistics|clinical|nursing|pharmacy)\b",
    re.I,
)
GRAD_CONTEXT_RE = re.compile(
    r"(?:graduat\w*|class\s+of|batch\s+of|expected\s+(?:graduation|completion)|degree\s+in|pursuing.*?(?:in|of)|completing\s+(?:your|their)\s+(?:degree|studies|b\.?tech|b\.?s\.?))\D{0,40}\b(2026|2027|2028|2029|2030)\b",
    re.I,
)
BEFORE_YEAR_RE = re.compile(
    r"\b(?:before|prior\s+to|no\s+later\s+than)\s+(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+)?(2026|2027|2028|2029|2030)\b",
    re.I,
)
SKILLS = [
    ("python", 3), ("c++", 3), ("java", 2), ("c", 1), ("javascript", 2),
    ("typescript", 2), ("html", 1), ("css", 1), ("git", 1), ("sql", 2),
    ("ai", 3), ("machine learning", 3), ("ml", 2), ("llm", 3), ("nlp", 2),
    ("backend", 3), ("full stack", 2), ("fullstack", 2), ("software engineer", 3),
    ("sde", 3), ("data science", 2), ("data analyst", 2), ("data engineer", 2),
    ("research", 2), ("api", 2), ("cloud", 2), ("aws", 1), ("linux", 1),
    ("dsa", 2), ("algorithms", 2), ("react", 1), ("node.js", 1), ("fastapi", 2),
]


def fetch_json(url: str, retries: int = 2, backoff: float = 1.5):
    for attempt in range(retries + 1):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            if resp.status_code == 200:
                return resp.json(), None
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(backoff * (attempt + 1))
                continue
            return None, resp.status_code
        except requests.RequestException:
            if attempt < retries:
                time.sleep(backoff * (attempt + 1))
                continue
            return None, "timeout"
    return None, "failed"


def strip_html(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def skill_present(skill: str, text: str) -> bool:
    escaped = re.escape(skill)
    return re.search(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", text, re.I) is not None


def extract_grad_years(text: str):
    years = set(GRAD_CONTEXT_RE.findall(text))
    excluded = set()
    for m in BEFORE_YEAR_RE.finditer(text):
        yr = m.group(1)
        excluded.add(yr)
        years.discard(yr)
    return sorted(years), sorted(excluded)


def normalize_title(title: str) -> str:
    t = title.lower()
    t = re.sub(r"\b(summer|winter|spring|fall|2026|2027|2028|2029|intern|internship)\b", "", t)
    t = re.sub(r"software\s+engineering|software\s+engineer|swe|sde", "swe", t)
    return re.sub(r"\W+", "", t)


def score_and_tag(title: str, location: str, full_text: str):
    combined = f"{title} {location} {full_text}".lower()
    loc_lower = (location or "").lower()

    matched = []
    raw_score = 0
    for skill, weight in SKILLS:
        if skill_present(skill, combined):
            raw_score += weight
            matched.append(skill.upper() if len(skill) <= 3 else skill.title())
    score = min(99, max(25, 25 + raw_score * 4))

    is_india_loc = bool(
        re.search(
            r"\b(india|bengaluru|bangalore|hyderabad|pune|mumbai|delhi|noida|gurgaon|gurugram|chennai|kolkata|remote\s*[-–,]?\s*india|dehradun)\b",
            loc_lower,
        )
    )
    us_eu_only = bool(
        re.search(
            r"\b(us\s+only|united\s+states\s+only|usa\s+only|must\s+be\s+located\s+in\s+the\s+(us|u\.s\.|united\s+states|uk|eu|canada)|u\.?s\.?\s+citizen|security\s+clearance|itar|export\s+control|no\s+sponsorship|cannot\s+sponsor|unable\s+to\s+sponsor|without\s+(visa\s+)?sponsorship|authorized\s+to\s+work\s+in\s+the\s+(u\.?s\.?|united\s+states|uk))\b",
            combined,
        )
    )
    has_remote = bool(re.search(r"\b(remote|work\s+from\s+home|anywhere|distributed|global)\b", loc_lower + " " + title.lower()))
    sponsorship_ok = bool(re.search(r"\b(visa\s+sponsorship|sponsorship\s+(is\s+)?available|relocation\s+(support|assistance))\b", combined))

    if is_india_loc:
        eligibility, india_friendly = "India", True
    elif has_remote and not us_eu_only:
        eligibility, india_friendly = "Remote Global", True
    elif sponsorship_ok and not us_eu_only:
        eligibility, india_friendly = "Sponsorship / Relocation", True
    elif us_eu_only:
        eligibility, india_friendly = "Region Restricted", False
    else:
        eligibility, india_friendly = "International", False

    grad_years, excluded_years = extract_grad_years(combined)
    if not grad_years:
        batch_fit = "Open / Check"
    elif "2029" in grad_years and "2029" not in excluded_years:
        batch_fit = "2029 Eligible"
    elif "2028" in grad_years:
        batch_fit = "2028 Listed"
    elif "2027" in grad_years:
        batch_fit = "2027 Listed"
    else:
        batch_fit = f"{grad_years[0]} Listed"

    pay_match = re.search(
        r"(\$\s?\d{2,3}(?:,\d{3})?(?:\s*[-–]\s*\$?\d{2,3}(?:,\d{3})?)?(?:\s*(?:/hr|/hour|per hour|per month|/month|/yr|year))?|₹\s?\d{1,3}(?:,\d{2,3})+|\b\d{2,3}\s?k\s*(?:inr|usd)?\s*/\s*month)",
        full_text,
        re.I,
    )
    comp = pay_match.group(0).strip() if pay_match else "See posting"

    return {
        "score": score,
        "skills": matched[:6],
        "is_remote": has_remote,
        "india_friendly": india_friendly,
        "eligibility": eligibility,
        "grad_years": grad_years,
        "batch_fit": batch_fit,
        "comp": comp,
    }


def fetch_greenhouse(slug: str):
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true&pay_transparency=true"
    data, err = fetch_json(url)
    if err or not isinstance(data, dict):
        return [], f"GH:{slug} ({err})"
    jobs = []
    for item in data.get("jobs", []):
        title = item.get("title", "")
        if not INTERN_RE.search(title) or EXCLUDE_RE.search(title):
            continue
        loc = (item.get("location") or {}).get("name", "Unspecified")
        desc = strip_html(item.get("content", ""))
        posted = (item.get("updated_at") or "")[:10] or "Unknown"
        meta = score_and_tag(title, loc, desc)
        jobs.append({
            "id": f"gh-{slug}-{item.get('id')}",
            "company": slug.replace("-", " ").title(),
            "title": title,
            "location": loc,
            "ats": "Greenhouse",
            "url": item.get("absolute_url", ""),
            "posted": posted,
            "snippet": desc[:220] + ("..." if len(desc) > 220 else ""),
            "_full": desc[:2500],
            **meta,
        })
    return jobs, None


def fetch_lever(slug: str):
    data, err = fetch_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    if err == 404:
        data, err = fetch_json(f"https://api.eu.lever.co/v0/postings/{slug}?mode=json")
    if err or not isinstance(data, list):
        return [], f"LV:{slug} ({err})"
    jobs = []
    for item in data:
        title = item.get("text", "")
        if not INTERN_RE.search(title) or EXCLUDE_RE.search(title):
            continue
        cats = item.get("categories") or {}
        loc = cats.get("location") or item.get("workplaceType") or "Unspecified"
        desc = strip_html(
            (item.get("descriptionPlain") or item.get("description") or "")
            + " "
            + " ".join(x.get("text", "") + " " + x.get("content", "") for x in (item.get("lists") or []))
        )
        created_ms = item.get("createdAt")
        posted = datetime.fromtimestamp(created_ms / 1000, tz=IST).strftime("%Y-%m-%d") if isinstance(created_ms, (int, float)) else "Unknown"
        meta = score_and_tag(title, loc, desc)
        jobs.append({
            "id": f"lv-{slug}-{item.get('id')}",
            "company": slug.replace("-", " ").title(),
            "title": title,
            "location": loc,
            "ats": "Lever",
            "url": item.get("hostedUrl", ""),
            "posted": posted,
            "snippet": desc[:220] + ("..." if len(desc) > 220 else ""),
            "_full": desc[:2500],
            **meta,
        })
    return jobs, None


def fetch_ashby(slug: str):
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    data, err = fetch_json(url)
    if err or not isinstance(data, dict):
        return [], f"AB:{slug} ({err})"
    jobs = []
    for item in data.get("jobs", []):
        if item.get("isListed") is False:
            continue
        title = item.get("title", "")
        if not INTERN_RE.search(title) or EXCLUDE_RE.search(title):
            continue
        loc = item.get("location") or "Unspecified"
        if item.get("isRemote") and "remote" not in loc.lower():
            loc = f"{loc} (Remote)"
        desc = strip_html(item.get("descriptionPlain") or item.get("descriptionHtml") or "")
        posted = (item.get("publishedAt") or "")[:10] or "Unknown"
        meta = score_and_tag(title, loc, desc)
        comp_obj = item.get("compensation") or {}
        if comp_obj.get("compensationTierSummary"):
            meta["comp"] = comp_obj["compensationTierSummary"]
        jobs.append({
            "id": f"ab-{slug}-{item.get('id')}",
            "company": slug.replace("-", " ").title(),
            "title": title,
            "location": loc,
            "ats": "Ashby",
            "url": item.get("jobUrl", ""),
            "posted": posted,
            "snippet": desc[:220] + ("..." if len(desc) > 220 else ""),
            "_full": desc[:2500],
            **meta,
        })
    return jobs, None


def fetch_smartrecruiters(slug: str):
    jobs = []
    offset, limit, max_pages = 0, 100, 5
    for _ in range(max_pages):
        data, err = fetch_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit={limit}&offset={offset}")
        if err or not isinstance(data, dict):
            return jobs, (f"SR:{slug} ({err})" if not jobs else None)
        content = data.get("content", [])
        if not content:
            break
        for item in content:
            title = item.get("name", "")
            if not INTERN_RE.search(title) or EXCLUDE_RE.search(title):
                continue
            loc_obj = item.get("location") or {}
            loc = ", ".join(filter(None, [loc_obj.get("city"), loc_obj.get("country")])) or "Unspecified"
            if loc_obj.get("remote"):
                loc = f"{loc} (Remote)"
            posted = (item.get("releasedDate") or "")[:10] or "Unknown"
            job_id = item.get("id")
            desc = ""
            detail, d_err = fetch_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{job_id}")
            if not d_err and isinstance(detail, dict):
                sections = (detail.get("jobAd") or {}).get("sections") or {}
                raw_desc = " ".join((s or {}).get("text", "") for s in sections.values() if isinstance(s, dict))
                desc = strip_html(raw_desc)
            meta = score_and_tag(title, loc, desc or title)
            jobs.append({
                "id": f"sr-{slug}-{job_id}",
                "company": slug,
                "title": title,
                "location": loc,
                "ats": "SmartRecruiters",
                "url": f"https://jobs.smartrecruiters.com/{slug}/{job_id}",
                "posted": posted,
                "snippet": (desc[:220] + ("..." if len(desc) > 220 else "")) if desc else f"Direct SmartRecruiters posting at {slug} ({loc}).",
                "_full": desc[:2500],
                **meta,
            })
        if len(content) < limit:
            break
        offset += limit
    return jobs, None


def ai_verify_eligibility(title: str, location: str, desc: str):
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or not desc:
        return None
    prompt = (
        "Analyze this internship posting strictly from the text below. "
        'Reply ONLY with JSON: {"india_ok": true/false, "batch_2029_ok": true/false, "summary": "max 12 words"}.\n\n'
        f"Title: {title}\nLocation: {location}\nDescription: {desc}"
    )
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"
    try:
        resp = requests.post(
            url,
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
            },
            timeout=15,
        )
        if resp.status_code != 200:
            return None
        return json.loads(resp.json()["candidates"][0]["content"]["parts"][0]["text"])
    except Exception:
        return None


def notify_telegram(new_jobs):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id or not new_jobs:
        return
    lines = ["🚀 *New Direct-ATS Internships*"]
    for j in new_jobs[:8]:
        lines.append(f"• [{j['company']} — {j['title']}]({j['url']})\n  _{j['eligibility']} | {j['batch_fit']} | {j['score']}%_")
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": "\n".join(lines), "parse_mode": "Markdown", "disable_web_page_preview": True},
            timeout=10,
        )
    except Exception as exc:
        print(f"Telegram notify failed: {exc}")


def main():
    now_dt = datetime.now(IST)
    now_iso = now_dt.isoformat()
    cutoff_24h = now_dt - timedelta(hours=24)

    # Read previous live jobs.json from Pages (so zero git commits needed!)
    prev_seen = {}
    pages_url = os.getenv("PAGES_JOBS_URL", "")
    if pages_url:
        prev_data, err = fetch_json(f"{pages_url}?t={int(time.time())}", retries=1)
        if not err and isinstance(prev_data, dict):
            for j in prev_data.get("jobs", []):
                prev_seen[j["id"]] = j.get("first_seen", "")
    elif os.path.exists("jobs.json"):
        try:
            with open("jobs.json", "r", encoding="utf-8") as f:
                for j in json.load(f).get("jobs", []):
                    prev_seen[j["id"]] = j.get("first_seen", "")
        except Exception:
            pass

    tasks, all_jobs, errors = [], [], []
    with ThreadPoolExecutor(max_workers=12) as pool:
        for ats, slugs in COMPANIES.items():
            fn = {
                "greenhouse": fetch_greenhouse,
                "lever": fetch_lever,
                "ashby": fetch_ashby,
                "smartrecruiters": fetch_smartrecruiters,
            }[ats]
            for slug in sorted(set(slugs)):
                tasks.append(pool.submit(fn, slug))
        for future in as_completed(tasks):
            try:
                jobs, err = future.result()
                all_jobs.extend(jobs)
                if err:
                    errors.append(err)
            except Exception as exc:
                errors.append(str(exc)[:80])

    seen_urls, seen_keys, unique_jobs = set(), set(), []
    for job in all_jobs:
        norm_key = (
            re.sub(r"\W+", "", job["company"].lower()),
            normalize_title(job["title"]),
            re.sub(r"\W+", "", job["location"].lower())[:20],
        )
        if not job["url"] or job["url"] in seen_urls or norm_key in seen_keys:
            continue
        seen_urls.add(job["url"])
        seen_keys.add(norm_key)

        fs_str = prev_seen.get(job["id"]) or now_iso
        job["first_seen"] = fs_str
        try:
            fs_dt = datetime.fromisoformat(fs_str)
            if fs_dt.tzinfo is None:
                fs_dt = fs_dt.replace(tzinfo=IST)
            job["is_new"] = bool(prev_seen) and fs_dt >= cutoff_24h
        except ValueError:
            job["is_new"] = False
        unique_jobs.append(job)

    unique_jobs.sort(key=lambda j: (j["is_new"], j["score"], j["posted"]), reverse=True)

    # Optional Gemini AI verification pass (uses gemini-3.5-flash-lite)
    ai_checks = 0
    for job in unique_jobs:
        if ai_checks >= 15:
            break
        if job["is_new"] and job["batch_fit"] == "Open / Check":
            verdict = ai_verify_eligibility(job["title"], job["location"], job.get("_full", ""))
            if verdict:
                if verdict.get("batch_2029_ok"):
                    job["batch_fit"] = "2029 Eligible (AI)"
                if verdict.get("india_ok") and not job["india_friendly"]:
                    job["india_friendly"] = True
                    job["eligibility"] = "Remote Global"
                if verdict.get("summary"):
                    job["snippet"] = verdict["summary"]
                ai_checks += 1

    # Strip internal full text before writing jobs.json
    for job in unique_jobs:
        job.pop("_full", None)

    new_priority = [j for j in unique_jobs if j["is_new"] and (j["india_friendly"] or "2029" in j["grad_years"])]
    notify_telegram(new_priority)

    print(f"Fetched {len(unique_jobs)} unique internships ({len(new_priority)} new priority, {ai_checks} AI-checked) across {len(tasks)} boards.")
    if errors:
        print(f"Skipped boards ({len(errors)}): " + ", ".join(errors[:25]))

    if not unique_jobs:
        raise SystemExit("WARNING: 0 jobs fetched; aborting deploy so previous live site stays intact.")

    payload = {
        "updated_at": now_dt.strftime("%Y-%m-%d %H:%M IST"),
        "total": len(unique_jobs),
        "boards_checked": len(tasks),
        "boards_skipped": len(errors),
        "skipped_sample": errors[:15],
        "jobs": unique_jobs,
    }
    os.makedirs("dist", exist_ok=True)
    with open("dist/jobs.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
