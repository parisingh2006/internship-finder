import html
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import requests

IST = timezone(timedelta(hours=5, minutes=30))
HEADERS = {"User-Agent": "DirectATS-Internship-Finder/2.0 (github.com/parisingh2006)"}
TIMEOUT = 12

# Worldwide company boards across Greenhouse, Lever, Ashby, and SmartRecruiters
COMPANIES = {
    "greenhouse": [
        # Global Tech, AI, Infra & SaaS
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
        # India-friendly / Global with India Engineering Hubs
        "phonepe", "razorpay", "cred", "meesho", "groww", "inmobi", "zomato",
        "swiggy", "tekion", "druva", "icertis", "chargebee", "freshworks",
        "mindtickle", "clevertap", "moengage", "harness", "rubrik",
    ],
    "lever": [
        "spotify", "palantir", "netflix", "niantic", "flexport", "lattice",
        "webflow", "zapier", "postman", "atlan", "cred", "plaid", "ro",
        "shieldai", "color", "bazaarvoice", "attentive", "drata", "vanta",
        "hevo", "fampay", "smallcase", "jupiter", "slice", "zeta",
    ],
    "ashby": [
        "openai", "perplexity", "cursor", "anthropic", "mistral", "cohere",
        "elevenlabs", "runway", "replit", "vapi", "langsmith", "modal",
        "together", "fireworks", "groq", "pinecone", "ray", "modal-labs",
        "posthog", "resend", "cal", "mintlify", "clerk", "turso", "neon",
        "workos", "trigger", "inngest", "langchain", "llamaindex", "e2b",
        "sarvam", "krutrim", "composio", "devrev", "harness", "ramp", "deel",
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

# Narrowed excludes so Hardware Design / Systems Design / DevOps aren't dropped
EXCLUDE_RE = re.compile(
    r"\b(marketing|sales|recruiter|recruiting|talent\s+acquisition|hr\b|human\s+resources|legal|counsel|accounting|finance\s+intern|payroll|communications|public\s+relations|social\s+media|graphic\s+design|fashion|merchandising|copywriter|content\s+writer|event|facilities|office\s+manager|supply\s+chain|logistics|clinical|nursing|pharmacy)\b",
    re.I,
)

# Safe skill matcher (handles c++, c#, node.js, next.js without breaking on \b)
SKILLS = [
    ("python", 3), ("c++", 3), ("java", 2), ("c", 1), ("javascript", 2),
    ("typescript", 2), ("html", 1), ("css", 1), ("git", 1), ("sql", 2),
    ("ai", 3), ("machine learning", 3), ("ml", 2), ("llm", 3), ("nlp", 2),
    ("backend", 3), ("full stack", 2), ("fullstack", 2), ("software engineer", 3),
    ("sde", 3), ("data science", 2), ("data analyst", 2), ("data engineer", 2),
    ("research", 2), ("api", 2), ("cloud", 2), ("aws", 1), ("linux", 1),
    ("dsa", 2), ("algorithms", 2), ("react", 1), ("node.js", 1), ("fastapi", 2),
]


def strip_html(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def skill_present(skill: str, text: str) -> bool:
    escaped = re.escape(skill)
    pattern = rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
    return re.search(pattern, text, re.I) is not None


def score_and_tag(title: str, location: str, full_text: str):
    combined = f"{title} {location} {full_text}".lower()
    loc_lower = (location or "").lower()

    # Skill score (capped at 100)
    matched = []
    raw_score = 0
    for skill, weight in SKILLS:
        if skill_present(skill, combined):
            raw_score += weight
            matched.append(skill.upper() if len(skill) <= 3 else skill.title())
    score = min(99, max(25, 25 + raw_score * 4))

    # Region & Remote classification (strict — avoids US-only false positives)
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
        eligibility = "India"
        india_friendly = True
    elif has_remote and not us_eu_only:
        eligibility = "Remote Global"
        india_friendly = True
    elif sponsorship_ok and not us_eu_only:
        eligibility = "Sponsorship / Relocation"
        india_friendly = True
    elif us_eu_only:
        eligibility = "Region Restricted"
        india_friendly = False
    else:
        eligibility = "International"
        india_friendly = False

    # Graduation year check
    grad_years = sorted(set(re.findall(r"\b(2026|2027|2028|2029|2030)\b", combined)))
    batch_fit = "Open / Check"
    if "2029" in grad_years:
        batch_fit = "2029 Eligible"
    elif grad_years and all(y in ("2026", "2027") for y in grad_years):
        batch_fit = "2026/2027 Likely"
    elif "2028" in grad_years and "2029" not in grad_years:
        batch_fit = "2028 Listed"

    # Extract simple stipend / pay if mentioned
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
        "batch_fit": batch_fit,
        "comp": comp,
    }


def fetch_greenhouse(slug: str):
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    if resp.status_code != 200:
        return [], f"GH:{slug} ({resp.status_code})"
    jobs = []
    for item in resp.json().get("jobs", []):
        title = item.get("title", "")
        if not INTERN_RE.search(title) or EXCLUDE_RE.search(title):
            continue
        loc = (item.get("location") or {}).get("name", "Unspecified")
        desc = strip_html(item.get("content", ""))
        updated = (item.get("updated_at") or "")[:10]
        meta = score_and_tag(title, loc, desc)
        jobs.append({
            "id": f"gh-{slug}-{item.get('id')}",
            "company": slug.replace("-", " ").title(),
            "title": title,
            "location": loc,
            "ats": "Greenhouse",
            "url": item.get("absolute_url", ""),
            "posted": updated or "Unknown",
            "snippet": desc[:220] + ("..." if len(desc) > 220 else ""),
            **meta,
        })
    return jobs, None


def fetch_lever(slug: str):
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    if resp.status_code != 200:
        return [], f"LV:{slug} ({resp.status_code})"
    data = resp.json()
    if not isinstance(data, list):
        return [], f"LV:{slug} (bad payload)"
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
        if isinstance(created_ms, (int, float)):
            posted = datetime.fromtimestamp(created_ms / 1000, tz=IST).strftime("%Y-%m-%d")
        else:
            posted = "Unknown"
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
            **meta,
        })
    return jobs, None


def fetch_ashby(slug: str):
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    if resp.status_code != 200:
        return [], f"AB:{slug} ({resp.status_code})"
    jobs = []
    for item in resp.json().get("jobs", []):
        title = item.get("title", "")
        if not INTERN_RE.search(title) or EXCLUDE_RE.search(title):
            continue
        loc = item.get("location") or "Unspecified"
        if item.get("isRemote") and "remote" not in loc.lower():
            loc = f"{loc} (Remote)"
        desc = strip_html(item.get("descriptionPlain") or item.get("descriptionHtml") or "")
        posted = (item.get("publishedAt") or "")[:10]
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
            "posted": posted or "Unknown",
            "snippet": desc[:220] + ("..." if len(desc) > 220 else ""),
            **meta,
        })
    return jobs, None


def fetch_smartrecruiters(slug: str):
    url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100"
    resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    if resp.status_code != 200:
        return [], f"SR:{slug} ({resp.status_code})"
    jobs = []
    for item in resp.json().get("content", []):
        title = item.get("name", "")
        if not INTERN_RE.search(title) or EXCLUDE_RE.search(title):
            continue
        loc_obj = item.get("location") or {}
        loc = ", ".join(filter(None, [loc_obj.get("city"), loc_obj.get("country")])) or "Unspecified"
        if loc_obj.get("remote"):
            loc = f"{loc} (Remote)"
        posted = (item.get("releasedDate") or "")[:10]
        job_id = item.get("id")
        apply_url = f"https://jobs.smartrecruiters.com/{slug}/{job_id}"
        meta = score_and_tag(title, loc, title)
        jobs.append({
            "id": f"sr-{slug}-{job_id}",
            "company": slug,
            "title": title,
            "location": loc,
            "ats": "SmartRecruiters",
            "url": apply_url,
            "posted": posted or "Unknown",
            "snippet": f"Direct SmartRecruiters posting at {slug} ({loc}).",
            **meta,
        })
    return jobs, None


def main():
    tasks = []
    all_jobs = []
    errors = []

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

    # Deduplicate by apply URL
    seen = set()
    unique_jobs = []
    for job in all_jobs:
        if job["url"] and job["url"] not in seen:
            seen.add(job["url"])
            unique_jobs.append(job)

    unique_jobs.sort(key=lambda j: (j["score"], j["posted"]), reverse=True)

    print(f"Fetched {len(unique_jobs)} unique internships across {len(tasks)} boards.")
    if errors:
        print(f"Skipped/unavailable boards ({len(errors)}): " + ", ".join(errors[:20]))

    # Empty-run safeguard: don't overwrite a good jobs.json if network failed
    if not unique_jobs and os.path.exists("jobs.json"):
        print("WARNING: 0 jobs fetched; keeping existing jobs.json untouched.")
        return

    payload = {
        "updated_at": datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"),
        "total": len(unique_jobs),
        "boards_checked": len(tasks),
        "jobs": unique_jobs,
    }
    with open("jobs.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
