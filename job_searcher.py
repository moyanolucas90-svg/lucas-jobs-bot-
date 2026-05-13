import os
from apify_client import ApifyClient
from urllib.parse import quote


APIFY_ACTOR_ID = "curious_coder/linkedin-jobs-scraper"


def build_linkedin_url(keywords: str, location: str = "", remote: bool = True) -> str:
    base = "https://www.linkedin.com/jobs/search/?"
    params = f"keywords={quote(keywords)}"
    if location:
        params += f"&location={quote(location)}"
    if remote:
        params += "&f_WT=2"
    params += "&position=1&pageNum=0"
    return base + params


def build_search_urls(cv_data: dict, mode: str = "latam") -> list[str]:
    manual_query = cv_data.get("manual_query")
    skills = cv_data.get("skills", [])
    titles = cv_data.get("job_titles", [])

    queries = []

    if manual_query:
        queries.append(manual_query)
    else:
        queries.append(" ".join(skills[:5]) if skills else "developer")
        if titles:
            for t in titles[:2]:
                queries.append(t.strip()[:60])

    if mode == "argentina":
        locations = ["Argentina"]
    else:
        locations = ["Argentina", "Latin America"]

    urls = []
    for q in queries:
        for loc in locations:
            urls.append(build_linkedin_url(q, loc, remote=True))

    return urls


def search_jobs(cv_data: dict, mode: str = "latam", max_results: int = 30) -> list[dict]:
    token = os.getenv("APIFY_TOKEN")
    if not token:
        raise ValueError("APIFY_TOKEN not set")

    client = ApifyClient(token)
    urls = build_search_urls(cv_data, mode)

    all_jobs = []
    seen_ids = set()
    dataset_ids = set()

    for url in urls[:4]:
        run_input = {
            "urls": [url],
            "count": max_results,
        }
        try:
            run = client.actor(APIFY_ACTOR_ID).call(run_input=run_input)
            dataset_id = run.get("defaultDatasetId")
            if not dataset_id or dataset_id in dataset_ids:
                continue
            dataset_ids.add(dataset_id)
            for item in client.dataset(dataset_id).iterate_items():
                job_id = str(item.get("id", ""))
                if job_id and job_id not in seen_ids:
                    seen_ids.add(job_id)
                    all_jobs.append(item)
        except Exception as e:
            print(f"Error con URL {url}: {e}")
            continue

        if len(all_jobs) >= max_results:
            break

    return all_jobs[:max_results]


PORTUGUESE_WORDS = {"português", "portuguese", "portugués", "portugues", "falar português", "portuguese speaking"}
FRENCH_WORDS = {"francés", "français", "french", "france", "fluent french", "french speaking", "francophone"}
HYBRID_WORDS = {"híbrido", "hibrido", "presencial", "ir a la oficina", "en la oficina",
                "asistencia presencial", "asistir a la oficina", "hybrid", "onsite",
                "on-site", "presencialidad", "modalidad híbrida", "modalidad presencial",
                "trabajo presencial", "días en la oficina"}

ALLOWED_ZONES = {
    "argentina", "latin america", "latinoamérica", "latinoamerica",
    "chile", "uruguay", "colombia", "perú", "peru", "méxico", "mexico",
    "chile", "brasil", "brazil",
    "costa rica", "panamá", "panama", "ecuador", "bolivia", "paraguay",
    "venezuela", "guatemala", "honduras", "el salvador", "nicaragua",
    "república dominicana", "republica dominicana", "dominican republic",
    "puerto rico",
    "américa latina", "america latina",
}

BLOCKED_ZONES = {
    "united states", "usa", "ee.uu.", "estados unidos",
    "canada", "canadá",
    "united kingdom", "uk", "england", "inglaterra", "reino unido",
    "europe", "europa", "spain", "españa", "germany", "alemania",
    "france", "francia", "italy", "italia", "netherlands", "países bajos",
    "australia", "new zealand", "japan", "japón",
    "china", "india", "singapore",
}


def filter_jobs(jobs: list[dict]) -> list[dict]:
    REMOTE_WORDS = {"remote", "remoto", "work from home", "home office",
                    "trabajo remoto", "100% remoto", "fully remote",
                    "trabajo 100% remoto", "trabajo desde casa",
                    "trabajo en remoto", "posición remota"}

    filtered = []
    for job in jobs:
        title = (job.get("title", "") or "").lower()
        desc = (job.get("descriptionText", "") or "").lower()
        location = (job.get("location", "") or "").lower()
        combined = f"{title} {desc} {location}"

        has_portuguese = any(w in combined for w in PORTUGUESE_WORDS)
        has_french = any(w in combined for w in FRENCH_WORDS)
        has_hybrid = any(w in combined for w in HYBRID_WORDS)
        is_brazil = any(w in location for w in ["brasil", "brazil", "são paulo", "rio de janeiro"])

        if has_portuguese or has_french or has_hybrid or is_brazil:
            continue

        is_allowed_zone = any(z in location for z in ALLOWED_ZONES)
        is_blocked_zone = any(z in location for z in BLOCKED_ZONES)
        if is_blocked_zone and not is_allowed_zone:
            continue

        work_remote = job.get("workRemoteAllowed")
        workplace_types = job.get("workplaceTypes") or []
        is_remote_field = work_remote is True or any("remote" in (wt or "").lower() for wt in workplace_types)
        is_remote_text = any(w in combined for w in REMOTE_WORDS)

        if not is_remote_field and not is_remote_text:
            continue

        filtered.append(job)
    return filtered


def calculate_match(job: dict, cv_data: dict) -> dict:
    user_skills = set(s.lower() for s in cv_data.get("skills", []))
    user_seniority = (cv_data.get("seniority") or "").lower()

    title = (job.get("title", "") or "").lower()
    desc = (job.get("descriptionText", "") or "").lower()
    combined = f"{title} {desc}"

    total = len(user_skills)
    matched = [s for s in user_skills if s in combined]
    match_count = len(matched)

    score_map = {0: 5, 1: 35, 2: 50, 3: 65, 4: 75, 5: 82}
    base = score_map.get(match_count, min(85 + (match_count - 5) * 3, 100))

    if total > 0 and match_count / max(total, 1) > 0.5:
        base = min(base + 10, 100)

    job_seniority = (job.get("seniorityLevel") or "").lower()
    seniority_match = (
        not user_seniority
        or not job_seniority
        or user_seniority in job_seniority
        or job_seniority in user_seniority
    )

    final_score = base
    if not seniority_match and final_score > 40:
        final_score -= 20
    if match_count >= 3:
        final_score = min(final_score + 5, 100)
    final_score = max(final_score, 5)

    if final_score >= 80:
        level = "excellent"
        emoji = "😁"
    elif final_score >= 60:
        level = "good"
        emoji = "😊"
    elif final_score >= 40:
        level = "decent"
        emoji = "😐"
    elif final_score >= 20:
        level = "poor"
        emoji = "🙁"
    else:
        level = "bad"
        emoji = "😡"

    has_english = any(w in combined for w in ["english", "inglés", "ingles", "inglês"])
    has_spanish = any(w in combined for w in ["spanish", "español", "espanol", "castellano"])
    has_portuguese = any(w in combined for w in PORTUGUESE_WORDS)
    has_french = any(w in combined for w in FRENCH_WORDS)
    has_hybrid = any(w in combined for w in HYBRID_WORDS)

    languages = []
    if has_english:
        languages.append("Inglés")
    if has_spanish:
        languages.append("Español")
    if languages:
        languages_str = "/".join(languages)
    else:
        languages_str = ""

    warnings = []
    if has_portuguese:
        warnings.append("⚠️ Requiere portugués")
    if has_french:
        warnings.append("⚠️ Requiere francés")
    if has_hybrid:
        warnings.append("⚠️ Presencial/Híbrido detectado")

    return {
        "score": final_score,
        "level": level,
        "emoji": emoji,
        "matched_skills": matched[:6],
        "match_count": match_count,
        "total_skills": total,
        "seniority_match": seniority_match,
        "languages": languages_str,
        "warnings": warnings,
        "has_portuguese": has_portuguese,
        "has_hybrid": has_hybrid,
    }


def format_salary(salary_data) -> str:
    if not salary_data:
        return ""
    if isinstance(salary_data, dict):
        parts = []
        if salary_data.get("min"):
            parts.append(f"Desde ${salary_data['min']:,.0f}")
        if salary_data.get("max"):
            parts.append(f"Hasta ${salary_data['max']:,.0f}")
        if salary_data.get("currency"):
            parts.append(salary_data["currency"])
        if salary_data.get("period"):
            parts.append(f"/{salary_data['period']}")
        return " | ".join(parts) if parts else ""
    return str(salary_data)


def format_job(job: dict, match: dict | None = None) -> str:
    title = job.get("title", "Sin título")
    company = job.get("companyName", "Desconocida")
    location = job.get("location", "No especificada")
    link = job.get("link", "")

    seniority = job.get("seniorityLevel") or ""
    employment = job.get("employmentType") or ""
    salary = format_salary(job.get("salary"))

    lines = []

    emoji = match['emoji'] if match else ""

    lines.append(f"{emoji} *{title}*")
    lines.append(f"🏢 {company}")
    lines.append(f"📍 {location}")

    if salary:
        lines.append(f"💰 {salary}")

    details = []
    if seniority:
        details.append(seniority)
    if employment:
        details.append(employment)
    if match and match.get("languages"):
        details.append(f"🌐 {match['languages']}")
    if details:
        lines.append(" | ".join(details))

    if match and match["matched_skills"]:
        lines.append(f"✅ Skills match: {', '.join(match['matched_skills'])}")

    if match and match.get("warnings"):
        for w in match["warnings"]:
            lines.append(w)

    if link:
        lines.append(f"🔗 [Aplicar en LinkedIn]({link})")

    return "\n".join(lines)
