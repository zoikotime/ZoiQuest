"""Image rules, from the images stored for each page (up to 2,000 a page; the total is kept).

Whether an image loads, and its file size, are judged from the image checks made after the crawl
(app.checks.rules.checked).
"""

from app.checks.context import CrawlContext
from app.checks.engine import Evaluation, page_finding, rule, sample
from app.checks.rules.common import https_only, pages, version_3

TRUNCATED = "images_truncated"


def _images(context: CrawlContext, ev: Evaluation, flagged, *, kind: str, applies=None) -> None:
    """One finding per page listing its flagged images. A page whose stored images were cut short
    and showed nothing is not checked, because the rest are unknown. applies(address) gives a
    reason when the rule cannot apply to the address."""
    for address, page in pages(context, ev, applies=applies):
        if page.images_total == 0:
            ev.exclude("no_images")
            continue
        images = context.images(page)
        found = [image for image in images if flagged(image)]
        truncated = page.images_stored < page.images_total
        if found:
            evidence = {
                "images": sample([image.src for image in found], 20),
                "imagesOnPage": page.images_total,
                "imagesChecked": len(images),
            }
            (ev.error if kind == "error" else ev.warning)(page_finding(address, evidence))
        elif truncated:
            ev.skip(TRUNCATED)
        else:
            ev.pass_()


@rule(
    id="images.alt_missing",
    group="images",
    title="Images without alt text",
    severity="low",
    site_wide=False,
    why="Alt text describes an image to people using screen readers and to search engines.",
    detection="An <img> with an address (src, data-src or srcset) has no alt attribute at all. An empty "
    'alt (alt="") is correct for decorative images and is not counted. An <img> without an address is '
    "reported by the images-without-an-address rule instead: it shows nothing until a script fills in "
    "its address and, usually, its alt (as in page templates).",
    fix='Add alt text that describes each image, or alt="" for purely decorative ones.',
    limits="Images hidden from assistive tools (aria-hidden or role=presentation), images named by "
    "aria-label, aria-labelledby or title, and tracking pixels are counted too, because those attributes "
    "are not stored. Only the first 2,000 images of a page are stored.",
    revised=("9",),
)
def alt_missing(context: CrawlContext, ev: Evaluation) -> None:
    _images(context, ev, lambda image: image.alt is None and bool(image.src or image.srcset), kind="error")


@rule(
    id="images.no_src",
    group="images",
    title="Images without an address",
    severity="low",
    site_wide=False,
    why="An <img> with no address shows nothing.",
    detection="An <img> has no src, data-src or srcset, on itself or its <picture>.",
    fix="Give the image an address, or remove it.",
    limits="An image filled in later by a script is counted too. Only the first 2,000 images of a page "
    "are stored.",
)
def no_src(context: CrawlContext, ev: Evaluation) -> None:
    _images(context, ev, lambda image: not image.src and not image.srcset, kind="error")


@rule(
    id="images.missing_size",
    group="images",
    title="Images without width and height",
    severity="low",
    site_wide=False,
    why="Without width and height, the page jumps as images load, which visitors notice and which counts "
    "against layout stability.",
    detection="An <img> lacks a width or a height attribute.",
    fix="Add width and height attributes with the image's proportions.",
    limits="Sizes set in CSS are not seen, so this is a warning only. Only the first 2,000 images of a "
    "page are stored.",
)
def missing_size(context: CrawlContext, ev: Evaluation) -> None:
    _images(context, ev, lambda image: not image.has_size, kind="warning")


@rule(
    id="images.insecure",
    group="images",
    title="HTTP images on an HTTPS page",
    severity="medium",
    site_wide=False,
    why="Browsers block or upgrade HTTP images on HTTPS pages (mixed content), so they may not show, and "
    "the page is marked less secure.",
    detection="An image on an https:// page has an http:// address. Pages served over HTTP are not "
    "applicable.",
    fix="Serve the images over HTTPS and update their addresses.",
    limits="Only image addresses are checked here; scripts, stylesheets and frames have their own rule. "
    "Only the first 2,000 images of a page are stored.",
)
def insecure(context: CrawlContext, ev: Evaluation) -> None:
    _images(
        context,
        ev,
        lambda image: bool(image.src) and image.src.lower().startswith("http://"),
        kind="error",
        applies=https_only,
    )


@rule(
    id="images.linked_no_name",
    group="images",
    title="Image links without a name",
    severity="medium",
    site_wide=False,
    why="When a link holds only an image with no alt text, screen readers announce it without saying "
    "where it goes, and search engines get no text for the link.",
    detection="A link holds only images (no text), and neither the link (aria-label, aria-labelledby or "
    "title) nor any of its images (alt, aria-label, aria-labelledby or title) gives it a name.",
    fix="Give the image alt text that says where the link goes, or add an aria-label to the link.",
    limits="Read from the HTML as sent; CSS and scripts are not applied. Links containing SVG, objects or "
    "form controls may get a name from them and are not judged; a page where only such links remain is "
    "not checked. aria-labelledby counts as a name without checking the element it names. Pages read "
    "before ZoiQuest recorded this are not checked.",
)
def linked_no_name(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, skip_javascript_likely=True):
        if not version_3(page, ev):
            continue
        found = page.signal("image_links", {}) or {}
        total, unjudged = found.get("total") or 0, found.get("unjudged") or 0
        unnamed = found.get("unnamed_total") or 0
        if unnamed:
            items = found.get("unnamed") or []
            ev.error(
                page_finding(address, {"links": {"items": items[:20], "total": unnamed}, "imageLinks": total})
            )
        elif unjudged:
            ev.skip("image_links_not_judged")
        elif total == 0:
            ev.exclude("no_image_links")
        else:
            ev.pass_()
