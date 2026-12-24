"""Fill in a job from a pasted link (or pasted job description text).

Most job sites embed a schema.org ``JobPosting`` block (JSON-LD) in the page for search engines; that is
what we read. When it is missing we fall back to the page title, and for pasted text we only pick out the
salary and work mode.

The server fetches whatever URL the user pastes, so every request is checked to stay on the public
internet (no localhost, private networks, cloud metadata addresses, odd ports or non-http schemes).
"""
import html
import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .models import Job

MAX_BYTES = 2_000_000
TIMEOUT = 10
MAX_REDIRECTS = 4
NOTES_LIMIT = 2000
USER_AGENT = "Mozilla/5.0 (compatible; JobTrackerPersonal/1.0)"

LABELS = {
    "company": "Company",
    "position": "Position",
    "platform": "Platform",
    "location": "Location",
    "work_mode": "Work mode",
    "salary_min": "Salary",
    "notes": "Notes",
    "url": "URL",
}


class ImportFailed(Exception):
    """A problem worth showing to the user as-is."""


# --------------------------------------------------------------------------- fetching

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # we follow redirects ourselves so each hop can be checked


def check_public_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ImportFailed("Only http and https links are supported.")
    if not parsed.hostname:
        raise ImportFailed("That doesn't look like a valid link.")
    if parsed.username or parsed.password:
        raise ImportFailed("Links with a username or password are not allowed.")
    try:
        port = parsed.port
    except ValueError:
        raise ImportFailed("That doesn't look like a valid link.")
    if port not in (None, 80, 443):
        raise ImportFailed("Only standard web ports are allowed.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ImportFailed("Could not find that website.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global:
            raise ImportFailed("That address is not a public website.")


def fetch_html(url):
    opener = build_opener(_NoRedirect)
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        check_public_url(current)
        request = Request(current, headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en",
        })
        try:
            response = opener.open(request, timeout=TIMEOUT)
        except HTTPError as e:
            location = e.headers.get("Location") if e.headers else None
            if e.code in (301, 302, 303, 307, 308) and location:
                current = urljoin(current, location)
                continue
            if e.code in (401, 403, 429, 999):
                raise ImportFailed(
                    f"The site blocked automated access (HTTP {e.code}). "
                    "Open the job in your browser and paste the description text instead."
                )
            raise ImportFailed(f"The page could not be loaded (HTTP {e.code}).")
        except (URLError, TimeoutError, OSError):
            raise ImportFailed("Could not reach that page. Check the link and try again.")
        with response:
            content_type = response.headers.get("Content-Type", "")
            if "html" not in content_type.lower():
                raise ImportFailed("That link is not a normal web page (for example a PDF). Paste the text instead.")
            raw = response.read(MAX_BYTES + 1)[:MAX_BYTES]
            charset = response.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")
    raise ImportFailed("The link redirected too many times.")


# --------------------------------------------------------------------------- parsing

class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ld_blocks = []
        self.meta = {}
        self.title = ""
        self._buf = []
        self._in_ld = False
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._in_ld, self._buf = True, []
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = a.get("property") or a.get("name")
            if key and a.get("content"):
                self.meta.setdefault(key.lower(), a["content"])

    def handle_endtag(self, tag):
        if tag == "script" and self._in_ld:
            self.ld_blocks.append("".join(self._buf))
            self._in_ld = False
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_ld:
            self._buf.append(data)
        elif self._in_title:
            self.title += data


def _walk(node):
    if isinstance(node, list):
        for item in node:
            yield from _walk(item)
    elif isinstance(node, dict):
        yield node
        for key in ("@graph", "mainEntity", "itemListElement"):
            if key in node:
                yield from _walk(node[key])


def _find_job_posting(blocks):
    for block in blocks:
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        for node in _walk(data):
            kind = node.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if "JobPosting" in kinds:
                return node
    return None


def _name(value):
    if isinstance(value, dict):
        value = value.get("name")
    if isinstance(value, list):
        value = value[0] if value else ""
    return html.unescape(str(value)).strip() if value else ""


def _number(value):
    try:
        number = int(round(float(str(value).replace(",", "").strip())))
    except (TypeError, ValueError):
        return None
    return number or None


def _html_to_text(raw):
    text = re.sub(r"(?i)<\s*(br|/p|/li|/div|/h[1-6])\s*/?>", "\n", raw)
    text = re.sub(r"(?i)<li[^>]*>", "• ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _clip(text):
    return text if len(text) <= NOTES_LIMIT else text[:NOTES_LIMIT].rstrip() + "…"


def _location(posting):
    places = posting.get("jobLocation")
    places = places if isinstance(places, list) else [places]
    for place in places:
        address = place.get("address") if isinstance(place, dict) else None
        if isinstance(address, str):
            return address.strip()
        if isinstance(address, dict):
            parts = []
            for key in ("addressLocality", "addressRegion", "addressCountry"):
                value = _name(address.get(key))
                if value and value not in parts:
                    parts.append(value)
            if parts:
                return ", ".join(parts)
    return ""


def _salary_from_ld(posting, warnings):
    base = posting.get("baseSalary")
    if not isinstance(base, dict):
        return {}
    value = base.get("value")
    unit = base.get("unitText")
    if isinstance(value, dict):
        low = _number(value.get("minValue", value.get("value")))
        high = _number(value.get("maxValue", value.get("value")))
        unit = value.get("unitText") or unit
    else:
        low = high = _number(value)
    if low is None and high is None:
        return {}

    period = {"MONTH": "month", "YEAR": "year"}.get(str(unit or "").upper())
    if not period:
        warnings.append(f"The salary is listed per {str(unit or 'unknown period').lower()}, so I left it blank.")
        return {}
    fields = {"salary_min": low, "salary_max": high, "salary_period": period}
    currency = str(base.get("currency") or "").upper()
    if currency in Job.Currency.values:
        fields["salary_currency"] = currency
    elif currency:
        warnings.append(f"The salary currency ({currency}) isn't in the list, so check the currency.")
    return fields


def detect_platform(url):
    host = (urlparse(url).hostname or "").lower()
    if host.endswith("linkedin.com"):
        return Job.Platform.LINKEDIN
    if "jobstreet" in host:
        return Job.Platform.JOBSTREET
    if "indeed." in host:
        return Job.Platform.INDEED
    return Job.Platform.COMPANY


def _clean_title(title):
    title = html.unescape(title or "").strip()
    return re.split(r"\s+[|•]\s+", title)[0].strip()


def _guess_from_title(title, platform):
    """Last resort when the page has no structured data: very rough, flagged to the user."""
    title = _clean_title(title)
    fields = {}
    if platform == Job.Platform.LINKEDIN:
        m = re.match(r"^(.+?) hiring (.+?)(?: in (.+))?$", title)
        if m:
            fields = {"company": m.group(1), "position": m.group(2)}
            if m.group(3):
                fields["location"] = m.group(3)
            return fields
    parts = [p.strip() for p in title.split(" - ")]
    if platform in (Job.Platform.INDEED, Job.Platform.JOBSTREET) and len(parts) >= 2:
        fields = {"position": parts[0], "company": parts[1]}
        if len(parts) >= 3 and platform == Job.Platform.INDEED:
            fields["location"] = parts[2]
        return fields
    return {"position": title} if title else {}


# --------------------------------------------------------------------------- salary / work mode from text

_CURRENCIES = {
    "rm": "MYR", "myr": "MYR", "s$": "SGD", "sgd": "SGD", "us$": "USD", "usd": "USD", "$": "USD",
    "gbp": "GBP", "£": "GBP", "eur": "EUR", "€": "EUR", "a$": "AUD", "aud": "AUD",
}
_CUR = r"(?:rm|myr|s\$|sgd|us\$|usd|a\$|aud|gbp|eur|£|€|\$)"
_NUM = r"\d[\d,]*(?:\.\d+)?\s*k?"
_SALARY_RE = re.compile(
    rf"(?<![A-Za-z])(?P<cur>{_CUR})\s*(?P<lo>{_NUM})(?:\s*(?:-|–|—|to)\s*(?:{_CUR}\s*)?(?P<hi>{_NUM}))?",
    re.IGNORECASE,
)


def _amount(text):
    text = text.strip().lower().replace(",", "")
    multiplier = 1000 if text.endswith("k") else 1
    try:
        return int(round(float(text.rstrip("k").strip()) * multiplier))
    except ValueError:
        return None


def salary_from_text(text):
    for m in _SALARY_RE.finditer(text):
        low = _amount(m.group("lo"))
        high = _amount(m.group("hi")) if m.group("hi") else low
        if not low or not high or low < 300 or high < low:
            continue
        nearby = text[m.end():m.end() + 40].lower()
        if re.search(r"month|/\s*mo\b|monthly|\bpm\b|p\.m\.", nearby):
            period = "month"
        elif re.search(r"year|annum|annual|/\s*yr|\bpa\b|p\.a\.", nearby):
            period = "year"
        else:
            period = "year" if high >= 30000 else "month"
        return {
            "salary_currency": _CURRENCIES[m.group("cur").lower()],
            "salary_min": low,
            "salary_max": high,
            "salary_period": period,
        }
    return {}


def work_mode_from_text(text):
    lowered = text.lower()
    if "hybrid" in lowered:
        return "hybrid"
    if re.search(r"\b(fully remote|100% remote|work from home|remote)\b", lowered):
        return "remote"
    if re.search(r"\bon-?site\b", lowered):
        return "onsite"
    return ""


# --------------------------------------------------------------------------- public API

def _result(fields, warnings):
    found = []
    for key, label in LABELS.items():
        if fields.get(key) not in (None, ""):
            found.append(label)
    return {"fields": fields, "found": found, "warnings": warnings}


def extract_from_html(page_html, url):
    parser = _PageParser()
    try:
        parser.feed(page_html)
    except Exception:  # malformed markup: use whatever was parsed so far
        pass

    platform = detect_platform(url)
    warnings = []
    posting = _find_job_posting(parser.ld_blocks)
    fields = {"url": url, "platform": platform}

    if posting:
        fields["company"] = _name(posting.get("hiringOrganization"))
        fields["position"] = _name(posting.get("title"))
        fields["location"] = _location(posting)
        description = _html_to_text(str(posting.get("description") or ""))
        if str(posting.get("jobLocationType") or "").upper() == "TELECOMMUTE":
            fields["work_mode"] = "remote"
        else:
            fields["work_mode"] = work_mode_from_text(f"{fields['position']} {description}")
        fields.update(_salary_from_ld(posting, warnings))
        if description:
            fields["notes"] = _clip(description)
        if not fields.get("salary_min"):
            fields.update(salary_from_text(description))
    else:
        title = parser.meta.get("og:title") or parser.title
        fields.update(_guess_from_title(title, platform))
        if not fields.get("position"):
            warnings.append("I couldn't find any job details on that page.")
        else:
            warnings.append("This page has no structured job data, so company and position are best guesses. Please check them.")
        description = parser.meta.get("og:description") or parser.meta.get("description") or ""
        if description:
            fields["notes"] = _clip(html.unescape(description).strip())

    fields = {k: v for k, v in fields.items() if v not in (None, "")}
    return _result(fields, warnings)


def import_from_url(url):
    page = fetch_html(url)
    result = extract_from_html(page, url)
    if not (set(result["fields"]) - {"url", "platform"}):
        raise ImportFailed(
            "I couldn't read any job details from that page. Some sites hide them behind a login or "
            "load them with JavaScript. Paste the job description text instead."
        )
    return result


_LABELLED = {
    "position": re.compile(r"(?im)^[ \t]*(?:job[ \t]*title|position|role|vacancy)[ \t]*[:\-–][ \t]*(\S.{2,99})$"),
    "company": re.compile(r"(?im)^[ \t]*(?:company|employer|organi[sz]ation)[ \t]*[:\-–][ \t]*(\S.{1,99})$"),
    "location": re.compile(r"(?im)^[ \t]*(?:work[ \t]*location|job[ \t]*location|location)[ \t]*[:\-–][ \t]*(\S.{1,99})$"),
}
_JOB_REF_RE = re.compile(
    r"(?im)^[ \t]*(?:job[ \t]*id|job[ \t]*ref(?:erence)?(?:[ \t]*(?:no|number|#))?|requisition(?:[ \t]*(?:id|no|number))?|req[ \t]*id)"
    r"[ \t]*[:#\-–]?\s*(?=[\w\-/]*\d)([A-Za-z0-9][\w\-/]{2,30})\b"
)
_ABOUT_RE = re.compile(r"(?im)^[ \t]*About[ \t]+(?!the\b|us\b|this\b|you\b|our\b|me\b|your\b)(\S.{1,59}?)[ \t]*$")
_INTRO_RE = re.compile(r"(?m)^(?!(?:Our|This|The|We|It|There|Working|You|Your)\b)([A-Z][A-Za-z0-9&.\- ]{1,40}?) is (?:a|an|the) ")
_COMPANY_SUFFIX = re.compile(r"(?i)[,\s]+(?:inc\.?|incorporated|ltd\.?|limited|llc|plc|corp\.?|corporation|sdn\.?\s*bhd\.?|pte\.?\s*ltd\.?|berhad|bhd\.?)$")
_TITLE_WORDS = re.compile(
    r"(?i)\b(engineer|developer|analyst|manager|executive|specialist|officer|designer|intern(?:ship)?|consultant|"
    r"technician|administrator|scientist|architect|programmer|coordinator|associate|lead|director|assistant)\b"
)


def details_from_text(text):
    """Best-effort company / position / location / job reference from free text. Only returns what it is fairly sure of."""
    found = {}
    for key, pattern in _LABELLED.items():
        m = pattern.search(text)
        if m:
            found[key] = m.group(1).strip()

    if "company" not in found:
        m = _ABOUT_RE.search(text)
        company = _COMPANY_SUFFIX.sub("", m.group(1)).strip(" ,.") if m else ""
        if not company:
            m = _INTRO_RE.search(text)
            company = m.group(1).strip() if m else ""
        if company:
            found["company"] = company

    if "position" not in found:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()][:6]
        for line in lines:
            if len(line) <= 80 and _TITLE_WORDS.search(line) and not line.endswith(".") and " is " not in line:
                found["position"] = line
                break

    m = _JOB_REF_RE.search(text)
    if m:
        found["job_ref"] = m.group(1)
    return found


def import_from_text(text):
    text = text.strip()
    details = details_from_text(text)
    job_ref = details.pop("job_ref", "")
    if job_ref:
        body = _JOB_REF_RE.sub("", text, count=1).strip()  # the ID moves to a header line instead of repeating
        notes = f"Job ID: {job_ref}\n\n{body}"
    else:
        notes = text

    fields = {"notes": _clip(notes)}
    fields.update(details)
    fields.update(salary_from_text(text))
    mode = work_mode_from_text(text)
    if mode:
        fields["work_mode"] = mode

    warnings = ["Filled from pasted text, so these are best guesses. Please check them and fill in anything missing."]
    if "position" not in fields:
        warnings.append("I couldn't find a job title in the text. Please type it in.")
    return _result(fields, warnings)
