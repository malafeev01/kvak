"""Which vacancies go into the digest: located in Cyprus, or remote from a region that includes Cyprus (stdlib only).

ATS location strings are free text ("Limassol, CY", "Home based - EMEA", "Remote, Europe", "United States" with
work_mode=remote, several places joined with ";"). A remote vacancy tied to another country ("Remote USA",
"Home Based - Americas", work_mode=remote + "Poland") means "remote, but you must live there", so it is dropped.
"""
import re

_CYPRUS_RE = re.compile(
    r"cyprus|limassol|lemesos|nicosia|lefkosia|larnaca|larnaka|paphos|pafos|ypsonas|famagusta|ammochostos"
    r"|ayia napa|agia napa|protaras|paralimni|kyrenia|germasogeia|strovolos",
    re.IGNORECASE)
_CY_CODE_RE = re.compile(r"(?<![A-Za-z])CY(?![A-Za-z])")   # "Limassol, CY"; case-sensitive on purpose

_REMOTE_RE = re.compile(
    r"remote|home[\s-]*based|work(?:ing)?\s+from\s+home|\bwfh\b|\bdistributed\b",
    re.IGNORECASE)
# regions a person living in Cyprus can work remotely from
_OPEN_REGION_RE = re.compile(
    r"worldwide|anywhere|\bglobal(?:ly)?\b|international|\bemea\b|europe|\beu\b",
    re.IGNORECASE)
# words that may surround "remote" without restricting where you can live
_FILLER = {"or", "and", "from", "job", "jobs", "role", "only", "fully", "first", "any", "location", "the", "one",
           "of", "company", "companys", "our", "offices", "office", "friendly", "possible", "option", "work"}


def mentions_cyprus(text: str | None) -> bool:
    return bool(text) and bool(_CYPRUS_RE.search(text) or _CY_CODE_RE.search(text))


def _open_remote_part(part: str, remote_mode: bool) -> bool:
    """One ';'-separated piece of a location: is it remote without a region that excludes Cyprus?"""
    if not (remote_mode or _REMOTE_RE.search(part)):
        return False
    rest = _REMOTE_RE.sub(" ", part)
    if _OPEN_REGION_RE.search(rest):
        return True
    words = [w for w in re.findall(r"[a-z]+", rest.lower().replace("’", "").replace("'", "")) if w not in _FILLER]
    return not words


def is_relevant(location: str | None, work_mode: str | None, company_city: str | None = None) -> bool:
    loc = (location or "").strip()
    remote_mode = (work_mode or "").lower() == "remote"
    if not loc:
        # no location at all: trust work_mode, otherwise the company's own city
        return remote_mode or mentions_cyprus(company_city)
    if mentions_cyprus(loc):
        return True
    return any(_open_remote_part(p, remote_mode) for p in re.split(r"[;|]", loc) if p.strip())
