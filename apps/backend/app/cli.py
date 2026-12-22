"""Local commands.

    python -m app.cli create-test-identity --email admin@zoiquest.test --org "Local test organization"

Creates a test identity, an organization and an admin membership, for development only. These
are sign-in records for testing, not product data, and production refuses them.

    python -m app.cli storage-cleanup [--apply]
    python -m app.cli storage-check [--verify-content] [--fix-usage]

storage-cleanup shows what retention and the clean-up would remove; nothing changes without
--apply. storage-check compares usage, content references and files, and changes nothing unless
--fix-usage is given (usage is then recounted from the content references).

    python -m app.cli run-checks --crawl <crawl id> | --pending

run-checks runs the technical checks on a finished crawl from its stored data, replacing its
earlier run; --pending checks every finished crawl that has no run of the current rule set.

    python -m app.cli review-coverage [--crawl <crawl id>] [--apply]

review-coverage reviews the coverage of finished crawls recorded under an older definition of
coverage, from their retained records only. It shows what it would record; nothing changes without
--apply. The recorded coverage is never changed: the review is stored beside it.

    python -m app.cli opt-out add --host example.com --source email [--reason "..."]
    python -m app.cli opt-out remove --host example.com --source email
    python -m app.cli opt-out list

opt-out add puts a host (and its subdomains) on the list of sites whose owners asked not to be
analysed: it revokes every organization's public analyses of it, stops their crawls before the next
page, deletes their stored data and prints the receipt recorded in the audit log. Owned sites are
not affected. remove takes a host off the list.
"""

import argparse
import sys
import uuid

from sqlalchemy import select

from app.checks.runs import ChecksRefused, run_checks, run_pending
from app.core.config import get_settings
from app.crawling import review
from app.db.session import _factory
from app.models import Crawl, Membership, Organization, User
from app.storage.cleanup import CleanupBusy, CleanupReport, check_storage, run_cleanup
from app.storage.content_store import GB, StorageError


def create_test_identity(email: str, org_name: str, role: str) -> None:
    if get_settings().is_production:
        sys.exit("Test identities cannot be created in production.")
    email = email.strip().lower()
    if not email.endswith(".test"):
        sys.exit(
            "Test identities use an address ending in .test, so they cannot be mistaken for real people."
        )
    with _factory()() as session:
        user = session.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, display_name=email.split("@")[0], is_test_identity=True)
            session.add(user)
        org = session.scalar(select(Organization).where(Organization.name == org_name))
        if org is None:
            org = Organization(name=org_name)
            session.add(org)
        session.flush()
        if (
            session.scalar(
                select(Membership).where(Membership.organization_id == org.id, Membership.user_id == user.id)
            )
            is None
        ):
            session.add(Membership(organization_id=org.id, user_id=user.id, role=role))
        session.commit()
        print(f"Test identity: {email} ({role})")
        print(f"Organization:  {org_name} ({org.id})")
        print(f"Send the header  X-ZoiQuest-Test-User: {email}")


def _size(value: int) -> str:
    return f"{value / GB:.3f} GB" if value >= GB / 10 else f"{value / 1_000_000:.1f} MB"


def print_cleanup(report: CleanupReport) -> None:
    r = report
    print("Dry run: nothing was changed. Run again with --apply to remove it." if r.dry_run else "Applied.")
    verb = "Would remove" if r.dry_run else "Removed"
    print(
        f"{verb} the stored pages of {r.crawls_pages_removed} crawls: {r.pages_removed} pages, "
        f"{r.links_removed} links, {r.images_removed} images"
    )
    print(f"  content no longer used: {r.content_released} items, {_size(r.bytes_released)}")
    print(f"{verb} {r.summaries_removed} expired crawl summaries")
    print(f"Content references no page uses: {r.orphaned_released} items, {_size(r.orphaned_bytes_released)}")
    print(
        f"Files: {r.moved_to_trash} to trash, {r.trash_purged} deleted from trash, "
        f"{r.partial_files_removed} partial writes, {r.quarantine_purged} quarantined files deleted, "
        f"{r.restored} restored because they were used again"
    )
    print(f"  kept: {r.kept_referenced} in use, {r.kept_recent} recent, {r.skipped_in_use} open at the time")
    print(
        f"Organizations no longer present: {r.organization_folders_set_aside} folders set aside "
        f"({r.organization_files_set_aside} files), {r.organization_folders_waiting} waiting, "
        f"{r.removed_folders_deleted} set-aside folders deleted ({r.removed_files_deleted} files)"
    )
    if r.organization_folders_left_unbound:
        print(
            f"  {r.organization_folders_left_unbound} folders of unknown organizations were left in place: "
            "this content folder was not bound to this database before."
        )
    if r.dry_run and r.first_bound:
        print("This content folder is not bound to a database yet; --apply binds it to this one.")
    if r.links_left_in_place or r.ignored_unknown_files:
        print(
            f"Left in place: {r.links_left_in_place} links or junctions, "
            f"{r.ignored_unknown_files} unknown files"
        )
    if r.crawls_skipped:
        print(f"{r.crawls_skipped} crawls were skipped: pinned or no longer due when their turn came")
    for error in r.errors:
        print(f"Error: {error}")


def storage_cleanup(apply: bool) -> None:
    settings = get_settings()
    try:
        report = run_cleanup(settings, _factory(), dry_run=not apply)
    except CleanupBusy as busy:
        sys.exit(str(busy))
    except StorageError as refused:
        sys.exit(f"Refused: {refused}")
    print_cleanup(report)
    if report.errors:
        sys.exit(1)


def storage_check(verify_content: bool, fix_usage: bool) -> None:
    try:
        results = check_storage(
            get_settings(), _factory(), verify_content=verify_content, fix_usage=fix_usage
        )
    except StorageError as refused:
        sys.exit(f"Refused: {refused}")
    problems = 0
    for r in results:
        state = "ok" if r.consistent else "PROBLEM"
        print(
            f"{r.mode} {r.organization_id}: {state}; usage {r.usage_bytes:,} bytes / {r.usage_rows} items, "
            f"references {r.reference_bytes:,} bytes / {r.reference_rows} items"
        )
        if r.references_without_file:
            print(f"  {len(r.references_without_file)} references have no file")
        if r.content_failed_check:
            print(f"  {len(r.content_failed_check)} files failed their check")
        if r.files_without_reference:
            print(f"  {r.files_without_reference} files have no reference (the clean-up removes them)")
        if r.quarantined_files:
            print(f"  {r.quarantined_files} quarantined files")
        if r.usage_corrected:
            print("  usage was recounted from the references")
        problems += not r.consistent and not r.usage_corrected
    print(f"{len(results)} organization and mode pairs checked; {problems} with problems.")
    if problems:
        sys.exit(1)


def run_technical_checks(crawl: str | None, pending_only: bool) -> None:
    sessions = _factory()
    if pending_only:
        results = run_pending(sessions, limit=1_000_000)
        print(f"{len(results)} crawls checked.")
        for result in results:
            print(f"  {result.crawl_id}: {result.status}")
        if any(r.status != "completed" for r in results):
            sys.exit(1)
        return
    try:
        crawl_id = uuid.UUID(crawl or "")
    except ValueError:
        sys.exit("Give --crawl with a crawl id, or --pending.")
    with sessions() as session:
        try:
            result = run_checks(session, crawl_id)
        except ChecksRefused as refused:
            sys.exit(f"Refused: {refused.message}")
    print(f"Crawl {crawl_id}: {result.status}")
    if result.status != "completed":
        sys.exit(1)
    rules = result.summary["rules"]
    print("Rules: " + ", ".join(f"{count} {state.replace('_', ' ')}" for state, count in rules.items()))
    for severity, counts in result.summary["findings"].items():
        print(f"  {severity}: {counts['errors']} errors, {counts['warnings']} warnings")


def review_coverage(crawl: str | None, apply: bool) -> None:
    sessions = _factory()
    with sessions() as session:
        if crawl is not None:
            try:
                crawl_ids = [uuid.UUID(crawl)]
            except ValueError:
                sys.exit("Give --crawl with a crawl id.")
        else:
            crawl_ids = review.crawls_to_review(session)
    counts: dict[str, int] = {}
    for crawl_id in crawl_ids:
        with sessions() as session:
            row = session.scalar(select(Crawl).where(Crawl.id == crawl_id).with_for_update())
            if row is None:
                print(f"{crawl_id}: not found")
                continue
            if not review.needs_review(row):
                print(f"{crawl_id}: no review needed (basis {row.coverage_basis})")
                continue
            result = review.review_coverage(session, row) if apply else review.compute(session, row)
            if apply:
                session.commit()
            else:
                session.rollback()
        counts[result.review] = counts.get(result.review, 0) + 1
        recorded = "/".join(str(v) for v in result.recorded)
        reviewed = "/".join(str(v) for v in result.reviewed) if result.reviewed else result.why
        print(f"{crawl_id}: {result.review}: recorded {recorded}, reviewed {reviewed}")
        for url in result.reclassified[:5]:
            print(f"  supporting resource: {url}")
    summary = ", ".join(f"{n} {state}" for state, n in sorted(counts.items())) or "nothing to review"
    print(("Recorded: " if apply else "Dry run, nothing recorded: ") + summary)


def opt_out(action: str, host: str | None, reason: str | None, source: str | None) -> None:
    """The hosts whose owners asked not to be analysed by Public Website Analysis."""
    from app.models import CrawlOptOut
    from app.sites import opt_outs

    with _factory()() as session:
        if action == "list":
            for row in session.scalars(select(CrawlOptOut).order_by(CrawlOptOut.host)):
                print(f"{row.host}\t{row.created_at:%Y-%m-%d}\t{row.reason or ''}")
            return
        if not host or not source:
            sys.exit("Give --host and --source.")
        try:
            if action == "remove":
                removed = opt_outs.remove(session, host, source=source)
                print(f"removed: {opt_outs.normalize(host)}" if removed else "not on the list")
                return
            receipt = opt_outs.add(session, host, source=source, reason=reason)
        except ValueError as exc:
            sys.exit(str(exc))
    print(f"added: {receipt.host} (receipt {receipt.receipt_id})")
    for org, counts in receipt.organizations.items():
        stopping = counts.crawls_stopping
        print(
            f"  organization {org}: {counts.sites} site(s) revoked, {counts.crawls_deleted} crawl(s), "
            f"{counts.pages} page(s) and {counts.addresses} address(es) deleted, "
            f"{counts.content_released} content item(s) ({counts.bytes_released} bytes) released"
            + (f"; {stopping} running crawl(s) deleted when they stop" if stopping else "")
        )
    if not receipt.organizations:
        print("  no organization had analysed it")
    if receipt.complete:
        print("  all of its public data is deleted")
    else:
        print("  some data remains until running crawls stop")
    print("  stored files are removed by the next storage clean-up, after its grace period")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    identity = commands.add_parser("create-test-identity", help="Create a test identity and organization")
    identity.add_argument("--email", required=True)
    identity.add_argument("--org", default="Local test organization")
    identity.add_argument("--role", choices=["admin", "member"], default="admin")
    cleanup = commands.add_parser(
        "storage-cleanup", help="Retention and storage clean-up (a dry run by default)"
    )
    cleanup.add_argument("--apply", action="store_true", help="Remove what the dry run shows")
    check = commands.add_parser("storage-check", help="Compare usage, content references and files")
    check.add_argument("--verify-content", action="store_true", help="Also read and check every stored file")
    check.add_argument("--fix-usage", action="store_true", help="Recount usage from the content references")
    checks = commands.add_parser(
        "run-checks", help="Run the technical checks on a finished crawl (reads stored data only)"
    )
    target = checks.add_mutually_exclusive_group(required=True)
    target.add_argument("--crawl", help="The crawl to check; an earlier run of it is replaced")
    target.add_argument(
        "--pending", action="store_true", help="Check every finished crawl without a current run"
    )
    coverage = commands.add_parser(
        "review-coverage", help="Review older crawls' coverage from their records (a dry run by default)"
    )
    coverage.add_argument("--crawl", help="Review this crawl only")
    coverage.add_argument("--apply", action="store_true", help="Record the reviews the dry run shows")
    optout = commands.add_parser("opt-out", help="Hosts that Public Website Analysis never crawls")
    optout.add_argument("action", choices=["add", "remove", "list"])
    optout.add_argument("--host", help="The host, such as example.com (its subdomains are included)")
    optout.add_argument("--reason", help="Why, for the record")
    optout.add_argument(
        "--source", choices=["email", "form", "letter", "phone", "other"], help="How the request came"
    )
    args = parser.parse_args()
    if args.command == "create-test-identity":
        create_test_identity(args.email, args.org, args.role)
    elif args.command == "storage-cleanup":
        storage_cleanup(args.apply)
    elif args.command == "storage-check":
        storage_check(args.verify_content, args.fix_usage)
    elif args.command == "run-checks":
        run_technical_checks(args.crawl, args.pending)
    elif args.command == "review-coverage":
        review_coverage(args.crawl, args.apply)
    elif args.command == "opt-out":
        opt_out(args.action, args.host, args.reason, args.source)


if __name__ == "__main__":
    main()
