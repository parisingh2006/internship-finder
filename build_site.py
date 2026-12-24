import csv
import html
import io
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import requests

IST = timezone(timedelta(hours=5, minutes=30))
HEADERS = {"User-Agent": "DirectATS-Internship-Finder/17.0 (github.com/parisingh2006)"}
TIMEOUT = 15
MAX_AGE_DAYS = 60

# Pulls top verified boards per ATS across all 12 keyless endpoints from storesignalhq/ats-job-boards
EXTRA_BOARDS_PER_ATS = 100
BOARDS_CSV_URL = "https://raw.githubusercontent.com/storesignalhq/ats-job-boards/main/boards.csv"

COMMUNITY_FEEDS = [
    (
        "Simplify2027",
        "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json",
    ),
    (
        "SarthzkTracker",
        "https://raw.githubusercontent.com/Sarthzk/internship-tracker/main/data/listings.json",
    ),
]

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
    "workday": [
        ("nvidia", "wd5", "NVIDIAExternalCareerSite"),
        ("adobe", "wd5", "external_experienced"),
        ("salesforce", "wd12", "External_Career_Site"),
        ("paypal", "wd1", "jobs"),
    ],
}

INTERN_RE = re.compile(
    r"\b(intern|internship|co-op|coop|student\s+researcher|apprentice|graduate\s+trainee|working\s+student|summer\s+analyst|campus\s+hire|fellowship)\b",
    re.I,
)
CLOSED_TEXT_RE = re.compile(
    r"(no\s+longer\s+accepting\s+applications|this\s+job\s+has\s+closed|this\s+posting\s+is\s+no\s+longer\s+available|position\s+has\s+been\s+filled|job\s+not\s+found|role\s+is\s+closed|application\s+window\s+has\s+closed|expired\s+job)",
    re.I,
)
GRAD_CONTEXT_RE = re.compile(
    r"(?:graduat\w*|class\s+of|batch\s+of|expected\s+(?:graduation|completion)|degree\s+in|pursuing.*?(?:in|of)|completing\s+(?:your|their)\s+(?:degree|studies|b\.?tech|b\.?s\.?|m\.?s\.?|mba))\D{0,40}\b(2026|2027|2028|2029|2030)\b",
    re.I,
)
BEFORE_YEAR_RE = re.compile(
    r"\b(?:before|prior\s+to|no\s+later\s+than)\s+(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+)?(2026|2027|2028|2029|2030)\b",
    re.I,
)
PAY_RE = re.compile(
    r"(?:\$\s?\d{2,3}(?:,\d{3})?(?:\s*[-–]\s*\$?\d{2,3}(?:,\d{3})?)?(?:\s*(?:/hr|/hour|per\s+hour|/mo|/month|per\s+month|/yr|/year|k\s*per\s*month))|₹\s?\d{1,3}(?:,\d{2,3})+(?:\s*(?:/mo|/month|per\s+month))?)",
    re.I,
)
COUNTRY_LOCK_RE = re.compile(
    r"\b(united\s+states\s*[-–]?\s*remote|remote\s*[-–,]?\s*(us|usa|u\.s\.|united\s+states|uk|united\s+kingdom|ireland|canada|eu|europe|emea|germany|france|spain|poland|brazil|belgrade|serbia|mexico)|us\s+only|usa\s+only|must\s+be\s+located\s+in\s+the\s+(us|u\.s\.|united\s+states|uk|eu|canada)|u\.?s\.?\s+citizen|security\s+clearance|itar|export\s+control|no\s+sponsorship|cannot\s+sponsor|unable\s+to\s+sponsor|without\s+(visa\s+)?sponsorship|authorized\s+to\s+work\s+in\s+the\s+(u\.?s\.?|united\s+states|uk|eu|canada))\b",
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
    ("excel", 2), ("figma", 2), ("marketing", 2), ("finance", 2), ("sales", 2),
]


def detect_category(title: str, full_text: str) -> str:
    t = title.lower()
    if any(k in t for k in ("ai", "ml", "machine learning", "llm", "deep learning", "nlp", "computer vision", "data", "analytics", "analyst", "bi ")):
        return "AI / Data"
    if any(k in t for k in ("software", "swe", "sde", "developer", "backend", "frontend", "full stack", "fullstack", "devops", "sre", "cloud", "cyber", "security", "qa", "test", "it ")):
        return "Software & IT"
    if any(k in t for k in ("research", "scientist", "physics", "biology", "chemistry", "biotech", "clinical")):
        return "Research / Science"
    if any(k in t for k in ("hardware", "embedded", "firmware", "silicon", "asic", "fpga", "robotics", "mechanical", "electrical", "civil")):
        return "Hardware / Core Eng"
    if any(k in t for k in ("product", "pm ", "program manager", "project manager")):
        return "Product"
    if any(k in t for k in ("design", "ux", "ui", "graphic", "motion", "creative", "video", "animator")):
        return "Design / UX"
    if any(k in t for k in ("marketing", "social media", "content", "copywrit", "brand", "growth", "seo", "communications", "pr ")):
        return "Marketing / Content"
    if any(k in t for k in ("finance", "accounting", "audit", "tax", "investment", "banking", "treasury", "business", "strategy", "sales", "consulting", "supply chain")):
        return "Business / Finance"
    if any(k in t for k in ("hr", "human resources", "recruiter", "recruiting", "talent", "people", "operations", "ops", "admin")):
        return "HR / Operations"
    if any(k in t for k in ("legal", "counsel", "policy", "compliance", "government", "public policy")):
        return "Legal / Policy"
    return "Other"


def fetch_json(url: str, retries: int = 2, backoff: float = 1.5, method: str = "GET", json_body=None, extra_headers=None):
    hdrs = {**HEADERS, **(extra_headers or {})}
    for attempt in range(retries + 1):
        try:
            if method == "POST":
                resp = requests.post(url, headers=hdrs, json=json_body, timeout=TIMEOUT)
            else:
                resp = requests.get(url, headers=hdrs, timeout=TIMEOUT)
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


def load_extra_boards():
    """Loads top verified boards across all 12 keyless ATS systems from storesignalhq/ats-job-boards."""
    extras = {
        "greenhouse": [], "lever": [], "ashby": [], "smartrecruiters": [],
        "workable": [], "recruitee": [], "bamboohr": [], "breezy": [],
        "pinpoint": [], "rippling": [], "personio": [], "teamtailor": [],
    }
    try:
        resp = requests.get(BOARDS_CSV_URL, headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code != 200:
            return extras
        reader = csv.DictReader(io.StringIO(resp.text))
        existing = {k: set(v) for k, v in COMPANIES.items()}
        for row in reader:
            ats = (row.get("ats") or "").strip().lower()
            slug = (row.get("slug") or "").strip()
            if ats in extras and slug and slug not in existing.get(ats, set()):
                if len(extras[ats]) < EXTRA_BOARDS_PER_ATS:
                    extras[ats].append(slug)
                    existing.setdefault(ats, set()).add(slug)
    except requests.RequestException:
        pass
    return extras


def is_job_url_live(url: str) -> bool:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=8, allow_redirects=True)
        if resp.status_code in (404, 410):
            return False
        if resp.status_code == 200:
            snippet = resp.text[:12000]
            if CLOSED_TEXT_RE.search(snippet):
                return False
        return True
    except requests.RequestException:
        return True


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


def is_recent(posted: str) -> bool:
    if not posted or posted == "Unknown":
        return True
    try:
        dt = datetime.strptime(posted[:10], "%Y-%m-%d").replace(tzinfo=IST)
        return (datetime.now(IST) - dt).days <= MAX_AGE_DAYS
    except ValueError:
        return True


def parse_workday_date(posted_str: str) -> str:
    if not posted_str:
        return "Unknown"
    s = posted_str.lower()
    now = datetime.now(IST)
    if "today" in s:
        return now.strftime("%Y-%m-%d")
    if "yesterday" in s:
        return (now - timedelta(days=1)).strftime("%Y-%m-%d")
    m = re.search(r"(\d+)\+?\s*day", s)
    if m:
        return (now - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d")
    return "Unknown"


def score_and_tag(company: str, title: str, location: str, full_text: str):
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
    country_locked = bool(COUNTRY_LOCK_RE.search(loc_lower + " " + combined[:600]))
    has_remote = bool(re.search(r"\b(remote|work\s+from\s+home|anywhere|distributed|global)\b", loc_lower + " " + title.lower()))
    sponsorship_ok = bool(re.search(r"\b(visa\s+sponsorship|sponsorship\s+(is\s+)?available|relocation\s+(support|assistance))\b", combined))

    if is_india_loc:
        eligibility, india_friendly = "India", True
    elif has_remote and not country_locked:
        eligibility, india_friendly = "Remote Global", True
    elif sponsorship_ok and not country_locked:
        eligibility, india_friendly = "Sponsorship / Relocation", True
    elif country_locked:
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

    pay_match = PAY_RE.search(full_text)
    comp = pay_match.group(0).strip() if pay_match else "See posting"

    return {
        "score": score,
        "category": detect_category(title, full_text),
        "skills": matched[:6],
        "is_remote": has_remote,
        "india_friendly": india_friendly,
        "eligibility": eligibility,
        "grad_years": grad_years,
        "batch_fit": batch_fit,
        "comp": comp,
    }


def fetch_jobspy():
    """Scrapes fresh, open internships across LinkedIn, Indeed, Glassdoor & Naukri (no API key)."""
    try:
        from jobspy import scrape_jobs
    except ImportError:
        return [], "JOBSPY (not installed)"

    searches = [
        {"site_name": ["linkedin", "indeed", "glassdoor", "naukri"], "search_term": "intern", "location": "India", "country_indeed": "India"},
        {"site_name": ["linkedin", "indeed"], "search_term": "internship", "location": "Remote", "country_indeed": "USA"},
        {"site_name": ["linkedin", "glassdoor"], "search_term": "summer intern 2027", "location": "United Kingdom", "country_indeed": "UK"},
        {"site_name": ["linkedin", "indeed"], "search_term": "Deloitte OR PwC OR EY OR KPMG intern", "location": "India", "country_indeed": "India"},
    ]
    jobs = []
    for cfg in searches:
        try:
            df = scrape_jobs(
                site_name=cfg["site_name"],
                search_term=cfg["search_term"],
                location=cfg["location"],
                country_indeed=cfg["country_indeed"],
                job_type="internship",
                hours_old=168,
                results_wanted=25,
                verbose=0,
            )
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                title = str(row.get("title") or "").strip()
                url = str(row.get("job_url") or "").strip()
                if not title or not url:
                    continue
                company = str(row.get("company") or "Unknown").strip()
                loc = str(row.get("location") or cfg["location"]).strip()
                if row.get("is_remote") and "remote" not in loc.lower():
                    loc = f"{loc} (Remote)"
                posted_raw = row.get("date_posted")
                posted = str(posted_raw)[:10] if posted_raw else datetime.now(IST).strftime("%Y-%m-%d")
                desc = strip_html(str(row.get("description") or ""))
                meta = score_and_tag(company, title, loc, desc or f"{company} {title} {loc}")
                clean_id = re.sub(r"\W+", "", url)[-18:]
                jobs.append({
                    "id": f"jsy-{clean_id}",
                    "company": company,
                    "title": title,
                    "location": loc,
                    "ats": str(row.get("site") or "JobSpy").title(),
                    "url": url,
                    "posted": posted,
                    "snippet": (desc[:260] + ("..." if len(desc) > 260 else "")) if desc else f"Live listing via {row.get('site', 'JobSpy')} ({loc}).",
                    **meta,
                })
        except Exception:
            continue
    return jobs, None


def fetch_amazon():
    jobs = []
    for offset in (0, 50):
        url = (
            "https://www.amazon.jobs/en/search.json"
            f"?offset={offset}&result_limit=50&sort=recent&category_type=studentprograms"
            "&base_query=intern"
        )
        data, err = fetch_json(url)
        if err or not isinstance(data, dict):
            return jobs, (f"AMAZON ({err})" if not jobs else None)
        items = data.get("jobs") or []
        if not items:
            break
        for item in items:
            title = item.get("title", "")
            if not INTERN_RE.search(title):
                continue
            loc = item.get("normalized_location") or item.get("location") or "Unspecified"
            posted_raw = item.get("posted_date", "")
            posted = "Unknown"
            if posted_raw:
                try:
                    posted = datetime.strptime(posted_raw.strip(), "%B %d, %Y").strftime("%Y-%m-%d")
                except ValueError:
                    pass
            if not is_recent(posted):
                continue
            desc = strip_html((item.get("description_short") or "") + " " + (item.get("basic_qualifications") or ""))
            meta = score_and_tag("Amazon", title, loc, desc)
            job_path = item.get("job_path", "")
            job_url = f"https://www.amazon.jobs{job_path}" if job_path.startswith("/") else job_path
            jobs.append({
                "id": f"amz-{item.get('id_icims') or item.get('id')}",
                "company": "Amazon",
                "title": title,
                "location": loc,
                "ats": "Amazon",
                "url": job_url,
                "posted": posted,
                "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
                **meta,
            })
        if len(items) < 50:
            break
    return jobs, None


def fetch_microsoft():
    jobs = []
    for page in (1, 2):
        url = (
            "https://gcsservices.careers.microsoft.com/search/api/v1/search"
            f"?q=intern&pg={page}&pgSz=20&o=Recent&flt=true"
        )
        data, err = fetch_json(url)
        if err or not isinstance(data, dict):
            return jobs, (f"MICROSOFT ({err})" if not jobs else None)
        op_result = data.get("operationResult") or {}
        items = (op_result.get("result") or {}).get("jobs") or []
        if not items:
            break
        for item in items:
            title = item.get("title", "")
            if not INTERN_RE.search(title):
                continue
            props = item.get("properties") or {}
            locs = props.get("locations") or []
            loc = ", ".join(locs[:2]) if isinstance(locs, list) and locs else (props.get("primaryLocation") or "Unspecified")
            posted = (item.get("postingDate") or "")[:10] or "Unknown"
            if not is_recent(posted):
                continue
            desc = strip_html(props.get("description") or "")
            job_id = item.get("jobId")
            meta = score_and_tag("Microsoft", title, loc, desc or title)
            jobs.append({
                "id": f"msft-{job_id}",
                "company": "Microsoft",
                "title": title,
                "location": loc,
                "ats": "Microsoft",
                "url": f"https://jobs.careers.microsoft.com/global/en/job/{job_id}",
                "posted": posted,
                "snippet": (desc[:260] + ("..." if len(desc) > 260 else "")) if desc else f"Direct Microsoft Careers posting ({loc}).",
                **meta,
            })
        if len(items) < 20:
            break
    return jobs, None


def fetch_jsearch():
    api_key = os.getenv("RAPIDAPI_KEY")
    if not api_key:
        return [], None
    jobs = []
    queries = [
        "intern 2027",
        "internship remote OR india",
        "Deloitte OR PwC OR EY OR KPMG intern",
        "Google OR Apple OR Meta intern 2027",
    ]
    headers = {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
    }
    for q in queries:
        url = "https://jsearch.p.rapidapi.com/search"
        resp_data, err = fetch_json(
            f"{url}?query={requests.utils.quote(q)}&page=1&num_pages=1&date_posted=month",
            retries=1,
            extra_headers=headers,
        )
        if err or not isinstance(resp_data, dict):
            continue
        for item in resp_data.get("data") or []:
            title = item.get("job_title", "")
            if not INTERN_RE.search(title):
                continue
            company = item.get("employer_name", "Unknown")
            city = item.get("job_city") or ""
            country = item.get("job_country") or ""
            is_rem = bool(item.get("job_is_remote"))
            loc_parts = [p for p in [city, country] if p]
            loc = ", ".join(loc_parts) or "Unspecified"
            if is_rem and "remote" not in loc.lower():
                loc = f"{loc} (Remote)"
            posted_ts = item.get("job_posted_at_timestamp")
            posted = datetime.fromtimestamp(posted_ts, tz=IST).strftime("%Y-%m-%d") if isinstance(posted_ts, (int, float)) else "Unknown"
            if not is_recent(posted):
                continue
            desc = strip_html(item.get("job_description") or "")
            apply_url = item.get("job_apply_link") or item.get("job_google_link") or ""
            meta = score_and_tag(company, title, loc, desc or title)
            jobs.append({
                "id": f"js-{item.get('job_id', '')[:20]}",
                "company": company,
                "title": title,
                "location": loc,
                "ats": "GlobalSearch",
                "url": apply_url,
                "posted": posted,
                "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
                **meta,
            })
    return jobs, None


def fetch_arbeitnow():
    jobs = []
    for page in (1, 2):
        data, err = fetch_json(f"https://www.arbeitnow.com/api/job-board-api?page={page}")
        if err or not isinstance(data, dict):
            break
        for item in data.get("data") or []:
            title = item.get("title", "")
            if not INTERN_RE.search(title):
                continue
            company = item.get("company_name", "Unknown")
            loc = item.get("location") or "Unspecified"
            if item.get("remote") and "remote" not in loc.lower():
                loc = f"{loc} (Remote)"
            ts = item.get("created_at")
            posted = datetime.fromtimestamp(ts, tz=IST).strftime("%Y-%m-%d") if isinstance(ts, (int, float)) else "Unknown"
            if not is_recent(posted):
                continue
            desc = strip_html(item.get("description") or "")
            meta = score_and_tag(company, title, loc, desc or title)
            jobs.append({
                "id": f"arb-{item.get('slug', '')[:24]}",
                "company": company,
                "title": title,
                "location": loc,
                "ats": "Arbeitnow",
                "url": item.get("url", ""),
                "posted": posted,
                "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
                **meta,
            })
    return jobs, None


def fetch_remotive():
    data, err = fetch_json("https://remotive.com/api/remote-jobs?limit=100")
    if err or not isinstance(data, dict):
        return [], f"REMOTIVE ({err})"
    jobs = []
    for item in data.get("jobs") or []:
        title = item.get("title", "")
        if not INTERN_RE.search(title):
            continue
        company = item.get("company_name", "Unknown")
        loc = item.get("candidate_required_location") or "Remote Worldwide"
        posted = (item.get("publication_date") or "")[:10] or "Unknown"
        if not is_recent(posted):
            continue
        desc = strip_html(item.get("description") or "")
        meta = score_and_tag(company, title, loc, desc or title)
        jobs.append({
            "id": f"rem-{item.get('id')}",
            "company": company,
            "title": title,
            "location": loc,
            "ats": "Remotive",
            "url": item.get("url", ""),
            "posted": posted,
            "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
            **meta,
        })
    return jobs, None


def fetch_themuse():
    jobs = []
    for page in (0, 1, 2):
        data, err = fetch_json(f"https://www.themuse.com/api/public/jobs?level=Internship&page={page}")
        if err or not isinstance(data, dict):
            break
        for item in data.get("results") or []:
            title = item.get("name", "")
            company = (item.get("company") or {}).get("name", "Unknown")
            locs = [x.get("name") for x in (item.get("locations") or []) if x.get("name")]
            loc = ", ".join(locs[:2]) or "Unspecified"
            posted = (item.get("publication_date") or "")[:10] or "Unknown"
            if not is_recent(posted):
                continue
            desc = strip_html(item.get("contents") or "")
            meta = score_and_tag(company, title, loc, desc or title)
            jobs.append({
                "id": f"muse-{item.get('id')}",
                "company": company,
                "title": title,
                "location": loc,
                "ats": "TheMuse",
                "url": (item.get("refs") or {}).get("landing_page", ""),
                "posted": posted,
                "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
                **meta,
            })
    return jobs, None


def fetch_jobicy():
    data, err = fetch_json("https://jobicy.com/api/v2/remote-jobs?count=50&tag=intern")
    if err or not isinstance(data, dict):
        return [], None
    jobs = []
    for item in data.get("jobs") or []:
        title = item.get("jobTitle", "")
        if not INTERN_RE.search(title):
            continue
        company = item.get("companyName", "Unknown")
        loc = item.get("jobGeo") or "Remote"
        posted = (item.get("pubDate") or "")[:10] or "Unknown"
        desc = strip_html(item.get("jobDescription") or "")
        meta = score_and_tag(company, title, loc, desc or title)
        jobs.append({
            "id": f"jbc-{item.get('id')}",
            "company": company,
            "title": title,
            "location": loc,
            "ats": "Jobicy",
            "url": item.get("url", ""),
            "posted": posted,
            "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
            **meta,
        })
    return jobs, None


def fetch_remoteok():
    data, err = fetch_json("https://remoteok.com/api")
    if err or not isinstance(data, list):
        return [], None
    jobs = []
    for item in data[1:]:
        if not isinstance(item, dict):
            continue
        title = item.get("position", "")
        if not INTERN_RE.search(title):
            continue
        company = item.get("company", "Unknown")
        loc = item.get("location") or "Remote Worldwide"
        posted = (item.get("date") or "")[:10] or "Unknown"
        if not is_recent(posted):
            continue
        desc = strip_html(item.get("description") or "")
        meta = score_and_tag(company, title, loc, desc or title)
        jobs.append({
            "id": f"rok-{item.get('id')}",
            "company": company,
            "title": title,
            "location": loc,
            "ats": "RemoteOK",
            "url": item.get("url") or item.get("apply_url") or "",
            "posted": posted,
            "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
            **meta,
        })
    return jobs, None


def fetch_greenhouse(slug: str):
    data, err = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true&pay_transparency=true")
    if err or not isinstance(data, dict):
        return [], f"GH:{slug} ({err})"
    jobs = []
    comp_name = slug.replace("-", " ").title()
    for item in data.get("jobs", []):
        title = item.get("title", "")
        posted = (item.get("updated_at") or "")[:10] or "Unknown"
        if not INTERN_RE.search(title) or not is_recent(posted):
            continue
        loc = (item.get("location") or {}).get("name", "Unspecified")
        desc = strip_html(item.get("content", ""))
        meta = score_and_tag(comp_name, title, loc, desc)
        jobs.append({
            "id": f"gh-{slug}-{item.get('id')}",
            "company": comp_name,
            "title": title,
            "location": loc,
            "ats": "Greenhouse",
            "url": item.get("absolute_url", ""),
            "posted": posted,
            "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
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
    comp_name = slug.replace("-", " ").title()
    for item in data:
        title = item.get("text", "")
        created_ms = item.get("createdAt")
        posted = datetime.fromtimestamp(created_ms / 1000, tz=IST).strftime("%Y-%m-%d") if isinstance(created_ms, (int, float)) else "Unknown"
        if not INTERN_RE.search(title) or not is_recent(posted):
            continue
        cats = item.get("categories") or {}
        loc = cats.get("location") or item.get("workplaceType") or "Unspecified"
        desc = strip_html(
            (item.get("descriptionPlain") or item.get("description") or "")
            + " "
            + " ".join(x.get("text", "") + " " + x.get("content", "") for x in (item.get("lists") or []))
        )
        meta = score_and_tag(comp_name, title, loc, desc)
        jobs.append({
            "id": f"lv-{slug}-{item.get('id')}",
            "company": comp_name,
            "title": title,
            "location": loc,
            "ats": "Lever",
            "url": item.get("hostedUrl", ""),
            "posted": posted,
            "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
            **meta,
        })
    return jobs, None


def fetch_ashby(slug: str):
    data, err = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
    if err or not isinstance(data, dict):
        return [], f"AB:{slug} ({err})"
    jobs = []
    comp_name = slug.replace("-", " ").title()
    for item in data.get("jobs", []):
        if item.get("isListed") is False:
            continue
        title = item.get("title", "")
        posted = (item.get("publishedAt") or "")[:10] or "Unknown"
        if not INTERN_RE.search(title) or not is_recent(posted):
            continue
        loc = item.get("location") or "Unspecified"
        if item.get("isRemote") and "remote" not in loc.lower():
            loc = f"{loc} (Remote)"
        desc = strip_html(item.get("descriptionPlain") or item.get("descriptionHtml") or "")
        meta = score_and_tag(comp_name, title, loc, desc)
        comp_obj = item.get("compensation") or {}
        if comp_obj.get("compensationTierSummary"):
            meta["comp"] = comp_obj["compensationTierSummary"]
        jobs.append({
            "id": f"ab-{slug}-{item.get('id')}",
            "company": comp_name,
            "title": title,
            "location": loc,
            "ats": "Ashby",
            "url": item.get("jobUrl", ""),
            "posted": posted,
            "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
            **meta,
        })
    return jobs, None


def fetch_smartrecruiters(slug: str):
    jobs = []
    offset, limit, max_pages = 0, 100, 3
    for _ in range(max_pages):
        data, err = fetch_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit={limit}&offset={offset}")
        if err or not isinstance(data, dict):
            return jobs, (f"SR:{slug} ({err})" if not jobs else None)
        content = data.get("content", [])
        if not content:
            break
        for item in content:
            title = item.get("name", "")
            posted = (item.get("releasedDate") or "")[:10] or "Unknown"
            if not INTERN_RE.search(title) or not is_recent(posted):
                continue
            loc_obj = item.get("location") or {}
            loc = ", ".join(filter(None, [loc_obj.get("city"), loc_obj.get("country")])) or "Unspecified"
            if loc_obj.get("remote"):
                loc = f"{loc} (Remote)"
            job_id = item.get("id")
            desc = ""
            detail, d_err = fetch_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{job_id}")
            if not d_err and isinstance(detail, dict):
                sections = (detail.get("jobAd") or {}).get("sections") or {}
                raw_desc = " ".join((s or {}).get("text", "") for s in sections.values() if isinstance(s, dict))
                desc = strip_html(raw_desc)
            meta = score_and_tag(slug, title, loc, desc or title)
            jobs.append({
                "id": f"sr-{slug}-{job_id}",
                "company": slug,
                "title": title,
                "location": loc,
                "ats": "SmartRecruiters",
                "url": f"https://jobs.smartrecruiters.com/{slug}/{job_id}",
                "posted": posted,
                "snippet": (desc[:260] + ("..." if len(desc) > 260 else "")) if desc else f"Direct SmartRecruiters posting at {slug} ({loc}).",
                **meta,
            })
        if len(content) < limit:
            break
        offset += limit
    return jobs, None


def fetch_workday(entry):
    tenant, wd_host, site = entry
    base = f"https://{tenant}.{wd_host}.myworkdayjobs.com"
    list_url = f"{base}/wday/cxs/{tenant}/{site}/jobs"
    jobs = []
    limit, max_pages = 20, 5
    comp_name = tenant.title()

    for page in range(max_pages):
        payload = {"appliedFacets": {}, "limit": limit, "offset": page * limit, "searchText": "intern"}
        data, err = fetch_json(list_url, method="POST", json_body=payload)
        if err or not isinstance(data, dict):
            return jobs, (f"WD:{tenant} ({err})" if not jobs else None)
        postings = data.get("jobPostings", [])
        if not postings:
            break
        for item in postings:
            title = item.get("title", "")
            posted = parse_workday_date(item.get("postedOn", ""))
            if not INTERN_RE.search(title) or not is_recent(posted):
                continue
            loc = item.get("locationsText") or "Unspecified"
            ext_path = item.get("externalPath", "")
            job_url = f"{base}/{site}{ext_path}" if ext_path else base
            desc = ""
            if ext_path:
                detail, d_err = fetch_json(f"{base}/wday/cxs/{tenant}/{site}{ext_path}")
                if not d_err and isinstance(detail, dict):
                    desc = strip_html((detail.get("jobPostingInfo") or {}).get("jobDescription", ""))
            meta = score_and_tag(comp_name, title, loc, desc or title)
            clean_path = re.sub(r"\W+", "", ext_path)[-16:]
            jobs.append({
                "id": f"wd-{tenant}-{clean_path}",
                "company": comp_name,
                "title": title,
                "location": loc,
                "ats": "Workday",
                "url": job_url,
                "posted": posted,
                "snippet": (desc[:260] + ("..." if len(desc) > 260 else "")) if desc else f"Direct Workday posting at {comp_name} ({loc}).",
                **meta,
            })
        if len(postings) < limit:
            break
    return jobs, None


def fetch_workable(slug: str):
    data, err = fetch_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true")
    if err or not isinstance(data, dict):
        return [], f"WB:{slug} ({err})"
    jobs = []
    comp_name = data.get("name") or slug.replace("-", " ").title()
    for item in data.get("jobs") or []:
        title = item.get("title", "")
        posted = (item.get("published_on") or "")[:10] or "Unknown"
        if not INTERN_RE.search(title) or not is_recent(posted):
            continue
        loc = ", ".join(filter(None, [item.get("city"), item.get("country")])) or "Unspecified"
        if item.get("telecommuting") and "remote" not in loc.lower():
            loc = f"{loc} (Remote)"
        desc = strip_html(item.get("description") or "")
        meta = score_and_tag(comp_name, title, loc, desc or title)
        jobs.append({
            "id": f"wb-{slug}-{item.get('shortcode', '')}",
            "company": comp_name,
            "title": title,
            "location": loc,
            "ats": "Workable",
            "url": item.get("url") or f"https://apply.workable.com/{slug}/",
            "posted": posted,
            "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
            **meta,
        })
    return jobs, None


def fetch_recruitee(slug: str):
    data, err = fetch_json(f"https://{slug}.recruitee.com/api/offers/")
    if err or not isinstance(data, dict):
        return [], f"RC:{slug} ({err})"
    jobs = []
    for item in data.get("offers") or []:
        title = item.get("title", "")
        posted = (item.get("published_at") or "")[:10] or "Unknown"
        if not INTERN_RE.search(title) or not is_recent(posted):
            continue
        comp_name = item.get("company_name") or slug.replace("-", " ").title()
        loc = item.get("location") or "Unspecified"
        if item.get("remote") and "remote" not in loc.lower():
            loc = f"{loc} (Remote)"
        desc = strip_html(item.get("description") or "")
        meta = score_and_tag(comp_name, title, loc, desc or title)
        jobs.append({
            "id": f"rc-{slug}-{item.get('id')}",
            "company": comp_name,
            "title": title,
            "location": loc,
            "ats": "Recruitee",
            "url": item.get("careers_url") or "",
            "posted": posted,
            "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
            **meta,
        })
    return jobs, None


def fetch_bamboohr(slug: str):
    data, err = fetch_json(f"https://{slug}.bamboohr.com/careers/list")
    if err or not isinstance(data, dict):
        return [], f"BB:{slug} ({err})"
    jobs = []
    comp_name = slug.replace("-", " ").title()
    for item in data.get("result") or []:
        title = item.get("jobOpeningName", "")
        if not INTERN_RE.search(title):
            continue
        loc_obj = item.get("location") or {}
        loc = ", ".join(filter(None, [loc_obj.get("city"), loc_obj.get("state"), loc_obj.get("country")])) or "Unspecified"
        if item.get("isRemote") and "remote" not in loc.lower():
            loc = f"{loc} (Remote)"
        job_id = item.get("id")
        meta = score_and_tag(comp_name, title, loc, f"{comp_name} {title} {loc}")
        jobs.append({
            "id": f"bb-{slug}-{job_id}",
            "company": comp_name,
            "title": title,
            "location": loc,
            "ats": "BambooHR",
            "url": f"https://{slug}.bamboohr.com/careers/{job_id}",
            "posted": "Unknown",
            "snippet": f"Direct BambooHR posting at {comp_name} ({loc}).",
            **meta,
        })
    return jobs, None


def fetch_breezy(slug: str):
    data, err = fetch_json(f"https://{slug}.breezy.hr/json")
    if err or not isinstance(data, list):
        return [], f"BZ:{slug} ({err})"
    jobs = []
    for item in data:
        title = item.get("name", "")
        posted = (item.get("published_date") or "")[:10] or "Unknown"
        if not INTERN_RE.search(title) or not is_recent(posted):
            continue
        comp_name = (item.get("company") or {}).get("name") or slug.replace("-", " ").title()
        loc = (item.get("location") or {}).get("name") or "Unspecified"
        meta = score_and_tag(comp_name, title, loc, f"{comp_name} {title} {loc}")
        jobs.append({
            "id": f"bz-{slug}-{item.get('id')}",
            "company": comp_name,
            "title": title,
            "location": loc,
            "ats": "Breezy",
            "url": item.get("url") or "",
            "posted": posted,
            "snippet": f"Direct Breezy HR posting at {comp_name} ({loc}).",
            **meta,
        })
    return jobs, None


def fetch_pinpoint(slug: str):
    data, err = fetch_json(f"https://{slug}.pinpointhq.com/postings.json")
    if err or not isinstance(data, dict):
        return [], f"PP:{slug} ({err})"
    jobs = []
    comp_name = slug.replace("-", " ").title()
    for item in data.get("data") or []:
        title = item.get("title", "")
        if not INTERN_RE.search(title):
            continue
        loc = ((item.get("location") or {}).get("name")) or "Unspecified"
        desc = strip_html(item.get("description") or "")
        meta = score_and_tag(comp_name, title, loc, desc or title)
        jobs.append({
            "id": f"pp-{slug}-{item.get('id')}",
            "company": comp_name,
            "title": title,
            "location": loc,
            "ats": "Pinpoint",
            "url": item.get("url") or "",
            "posted": "Unknown",
            "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
            **meta,
        })
    return jobs, None


def fetch_rippling(slug: str):
    data, err = fetch_json(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs")
    if err or not isinstance(data, list):
        return [], f"RP:{slug} ({err})"
    jobs = []
    comp_name = slug.replace("-", " ").title()
    for item in data:
        title = item.get("name", "")
        if not INTERN_RE.search(title):
            continue
        loc = (item.get("workLocation") or {}).get("label") or "Unspecified"
        meta = score_and_tag(comp_name, title, loc, f"{comp_name} {title} {loc}")
        jobs.append({
            "id": f"rp-{slug}-{item.get('uuid', '')[:12]}",
            "company": comp_name,
            "title": title,
            "location": loc,
            "ats": "Rippling",
            "url": item.get("url") or "",
            "posted": "Unknown",
            "snippet": f"Direct Rippling posting at {comp_name} ({loc}).",
            **meta,
        })
    return jobs, None


def fetch_personio(slug: str):
    jobs = []
    comp_name = slug.replace("-", " ").title()
    try:
        resp = requests.get(f"https://{slug}.jobs.personio.de/xml", headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code != 200:
            return [], f"PR:{slug} ({resp.status_code})"
        root = ET.fromstring(resp.text)
        for pos in root.findall("position"):
            title = (pos.findtext("name") or "").strip()
            if not INTERN_RE.search(title):
                continue
            pid = (pos.findtext("id") or "").strip()
            loc = (pos.findtext("office") or "Unspecified").strip()
            meta = score_and_tag(comp_name, title, loc, f"{comp_name} {title} {loc}")
            jobs.append({
                "id": f"pr-{slug}-{pid}",
                "company": comp_name,
                "title": title,
                "location": loc,
                "ats": "Personio",
                "url": f"https://{slug}.jobs.personio.de/job/{pid}",
                "posted": "Unknown",
                "snippet": f"Direct Personio posting at {comp_name} ({loc}).",
                **meta,
            })
    except Exception:
        return [], f"PR:{slug} (xml_err)"
    return jobs, None


def fetch_teamtailor(slug: str):
    jobs = []
    comp_name = slug.replace("-", " ").title()
    try:
        resp = requests.get(f"https://{slug}.teamtailor.com/jobs.rss", headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code != 200:
            return [], f"TT:{slug} ({resp.status_code})"
        root = ET.fromstring(resp.text)
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            if not INTERN_RE.search(title):
                continue
            link = (item.findtext("link") or "").strip()
            desc = strip_html(item.findtext("description") or "")
            meta = score_and_tag(comp_name, title, "Unspecified", desc or title)
            jobs.append({
                "id": f"tt-{slug}-{re.sub(r'[^a-zA-Z0-9]', '', link)[-12:]}",
                "company": comp_name,
                "title": title,
                "location": "See posting",
                "ats": "Teamtailor",
                "url": link,
                "posted": "Unknown",
                "snippet": desc[:260] + ("..." if len(desc) > 260 else ""),
                **meta,
            })
    except Exception:
        return [], f"TT:{slug} (rss_err)"
    return jobs, None


def fetch_community_feed(entry):
    source_name, raw_url = entry
    data, err = fetch_json(raw_url)
    if err or not isinstance(data, list):
        return [], f"FEED:{source_name} ({err})"
    jobs = []
    for item in data:
        if not item.get("active", True):
            continue
        title = item.get("title", "")
        if not INTERN_RE.search(title):
            continue
        company = item.get("company_name") or item.get("company") or source_name
        locations = item.get("locations") or item.get("location") or []
        loc = ", ".join(locations[:3]) if isinstance(locations, list) else str(locations or "Unspecified")
        url = item.get("url", "")
        ts = item.get("date_posted") or item.get("date_updated")
        posted = datetime.fromtimestamp(ts, tz=IST).strftime("%Y-%m-%d") if isinstance(ts, (int, float)) else "Unknown"
        if not is_recent(posted):
            continue
        meta = score_and_tag(company, title, loc, f"{title} {company} {loc}")
        clean_company = re.sub(r"\W+", "", company.lower())
        clean_title = re.sub(r"\W+", "", title.lower())[:18]
        jobs.append({
            "id": f"cf-{clean_company}-{clean_title}",
            "company": company,
            "title": title,
            "location": loc,
            "ats": "BigTechFeed",
            "url": url,
            "posted": posted,
            "snippet": f"Verified listing from {source_name} ({loc}).",
            **meta,
        })
    return jobs, None


def notify_telegram(new_jobs):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id or not new_jobs:
        return
    lines = ["🚀 *New Worldwide Internships*"]
    for j in new_jobs[:12]:
        lines.append(f"• [{j['company']} — {j['title']}]({j['url']})\n  _{j['category']} | {j['eligibility']} | {j['batch_fit']}_")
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

    prev_seen = {}
    pages_url = os.getenv("PAGES_JOBS_URL", "")
    if pages_url:
        prev_data, err = fetch_json(f"{pages_url}?t={int(time.time())}", retries=1)
        if not err and isinstance(prev_data, dict):
            for j in prev_data.get("jobs", []):
                prev_seen[j["id"]] = j.get("first_seen", "")

    extras = load_extra_boards()

    tasks, all_jobs, errors = [], [], []
    with ThreadPoolExecutor(max_workers=12) as pool:
        tasks.append(pool.submit(fetch_jobspy))
        tasks.append(pool.submit(fetch_amazon))
        tasks.append(pool.submit(fetch_microsoft))
        tasks.append(pool.submit(fetch_jsearch))
        tasks.append(pool.submit(fetch_arbeitnow))
        tasks.append(pool.submit(fetch_remotive))
        tasks.append(pool.submit(fetch_themuse))
        tasks.append(pool.submit(fetch_jobicy))
        tasks.append(pool.submit(fetch_remoteok))

        fn_map = {
            "greenhouse": fetch_greenhouse,
            "lever": fetch_lever,
            "ashby": fetch_ashby,
            "smartrecruiters": fetch_smartrecruiters,
            "workday": fetch_workday,
            "workable": fetch_workable,
            "recruitee": fetch_recruitee,
            "bamboohr": fetch_bamboohr,
            "breezy": fetch_breezy,
            "pinpoint": fetch_pinpoint,
            "rippling": fetch_rippling,
            "personio": fetch_personio,
            "teamtailor": fetch_teamtailor,
        }
        for ats, entries in COMPANIES.items():
            for entry in entries:
                tasks.append(pool.submit(fn_map[ats], entry))
        for ats, slugs in extras.items():
            for slug in slugs:
                tasks.append(pool.submit(fn_map[ats], slug))

        for feed in COMMUNITY_FEEDS:
            tasks.append(pool.submit(fetch_community_feed, feed))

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
        unique_jobs.append(job)

    to_check = [
        j for j in unique_jobs
        if j["ats"] in ("BigTechFeed", "GlobalSearch", "Arbeitnow", "Remotive", "TheMuse", "Jobicy", "RemoteOK")
    ]
    closed_ids = set()
    if to_check:
        with ThreadPoolExecutor(max_workers=10) as pool:
            future_map = {pool.submit(is_job_url_live, j["url"]): j["id"] for j in to_check}
            for fut in as_completed(future_map):
                try:
                    if not fut.result():
                        closed_ids.add(future_map[fut])
                except Exception:
                    pass

    live_jobs = [j for j in unique_jobs if j["id"] not in closed_ids]

    for job in live_jobs:
        fs_str = prev_seen.get(job["id"]) or now_iso
        job["first_seen"] = fs_str
        try:
            fs_dt = datetime.fromisoformat(fs_str)
            if fs_dt.tzinfo is None:
                fs_dt = fs_dt.replace(tzinfo=IST)
            job["is_new"] = bool(prev_seen) and fs_dt >= cutoff_24h
        except ValueError:
            job["is_new"] = False

    live_jobs.sort(key=lambda j: (j["is_new"], j["india_friendly"], j["score"], j["posted"]), reverse=True)

    new_priority = [j for j in live_jobs if j["is_new"] and (j["india_friendly"] or "2029" in j["grad_years"])]
    notify_telegram(new_priority)

    print(f"Fetched {len(live_jobs)} open internships (removed {len(closed_ids)} closed/dead links) across {len(tasks)} sources.")
    if errors:
        print("DEAD_SLUGS_TO_REMOVE: " + json.dumps(sorted(errors)))

    if not live_jobs:
        raise SystemExit("WARNING: 0 jobs fetched; aborting deploy so previous live site stays intact.")

    payload = {
        "updated_at": now_dt.strftime("%Y-%m-%d %H:%M IST"),
        "total": len(live_jobs),
        "boards_checked": len(tasks),
        "boards_skipped": len(errors),
        "skipped_sample": errors[:15],
        "jobs": live_jobs,
    }
    os.makedirs("dist", exist_ok=True)
    with open("dist/jobs.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
