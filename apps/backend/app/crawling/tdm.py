"""Text and data mining reservations, following TDMRep (W3C Community Group report, May 2024).

A site can reserve its text and data mining rights for a page (EU Directive 2019/790, article 4) in
up to three places, read in this order; each one present decides over the ones before it for that
page, and one that is absent changes nothing:
1. /.well-known/tdmrep.json, a list of rules {"location", "tdm-reservation", "tdm-policy"}: the
   first rule whose location matches the page's path decides. Locations use robots.txt path
   patterns ("*", a final "$", otherwise a prefix).
2. The page's tdm-reservation response header.
3. The page's <meta name="tdm-reservation"> tags.
0 means the rights are not reserved; no value, or an empty one, leaves the page unset, which reserves
nothing. A tdm-policy says where a licence could be asked for; ZoiQuest holds none, so a reservation
with a policy is still a reservation.

Only Public Website Analysis reads these: an owner analysing their own site needs no licence. Three
choices go further than the report, so that a reservation is not missed:
- Any value other than 0 reserves the rights (the report reads only 1 as a reservation and leaves
  other values unset).
- A page that the file reserves is never requested, so a header on it that would lift the
  reservation is never seen.
- When the file cannot be read (a server error, a timeout, an unusable redirect, an answer of a
  JSON type that is not a list of rules, or one over the size limit), the crawl stops, as it does
  when robots.txt cannot be read. A 4xx answer, or an answer that is not JSON (such as an HTML
  "not found" page), means the site does not use the file, as the report says.
"""

import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.crawling.robots import path_key, pattern_regex
from app.fetching.fetcher import FetchResult

PATH = "/.well-known/tdmrep.json"
MAX_BYTES = 100_000
MAX_RULES = 1_000
# Answers read as a possible file. Any other type (such as an HTML page) means there is no file.
TYPES = ("application/json", "application/ld+json", "text/json", "text/plain", "application/octet-stream", "")
JSON_TYPES = ("application/json", "application/ld+json", "text/json")
# not_applicable: an owned crawl, which does not read the file; none: the site does not use it;
# found: rules were read; unreachable and invalid stop a public crawl.
STATES = ("not_applicable", "none", "found", "unreachable", "invalid")


def value_of(raw) -> bool | None:
    """Whether a tdm-reservation value reserves the rights: False for 0, None when there is no value
    (absent, null or empty), True for anything else."""
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return None
        return raw != "0"
    if isinstance(raw, bool | int | float):
        return raw != 0
    return True


@dataclass(frozen=True)
class TdmRule:
    location: str
    regex: re.Pattern[str]
    reserved: bool | None
    policy: str | None


@dataclass
class TdmRules:
    status: str = "not_applicable"
    rules: list[TdmRule] = field(default_factory=list)
    http_status: int | None = None
    message: str | None = None

    def deciding(self, path: str) -> TdmRule | None:
        """The first rule whose location matches the path (with its query), as the report requires."""
        key = path_key(path)
        return next((rule for rule in self.rules if rule.regex.match(key)), None)

    def file_value(self, path: str) -> bool | None:
        rule = self.deciding(path)
        return rule.reserved if rule is not None else None

    def reserves(self, path: str) -> bool:
        """The file alone reserves this page, so it is not requested."""
        return self.file_value(path) is True

    def reserves_everything(self) -> bool:
        """The first rule matches every address and reserves it."""
        return bool(self.rules) and self.rules[0].reserved is True and _matches_all(self.rules[0].location)

    def summary(self) -> dict:
        return {
            "status": self.status,
            "httpStatus": self.http_status,
            "rules": len(self.rules),
            "reservedLocations": [r.location for r in self.rules if r.reserved][:20],
            "policies": sorted({r.policy for r in self.rules if r.policy})[:5],
            "message": self.message,
        }


def not_applicable() -> TdmRules:
    return TdmRules()


def page_reserved(rules: TdmRules, path: str, header: str | None, meta: list[str]) -> bool:
    """Whether the page's rights are reserved: the file's rule, then the header, then the meta tags.
    When several meta tags disagree, one that reserves the rights decides."""
    value = rules.file_value(path)
    found = value_of(header)
    if found is not None:
        value = found
    meta_values = [v for v in (value_of(m) for m in meta) if v is not None]
    if meta_values:
        value = any(meta_values)
    return value is True


def from_fetch(result: FetchResult) -> TdmRules:
    """The rules from the answer to /.well-known/tdmrep.json, or why there are none."""
    status = result.status_code

    def state(name: str, message: str | None) -> TdmRules:
        return TdmRules(name, http_status=status, message=message)

    if result.outcome == "wrong_content_type":
        return state("none", "The address answered with a page, not a TDMRep file.")
    if result.outcome == "http_error" and status is not None and 400 <= status < 500 and status != 429:
        return state("none", f"The address answered with status {status}.")
    if result.outcome == "too_large":
        return state("invalid", "The file is larger than the 100 KB limit.")
    if not result.ok:
        return state("unreachable", result.message)
    declared_json = (result.content_type or "") in JSON_TYPES
    try:
        data = json.loads((result.body or b"").decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        if declared_json:
            return state("invalid", "The file is not valid JSON.")
        return state("none", "The address answered with text that is not JSON.")
    if isinstance(data, dict):  # one rule without the list brackets the report asks for
        data = [data]
    if not isinstance(data, list):
        if declared_json:
            return state("invalid", "The file is not a list of rules.")
        return state("none", "The address answered with text that is not a list of rules.")
    rules = []
    for item in data[:MAX_RULES]:
        if not isinstance(item, dict) or not isinstance(item.get("location"), str):
            continue
        location = _location(item["location"])
        policy = item.get("tdm-policy")
        rules.append(
            TdmRule(
                location=location,
                regex=pattern_regex(location),
                reserved=value_of(item.get("tdm-reservation")),
                policy=policy[:300] if isinstance(policy, str) and policy.strip() else None,
            )
        )
    return TdmRules("found", rules, http_status=status)


def _location(raw: str) -> str:
    """A location as a path pattern. A full address keeps only its path; one without a leading
    slash gets one, as robots.txt rules do."""
    raw = raw.strip()
    if raw.lower().startswith(("http://", "https://")):
        parts = urlsplit(raw)
        raw = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    if not raw.startswith(("/", "*")):
        raw = "/" + raw
    return raw[:500]


def _matches_all(location: str) -> bool:
    return path_key(location) in ("/", "*", "/*", "/*$")
