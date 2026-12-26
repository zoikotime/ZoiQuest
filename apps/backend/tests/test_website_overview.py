"""The Website Intelligence overview: every owned and public site with its latest crawl and latest
checked crawl, totals and recent crawls, limited to the organization."""

from tests.test_crawls import ADMIN, OUTSIDER, client, crawl_and_run, setup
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
