"""Rules from the link and image checks made after the crawl (app.collection.verification).

Each external link and image is requested, and tried again after a temporary failure, at most a set
number per crawl and per other site, after reading that site's robots.txt; only the status and headers
are read. A link counts as broken only on a definite answer (404 or 410, a lasting server error, a host
that cannot be reached, a redirect loop or an invalid certificate): 401, 403, 429 and timeouts often
mean that automated requests are turned away, so a page with such links and none broken is not checked.
"""

from app.checks.context import CrawlContext
from app.checks.engine import Evaluation, page_finding, rule, sample
from app.checks.rules.common import pages
from app.collection.verification import EXTERNAL_LINK, IMAGE

NOT_CHECKED = "links_not_checked"
NOT_VERIFIED = "not_all_verified"
NO_EXTERNAL_LINKS = "no_external_links"
NO_IMAGES = "no_images"
SIZES_UNKNOWN = "image_sizes_unknown"
LARGE_IMAGE_BYTES = 300_000

LIMITS = (
    "Each address is requested after the crawl, without its body, and up to twice more when it fails in a "
    "way that may pass, such as a server error; a problem that lasts longer than that is reported even if "
    "it passes later. At most the crawl's check limit of addresses is requested (the most linked first), "
    "at most 25 on any other site, and none that its robots.txt disallows."
)


def _judge(context: CrawlContext, ev: Evaluation, address, urls: list[str], kind: str, key: str) -> None:
    broken, unknown = [], 0
    for url in urls:
        checked = context.checked(kind, url)
        if checked is None or checked.status in ("not_checked", "not_verifiable"):
            unknown += 1
        elif checked.status == "broken":
            broken.append({"url": url, "status": checked.http_status, "reason": checked.reason})
    if broken:
        evidence = {key: sample(broken, 20), "checked": len(urls) - unknown, "notVerified": unknown}
        ev.error(page_finding(address, evidence))
    elif unknown:
        ev.skip(NOT_VERIFIED)
    else:
        ev.pass_()


@rule(
    id="links.broken_external",
    group="links",
    title="Broken links to other sites",
    severity="medium",
    site_wide=False,
    why="Links that lead to missing pages frustrate visitors and make the page look neglected.",
    detection="The page links to an address on another site that answered 404 or 410, kept answering "
    "with a server error, could not be reached, redirected in a loop or has an invalid certificate.",
    fix="Update each link to a working address, or remove it.",
    limits=LIMITS,
)
def broken_external(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        urls = context.external_links(page)
        if not urls:
            ev.exclude(NO_EXTERNAL_LINKS)
        elif not context.verified:
            ev.skip(NOT_CHECKED)
        else:
            _judge(context, ev, address, urls, EXTERNAL_LINK, "brokenLinks")


def _image_urls(context: CrawlContext, page) -> list[str]:
    seen: list[str] = []
    for image in context.images(page):
        if image.src and image.src not in seen:
            seen.append(image.src)
    return seen


@rule(
    id="images.broken",
    group="images",
    title="Broken images",
    severity="medium",
    site_wide=False,
    why="A broken image leaves a gap or an icon in the page, and search engines cannot index it.",
    detection="An image on the page answered 404 or 410, kept answering with a server error, could not be "
    "reached, redirected in a loop or has an invalid certificate.",
    fix="Restore the image file, or point the page at the right address.",
    limits=LIMITS + " Only the first 2,000 images of a page are stored.",
)
def broken_images(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        urls = _image_urls(context, page)
        if not urls:
            ev.exclude(NO_IMAGES)
        elif not context.verified:
            ev.skip(NOT_CHECKED)
        else:
            _judge(context, ev, address, urls, IMAGE, "brokenImages")


@rule(
    id="images.large_file",
    group="images",
    title="Large image files",
    severity="low",
    site_wide=False,
    why="Large images slow the page down, most of all on mobile connections.",
    detection=f"An image on the page is {LARGE_IMAGE_BYTES // 1000} KB or more, by the size its server "
    "states (Content-Length).",
    fix="Compress the image, serve it in a modern format (WebP or AVIF), and size it to how it is shown.",
    limits=LIMITS + " An image whose server does not state its size is not judged.",
)
def large_images(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        urls = _image_urls(context, page)
        if not urls:
            ev.exclude(NO_IMAGES)
            continue
        if not context.verified:
            ev.skip(NOT_CHECKED)
            continue
        large, unknown = [], 0
        for url in urls:
            checked = context.checked(IMAGE, url)
            if (
                checked is None
                or checked.status not in ("ok", "redirected")
                or checked.content_length is None
            ):
                unknown += 1
            elif checked.content_length >= LARGE_IMAGE_BYTES:
                large.append({"url": url, "bytes": checked.content_length, "type": checked.content_type})
        if large:
            evidence = {
                "largeImages": sample(large, 20),
                "imagesJudged": len(urls) - unknown,
                "notJudged": unknown,
            }
            ev.warning(page_finding(address, evidence))
        elif unknown:
            ev.skip(SIZES_UNKNOWN)
        else:
            ev.pass_()
