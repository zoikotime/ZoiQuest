"""The Website Intelligence overview: every owned and public site with its latest crawl and latest
checked crawl, totals and recent crawls, limited to the organization."""

import uuid

import pytest

from app.checks import runs
from app.crawling.runner import CrawlStopped
from app.db.session import _factory
from tests.test_crawls import (
    ADMIN,
    OUTSIDER,
    Sleeps,
    client,
    crawl_and_run,
    make_runner,
    run_once,
    setup,
    start,
)
from tests.test_structure import structure_site

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

H = {"X-ZoiQuest-Test-User": ADMIN}


def test_the_overview_shows_each_site_with_its_latest_results(client, setup, settings, db, shop, shop_origin):
    structure_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    public = client.post(
        f"/v1/orgs/{org.id}/public-sites",
        json={"url": shop_origin, "purpose": "market_research", "confirmLawfulPurpose": True},
        headers=H,
    ).json()

    body = client.get(f"/v1/orgs/{org.id}/website/overview", headers=H).json()
    totals = body["totals"]
    assert (totals["owned"], totals["ownedAuthorized"], totals["public"], totals["crawlsActive"]) == (
        1,
        1,
        1,
        0,
    )
    owned, analysed = body["sites"]
    assert owned["site"]["mode"] == "owned" and analysed["site"]["id"] == public["id"]
    assert (
        owned["latestCrawl"]["id"] == crawl["id"] and owned["latestCrawl"]["coverage"]["state"] == "complete"
    )
    checked = owned["latestChecked"]
    assert checked["crawlId"] == crawl["id"] and checked["outdated"] is False
    assert checked["score"]["state"] == "provisional" and 0 <= checked["score"]["value"] <= 100
    assert checked["findings"]["low"]["warnings"] >= 3  # two deep pages and a nofollow link at least
    # The totals add up the latest checked crawl of each site (the local site is served over http).
    assert totals["critical"] == sum(checked["findings"]["critical"].values())
    assert totals["high"] == sum(checked["findings"]["high"].values())
    assert analysed["latestCrawl"] is None and analysed["latestChecked"] is None  # missing, never zero
    assert [r["crawlId"] for r in body["recent"]] == [crawl["id"]]
    assert body["recent"][0]["startedAt"] == crawl["startedAt"] is not None  # as the crawl's own page says
    assert body["publicAnalysis"]["scope"] == "local_test_sites_only"

    assert client.get(f"/v1/orgs/{org.id}/website/overview").status_code == 401
    other = client.get(f"/v1/orgs/{org.id}/website/overview", headers={"X-ZoiQuest-Test-User": OUTSIDER})
    assert other.status_code == 404


def read_overview(client, org) -> dict:
    return client.get(f"/v1/orgs/{org.id}/website/overview", headers=H).json()


def cancel(client, org, crawl) -> None:
    assert client.post(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/cancel", headers=H).status_code == 200


def check(crawl) -> None:
    with _factory()() as session:
        assert runs.run_checks(session, uuid.UUID(crawl["id"])).status == "completed"


def test_a_crawl_stopped_before_reading_a_page_does_not_replace_the_last_report(
    client, setup, settings, db, shop
):
    structure_site(shop)
    org, site = setup
    crawl_and_run(client, org, site, settings)
    before = read_overview(client, org)
    stopped = start(client, org, site)
    waiting = read_overview(client, org)
    assert waiting["sites"][0]["latestCrawl"]["id"] == stopped["id"]  # a crawl under way is shown
    assert waiting["totals"]["crawlsActive"] == 1
    cancel(client, org, stopped)
    check(stopped)

    after = read_overview(client, org)
    assert after["sites"] == before["sites"]  # the last report, its date, its score and its issues
    assert after["totals"] == before["totals"]
    assert after["recent"][0]["crawlId"] == stopped["id"]  # still listed among the recent crawls


@pytest.mark.parametrize("reason", ["error", "not_authorized"])
def test_a_crawl_that_failed_through_no_fault_of_the_site_does_not_replace_the_last_report(
    client, setup, settings, db, shop, monkeypatch, reason
):
    org, site = setup
    crawl_and_run(client, org, site, settings)
    before = read_overview(client, org)

    def broken(job) -> None:
        if reason == "error":
            raise RuntimeError("test: an error in the crawler itself")
        raise CrawlStopped("failed", "not_authorized", "test: the permission to crawl was withdrawn")

    monkeypatch.setattr("app.crawling.runner._Job._crawl_pages", broken)
    failed = crawl_and_run(client, org, site, settings)
    assert (failed["status"], failed["endReason"]) == ("failed", reason)

    after = read_overview(client, org)
    assert after["sites"] == before["sites"] and after["totals"] == before["totals"]
    assert (after["recent"][0]["crawlId"], after["recent"][0]["status"]) == (failed["id"], "failed")


def test_a_site_with_only_a_stopped_crawl_has_no_results_rather_than_zero_issues(client, setup, db):
    org, site = setup
    stopped = start(client, org, site)
    cancel(client, org, stopped)
    check(stopped)

    shown = read_overview(client, org)["sites"][0]
    assert shown["latestCrawl"]["id"] == stopped["id"] and shown["latestCrawl"]["status"] == "cancelled"
    assert shown["latestChecked"] is None


def test_a_crawl_stopped_after_reading_pages_is_the_latest_report(client, setup, settings, db, shop):
    org, site = setup
    crawl_and_run(client, org, site, settings)
    second = start(client, org, site, delayMs=2000)  # the recorded sleep returns at once

    def stop_after_some_pages(calls: int) -> None:
        if calls == 15:
            cancel(client, org, second)

    assert run_once(make_runner(settings, sleep=Sleeps(stop_after_some_pages)))
    shown = read_overview(client, org)["sites"][0]
    assert shown["latestCrawl"]["pagesCompleted"] > 0
    assert shown["latestCrawl"]["id"] == shown["latestChecked"]["crawlId"] == second["id"]


@pytest.mark.parametrize("fault", ["robots_mode", "pages_fail"])
def test_a_failed_crawl_is_shown_with_what_it_found(client, setup, settings, db, shop, fault):
    org, site = setup
    crawl_and_run(client, org, site, settings)
    setattr(shop.state, fault, "error" if fault == "robots_mode" else True)
    runner = make_runner(settings, crawl_max_consecutive_failures=3)
    failed = crawl_and_run(client, org, site, settings, runner=runner)

    shown = read_overview(client, org)["sites"][0]
    assert shown["latestCrawl"]["id"] == failed["id"] and shown["latestCrawl"]["status"] == "failed"
    checked = shown["latestChecked"]
    # It read no page, but that the site cannot be reached is a finding, so its results are shown.
    assert checked["crawlId"] == failed["id"] and checked["findingsTotal"] > 0
