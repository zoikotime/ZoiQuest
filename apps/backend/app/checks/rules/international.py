"""hreflang rules.

Rules about the page itself read its <link rel="alternate" hreflang> tags. Rules across pages
(return links, and the state of each alternate page) also read hreflang in the HTTP Link header,
which extractor version 3 records. hreflang in sitemaps is not read.
"""

from collections.abc import Iterator

from app.checks.context import Address, CrawlContext, Page, normal
from app.checks.engine import Evaluation, page_finding, rule, sample
from app.checks.languages import check_tag
from app.checks.rules.common import (
    OLDER_EXTRACTOR,
    RATE_LIMITED_LIMITS,
    Target,
    alternates,
    directive_for,
    pages,
    target,
    target_evidence,
)

X_DEFAULT = "x-default"
HTTP_LINK_LIMIT = (
    "This rule reads the page's hreflang tags; hreflang in HTTP Link headers counts for return links "
    "and alternate pages, and hreflang in sitemaps is not read."
)


def _entries(page: Page) -> list[dict]:
    return [e for e in (page.signal("hreflang", []) or []) if isinstance(e, dict)]


def with_hreflang(context: CrawlContext, ev: Evaluation) -> Iterator[tuple[Address, Page, list[dict]]]:
    """Pages that have hreflang tags; pages without them are not applicable."""
    for address, page in pages(context, ev):
        entries = _entries(page)
        if entries:
            yield address, page, entries
        else:
            ev.exclude("no_hreflang")


@rule(
    id="hreflang.invalid_code",
    group="international",
    title="Invalid hreflang code",
    severity="medium",
    site_wide=False,
    why="Search engines ignore hreflang tags whose language or region they cannot read.",
    detection="An hreflang value is not x-default and not a valid language tag: not well formed, or a "
    "language or region code that does not exist (such as en-UK; the region code is GB). Old replaced "
    "codes (such as iw) are warnings.",
    fix="Use an ISO 639-1 language code, optionally with an ISO 3166-1 region: en, en-GB, pt-BR.",
    limits="Three-letter language codes cannot be confirmed here: a page whose only doubtful codes are "
    "three-letter ones is not checked. " + HTTP_LINK_LIMIT,
)
def invalid_code(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, entries in with_hreflang(context, ev):
        errors, warnings, unverified = [], [], False
        for entry in entries:
            code = (entry.get("lang") or "").strip()
            if code.lower() == X_DEFAULT:
                continue
            verdict = check_tag(code)
            if verdict.state == "invalid":
                errors.append({"hreflang": code, "problem": verdict.reason})
            elif verdict.state == "deprecated":
                warnings.append({"hreflang": code, "problem": verdict.reason})
            elif verdict.state == "unverified":
                unverified = True
        if errors:
            ev.error(page_finding(address, {"codes": sample(errors + warnings, 20)}))
        elif warnings:
            ev.warning(page_finding(address, {"codes": sample(warnings, 20)}))
        elif unverified:
            ev.skip("unverified_code")
        else:
            ev.pass_()


@rule(
    id="hreflang.invalid_url",
    group="international",
    title="hreflang address cannot be used",
    severity="medium",
    site_wide=False,
    why="An hreflang tag whose address cannot be used is ignored.",
    detection="An hreflang tag's address is not an http or https address that can be read.",
    fix="Use the full address of each language version.",
    limits="Relative addresses are resolved against the page, as browsers do. " + HTTP_LINK_LIMIT,
)
def invalid_url(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, entries in with_hreflang(context, ev):
        bad = [e.get("url") for e in entries if normal(e.get("url")) is None]
        if bad:
            ev.error(page_finding(address, {"addresses": sample(bad, 20)}))
        else:
            ev.pass_()


@rule(
    id="hreflang.duplicate_code",
    group="international",
    title="Same hreflang code for different pages",
    severity="medium",
    site_wide=False,
    why="When one language code points to two different pages, search engines cannot tell which to "
    "show, and may ignore both.",
    detection="Two hreflang tags on the page use the same code (ignoring case) for different addresses.",
    fix="Give each language and region one address.",
    limits=HTTP_LINK_LIMIT,
)
def duplicate_code(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, entries in with_hreflang(context, ev):
        targets: dict[str, set[str]] = {}
        for entry in entries:
            target = normal(entry.get("url"))
            if target:
                targets.setdefault((entry.get("lang") or "").strip().lower(), set()).add(target)
        clashes = {code: sorted(urls) for code, urls in targets.items() if len(urls) > 1}
        if clashes:
            ev.error(page_finding(address, {"codes": dict(list(clashes.items())[:10])}))
        else:
            ev.pass_()


@rule(
    id="hreflang.missing_self",
    group="international",
    title="hreflang without the page itself",
    severity="low",
    site_wide=False,
    why="Each page in a set of language versions should list itself too, so the set is the same from "
    "every page.",
    detection="None of the page's hreflang tags names the page's own address.",
    fix="Add an hreflang tag for the page's own language that names its own address.",
    limits="A warning only. " + HTTP_LINK_LIMIT,
)
def missing_self(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, entries in with_hreflang(context, ev):
        if any(normal(e.get("url")) == address.url for e in entries):
            ev.pass_()
        else:
            ev.warning(page_finding(address, {"hreflangTags": len(entries)}))


@rule(
    id="hreflang.missing_x_default",
    group="international",
    title="No x-default",
    severity="low",
    site_wide=False,
    why="x-default names the page for visitors whose language is not in the set.",
    detection="The page lists two or more languages in hreflang, and no x-default.",
    fix='Add <link rel="alternate" hreflang="x-default" href="..."> for the default page.',
    limits="x-default is recommended, not required; a warning only. " + HTTP_LINK_LIMIT,
)
def missing_x_default(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, entries in with_hreflang(context, ev):
        codes = {(e.get("lang") or "").strip().lower() for e in entries}
        if len(codes - {X_DEFAULT}) < 2:
            ev.exclude("one_language")
        elif X_DEFAULT in codes:
            ev.pass_()
        else:
            ev.warning(page_finding(address, {"languages": sorted(codes)[:20]}))


@rule(
    id="hreflang.on_non_canonical",
    group="international",
    title="hreflang on a page that names another canonical",
    severity="medium",
    site_wide=False,
    why="hreflang should be on the main version of each page. On a page whose canonical points "
    "elsewhere, the two signals contradict each other.",
    detection="The page has hreflang tags, and its canonical names another address.",
    fix="Put the hreflang tags on the canonical page, or make the page its own canonical.",
    limits="A warning, because search engines decide between the signals. " + HTTP_LINK_LIMIT,
)
def on_non_canonical(context: CrawlContext, ev: Evaluation) -> None:
    for address, page, _entries in with_hreflang(context, ev):
        if context.canonical_elsewhere(address, page):
            ev.warning(page_finding(address, {"canonical": page.canonical_in_use}))
        else:
            ev.pass_()


@rule(
    id="hreflang.lang_mismatch",
    group="international",
    title="hreflang and page language disagree",
    severity="low",
    site_wide=False,
    why="When the page's own hreflang names one language and its lang attribute another, one of them is "
    "probably wrong.",
    detection="The hreflang tag that names the page itself has a different language (the first part of "
    "the code) from the <html lang> attribute.",
    fix="Make the two agree.",
    limits="Search engines do not use the lang attribute for this, so it is a warning only. Pages "
    "without a lang attribute, or without an hreflang tag for themselves, are not applicable.",
)
def lang_mismatch(context: CrawlContext, ev: Evaluation) -> None:
    for address, page, entries in with_hreflang(context, ev):
        own = [
            (e.get("lang") or "").strip()
            for e in entries
            if normal(e.get("url")) == address.url and (e.get("lang") or "").lower() != X_DEFAULT
        ]
        lang = check_tag(page.language or "")
        if not page.language or lang.language is None:
            ev.exclude("no_valid_lang")
        elif not own:
            ev.exclude("no_self_entry")
        else:
            own_languages = {check_tag(code).language for code in own} - {None}
            if not own_languages:
                ev.exclude("no_valid_self_entry")
            elif lang.language in own_languages:
                ev.pass_()
            else:
                ev.warning(page_finding(address, {"lang": page.language, "hreflang": own[:5]}))


# Across pages: the alternate pages each page names

ACROSS_LIMITS = (
    "Alternates come from the page's hreflang tags and its HTTP Link header (only the tags, on pages "
    "read before ZoiQuest recorded the header). An alternate outside the site, or one the crawl did not "
    "reach, is not checked. hreflang in sitemaps is not read. Addresses are compared in the crawler's "
    "normal form."
)


def _with_alternates(context: CrawlContext, ev: Evaluation):
    """Pages naming other pages as hreflang alternates, with what the crawl knows of each."""
    for address, page in pages(context, ev):
        entries, _known = alternates(page)
        if not entries:
            ev.exclude("no_hreflang")
            continue
        named = sorted({normal(e.get("url")) for e in entries} - {None, address.url})
        if not named:
            ev.exclude("no_other_alternates")
            continue
        yield address, [target(context, url) for url in named]


def _judge_alternates(
    context: CrawlContext, ev: Evaluation, judged: tuple[str, ...], problem, report
) -> None:
    """For each page with alternates: a finding listing the alternates with the problem; otherwise
    passed when at least one alternate could be judged and none was unknown, not checked when some
    were unknown, and not applicable when none could be judged by this rule."""
    for address, found in _with_alternates(context, ev):
        bad = [f for f in found if f.kind in judged and problem(f)]
        unknown = [f for f in found if f.kind == "unknown"]
        judged_any = any(f.kind in judged for f in found)
        if bad:
            report(address, bad)
        elif unknown:
            ev.skip(unknown[0].reason)
        elif judged_any:
            ev.pass_()
        else:
            ev.exclude("no_alternate_to_judge")


@rule(
    id="hreflang.missing_return",
    group="international",
    title="hreflang without a return link",
    severity="medium",
    site_wide=False,
    why="Search engines use an hreflang pair only when both pages name each other; a one-way link is "
    "ignored.",
    detection="The page names another crawled page as an hreflang alternate, and that page's hreflang "
    "tags and HTTP Link header do not name it back.",
    fix="Add the missing hreflang entries so every page in the set names every other one.",
    limits="An alternate read before ZoiQuest recorded the HTTP Link header may name the page back "
    "there; if its tags do not, it is not checked. Alternates that redirect or answer with an error have "
    "their own rules. " + ACROSS_LIMITS,
)
def missing_return(context: CrawlContext, ev: Evaluation) -> None:
    for address, found in _with_alternates(context, ev):
        missing, unknown, confirmed = [], [], 0
        for alternate in found:
            if alternate.kind == "unknown":
                unknown.append(alternate.reason)
                continue
            if alternate.kind != "page":
                continue
            entries, header_known = alternates(alternate.page)
            if any(normal(e.get("url")) == address.url for e in entries):
                confirmed += 1
            elif header_known:
                missing.append(alternate.url)
            else:
                unknown.append(
                    OLDER_EXTRACTOR if not alternate.page.extracted_by(3) else "link_header_unknown"
                )
        if missing:
            ev.error(page_finding(address, {"noReturnFrom": sample(missing, 20)}))
        elif unknown:
            ev.skip(unknown[0])
        elif confirmed:
            ev.pass_()
        else:
            ev.exclude("no_alternate_to_judge")


def _report_targets(ev: Evaluation, kind: str):
    def report(address, bad: list[Target]) -> None:
        evidence = {"alternates": sample([target_evidence(f) for f in bad], 20)}
        (ev.error if kind == "error" else ev.warning)(page_finding(address, evidence))

    return report


@rule(
    id="hreflang.target_error",
    group="international",
    title="hreflang alternate answers with an error",
    severity="high",
    site_wide=False,
    why="An hreflang alternate that does not work sends visitors of that language to an error page, "
    "and search engines drop the pair.",
    detection="The page names an address on the site as an hreflang alternate, and that address answered "
    "with a 4xx or 5xx status.",
    fix="Point the hreflang entry at the working page for that language, or remove it.",
    limits="Alternates that redirect are not reported here. " + RATE_LIMITED_LIMITS + " " + ACROSS_LIMITS,
    revised=("9",),
)
def target_error(context: CrawlContext, ev: Evaluation) -> None:
    _judge_alternates(
        context, ev, ("error", "page"), lambda f: f.kind == "error", _report_targets(ev, "error")
    )


@rule(
    id="hreflang.target_noindex",
    group="international",
    title="hreflang alternate asks not to be indexed",
    severity="medium",
    site_wide=False,
    why="An alternate with noindex cannot be shown in search results, so the language set is broken.",
    detection="The page names another crawled page as an hreflang alternate, and that page says noindex "
    "(for all crawlers, or for Googlebot or Bingbot by name).",
    fix="Remove noindex from the alternate, or remove it from the hreflang set.",
    limits=ACROSS_LIMITS,
)
def target_noindex(context: CrawlContext, ev: Evaluation) -> None:
    _judge_alternates(
        context, ev, ("page",), lambda f: bool(directive_for(f.page, "noindex")), _report_targets(ev, "error")
    )


@rule(
    id="hreflang.target_not_canonical",
    group="international",
    title="hreflang alternate names another canonical",
    severity="medium",
    site_wide=False,
    why="hreflang should name the main version of each page; an alternate whose canonical points "
    "elsewhere gives search engines two contradicting signals.",
    detection="The page names another crawled page as an hreflang alternate, and that page's canonical "
    "names a different address.",
    fix="Name the canonical address in the hreflang entry.",
    limits="The alternate's first canonical tag is used. " + ACROSS_LIMITS,
)
def target_not_canonical(context: CrawlContext, ev: Evaluation) -> None:
    _judge_alternates(
        context,
        ev,
        ("page",),
        lambda f: context.canonical_elsewhere(f.address, f.page),
        _report_targets(ev, "error"),
    )
