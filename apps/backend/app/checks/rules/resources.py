"""Rules about the files a page loads (scripts, stylesheets and frames), from what extractor
version 3 records. Those files are never downloaded."""

from app.checks.context import CrawlContext
from app.checks.engine import Evaluation, page_finding, rule
from app.checks.rules.common import https_only, pages, version_3


@rule(
    id="resources.mixed_content",
    group="resources",
    title="Insecure scripts, stylesheets or frames",
    severity="high",
    site_wide=False,
    why="Browsers block scripts, stylesheets and frames loaded over http:// on an https:// page, so the "
    "page may break, and it is no longer fully secure.",
    detection='An https:// page loads a <script src>, <link rel="stylesheet"> or <iframe> (or <frame>) '
    "from an http:// address, written so or through an http:// <base>.",
    fix="Load each of them over https://, or host them on the site.",
    limits="Only the HTML as sent is read: files added by scripts, @import in CSS, and images (which have "
    "their own rule) are not counted. Whether the files load is not checked. Pages served over HTTP are "
    "not applicable; pages read before ZoiQuest recorded this are not checked.",
)
def mixed_content(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, applies=https_only):
        if not version_3(page, ev):
            continue
        found = page.signal("insecure_resources")
        if not isinstance(found, dict):
            ev.skip("resources_not_recorded")
        elif found.get("total"):
            items = found.get("items") or []
            ev.error(page_finding(address, {"resources": {"items": items[:20], "total": found["total"]}}))
        elif not found.get("checked"):
            ev.exclude("no_resources")
        else:
            ev.pass_()
