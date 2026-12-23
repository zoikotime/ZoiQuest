"""Safeguards of Public Website Analysis: what must be set before real sites can be analysed, how
ZoiQuestBot names itself, TDMRep reservations, pages that need signing in, the decision record of
each public crawl, opt-outs that revoke and delete, quotas, and full copies that cannot be
downloaded. Owned sites are never affected. Every site here is a local test site."""

import json
import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app import cli
from app.checks.context import TDM_RESERVED, Address, Classified, CrawlContext
from app.checks.runs import ChecksRefused, run_checks
from app.core.config import Settings, get_settings
from app.crawling import tdm
from app.db.session import _factory
from app.fetching.fetcher import FetchResult
from app.models import AuditEvent, ContentBlob, Crawl, CrawlOptOut, PageSnapshot, SiteUrl, SourceGrant
from app.sites import opt_outs, public
from app.storage.cleanup import run_cleanup
from app.storage.content_store import content_store
from app.worker import run_once
from tests.conftest import OTHER, SHOP_HOST
from tests.support.factories import make_identity
from tests.test_crawls import ADMIN, Sleeps, client, crawl_and_run, make_runner, rows, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

H = {"X-ZoiQuest-Test-User": ADMIN}
SECOND = "second@zoiquest.test"
H2 = {"X-ZoiQuest-Test-User": SECOND}


def base(org) -> str:
    return f"/v1/orgs/{org.id}"


def add_public(client, org, url, headers=H, purpose="competitor_research"):
    return client.post(
        f"{base(org)}/public-sites",
        json={"url": url, "purpose": purpose, "confirmLawfulPurpose": True},
        headers=headers,
    )


def start(client, org, site_id, headers=H, **limits):
    return client.post(f"{base(org)}/sites/{site_id}/crawls", json=limits, headers=headers)


def public_crawl(client, org, settings, origin, **limits) -> tuple[dict, dict]:
    site = add_public(client, org, origin).json()
    started = start(client, org, site["id"], **limits)
    assert started.status_code == 202, started.text
    assert run_once(make_runner(settings))
    return site, client.get(f"{base(org)}/crawls/{started.json()['id']}", headers=H).json()


def use_settings(client, settings, **changes) -> None:
    client.app.dependency_overrides[get_settings] = lambda: settings.model_copy(update=changes)


def fetched(outcome="ok", status=200, content_type="application/json", body=b"") -> FetchResult:
    return FetchResult(
        requested_url="https://site.test/.well-known/tdmrep.json",
        final_url="https://site.test/.well-known/tdmrep.json",
        outcome=outcome,
        message="Fetched." if outcome == "ok" else "It failed.",
        status_code=status,
        content_type=content_type,
        body=body,
    )


# Switching public analysis on, and how the crawler names itself


def test_real_sites_need_the_switch_and_every_prerequisite(settings):
    assert public.availability(settings)["reason"] == "legal_review_pending"
    switched_on = settings.model_copy(update={"public_analysis_enabled": True})
    shown = public.availability(switched_on)
    assert (shown["scope"], shown["reason"], shown["missing"]) == (
        "local_test_sites_only",
        "not_ready",
        ["public_policy_version", "crawler_info_url", "crawler_contact"],
    )
    refused = public.gate_problem(switched_on, "www.example.com")
    assert refused.code == "public_analysis_not_ready" and "ZQ_CRAWLER_INFO_URL" in refused.message
    assert public.gate_problem(switched_on, SHOP_HOST) is None  # local test sites go on regardless
    ready = switched_on.model_copy(
        update={
            "public_policy_version": "2027-01",
            "crawler_info_url": "https://zoiquest.test/zoiquestbot.html",
            "crawler_contact": "crawler@zoiquest.test",
        }
    )
    assert public.gate_problem(ready, "www.example.com") is None
    assert public.availability(ready) == {
        "enabled": True,
        "scope": "public_sites",
        "reason": None,
        "missing": [],
    }
    switched_off = ready.model_copy(update={"public_analysis_enabled": False})
    assert public.gate_problem(switched_off, "www.example.com").code == "public_analysis_not_enabled"
    production = switched_off.model_copy(update={"environment": "production"})
    assert public.gate_problem(production, SHOP_HOST).code == "public_analysis_not_enabled"


def test_the_crawler_names_its_information_page_and_unsafe_values_are_refused(monkeypatch):
    plain = {"database_url": "postgresql://localhost/zoiquest_test", "local_test_sites": {}}
    assert Settings(**plain).user_agent == "ZoiQuestBot/1.0"
    named = Settings(**plain, crawler_info_url="https://zoiquest.test/zoiquestbot.html")
    assert named.user_agent == "ZoiQuestBot/1.0 (+https://zoiquest.test/zoiquestbot.html)"
    assert Settings(**plain, crawler_info_url="   ").crawler_info_url is None
    for bad in (
        "https://zoiquest.test/a b",
        "https://zoiquest.test/\r\nX-Injected: 1",
        "ftp://zoiquest.test/",
        "bot",
    ):
        with pytest.raises(ValidationError):
            Settings(**plain, crawler_info_url=bad)
    with pytest.raises(ValidationError):
        Settings(**plain, crawler_contact="not an address")
    assert (
        Settings(**plain, crawler_contact="crawler@zoiquest.test").crawler_contact == "crawler@zoiquest.test"
    )
    # Production refuses local test sites, so the test environment's own must go first.
    monkeypatch.delenv("ZQ_LOCAL_TEST_SITES")
    monkeypatch.delenv("ZQ_CRAWL_MIN_DELAY_MS")
    with pytest.raises(ValidationError, match="must be https"):
        Settings(
            **plain,
            environment="production",
            crawl_min_delay_ms=500,
            crawler_info_url="http://zoiquest.test/zoiquestbot.html",
        )


def test_the_console_learns_readiness_limits_and_use(client, setup, settings):
    org, _site = setup
    shown = client.get(f"{base(org)}/public-analysis", headers=H).json()
    assert (shown["reason"], shown["missing"], shown["userAgent"], shown["contentDownloads"]) == (
        "legal_review_pending",
        ["public_policy_version", "crawler_info_url", "crawler_contact"],
        "ZoiQuestBot/1.0",
        False,
    )
    assert shown["quotas"] == {
        "maxActiveCrawls": 1,
        "maxNewSitesPerDay": 10,
        "maxPagesPerDay": 2000,
        "maxCrawlsPerSitePerDay": 3,
    }
    assert shown["usage"] == {"activeCrawls": 0, "sitesAdded": 0, "pagesRequested": 0}
    use_settings(client, settings, public_analysis_enabled=True)
    site = add_public(client, org, "https://www.example.com").json()
    refused = start(client, org, site["id"])
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "public_analysis_not_ready"
    overview = client.get(f"{base(org)}/website/overview", headers=H).json()["publicAnalysis"]
    assert overview["reason"] == "not_ready" and "crawlerContact" not in overview


# TDMRep


def test_tdm_values_and_the_first_matching_rule_decide():
    values = (1, "1", " 1 ", True, 2, "yes", 0, "0", False, None, "", "  ")
    assert [tdm.value_of(v) for v in values] == [True] * 6 + [False] * 3 + [None] * 3
    rules = tdm.from_fetch(
        fetched(
            body=json.dumps(
                [
                    {"location": "/shop/*", "tdm-reservation": 1, "tdm-policy": "https://rights.test/p.json"},
                    {"location": "/shop/open$", "tdm-reservation": 0},
                    {"location": "news", "tdm-reservation": 1},
                    {"location": "https://site.test/press?lang=en", "tdm-reservation": "1"},
                    {"tdm-reservation": 1},  # no location: ignored
                ]
            ).encode()
        )
    )
    assert rules.status == "found" and [r.location for r in rules.rules] == [
        "/shop/*",
        "/shop/open$",
        "/news",
        "/press?lang=en",
    ]
    assert rules.reserves("/shop/open")  # the first matching rule decides, as the report requires
    assert rules.reserves("/news/today") and rules.reserves("/press?lang=en") and not rules.reserves("/press")
    assert rules.file_value("/about") is None and not rules.reserves_everything()
    assert tdm.page_reserved(rules, "/about", "1", []) is True
    assert tdm.page_reserved(rules, "/shop/a", "0", []) is False  # the header decides over the file
    assert tdm.page_reserved(rules, "/shop/a", "0", ["1"]) is True  # and the meta tag over both
    assert tdm.page_reserved(rules, "/about", None, ["0", "1"]) is True
    assert tdm.page_reserved(rules, "/about", "", ["  "]) is False
    assert rules.summary()["policies"] == ["https://rights.test/p.json"]
    # Locations use the robots.txt matcher, so many wildcards on a long address are matched quickly.
    wildcards = tdm.from_fetch(fetched(body=b'{"location": "/*a*a*a*a*a$", "tdm-reservation": 1}'))
    assert not wildcards.reserves("/" + "a" * 200 + "b") and wildcards.reserves("/" + "a" * 200)
    everything = tdm.from_fetch(fetched(body=b'{"location": "/", "tdm-reservation": 1}'))
    assert everything.reserves_everything()
    allowed_first = tdm.from_fetch(
        fetched(body=b'[{"location": "/a", "tdm-reservation": 0}, {"location": "/", "tdm-reservation": 1}]')
    )
    assert not allowed_first.reserves_everything()


@pytest.mark.parametrize(
    ("result", "state"),
    [
        (fetched("http_error", 404, "text/html"), "none"),
        (fetched("http_error", 403, "text/html"), "none"),
        (fetched("wrong_content_type", 200, "text/html"), "none"),
        (fetched(content_type="text/plain", body=b"Not found"), "none"),
        (fetched("http_error", 429, "text/plain"), "unreachable"),
        (fetched("http_error", 503, "text/plain"), "unreachable"),
        (fetched("timeout", None, None), "unreachable"),
        (fetched("out_of_scope", 301, None), "unreachable"),
        (fetched("too_large", 200), "invalid"),
        (fetched(body=b'[{"location": "/", '), "invalid"),
        (fetched(body=b"5"), "invalid"),
        (fetched(content_type="text/plain", body=b"[]"), "found"),
    ],
)
def test_what_the_tdm_file_answers_decides_its_state(result, state):
    assert tdm.from_fetch(result).status == state


def test_a_public_crawl_honours_tdm_reservations(client, setup, settings, db, shop, shop_origin):
    org, _site = setup
    shop.state.home_mode, shop.state.tdm_mode, shop.state.sitemap_mode = "tdm", "paths", "missing"
    site, crawl = public_crawl(client, org, settings, shop_origin, maxPages=20)
    by = rows(db, crawl["id"])
    # The file reserves /products/: never requested, from a link or at the end of a redirect.
    assert (by["products/green"].status, by["products/green"].reason) == ("skipped", "tdm_reserved")
    assert (by["tdm/to-products"].status, by["tdm/to-products"].reason) == ("skipped", "tdm_reserved")
    assert not any(path.startswith("/products/") for path in shop.state.requests)
    # A header or a meta tag reserves one page: fetched, then neither stored nor followed.
    for path in ("tdm/header", "tdm/meta"):
        assert (by[path].status, by[path].reason, by[path].http_status) == ("skipped", "tdm_reserved", 200)
    assert "/tdm/behind-header" not in shop.state.requests and "/tdm/behind-meta" not in shop.state.requests
    assert (by["tdm/open"].status, by["tdm/open"].reason) == ("completed", None)  # 0 reserves nothing
    stored = set(db.scalars(select(PageSnapshot.crawl_url_id).where(PageSnapshot.crawl_id == crawl["id"])))
    assert by["tdm/open"].id in stored and not {by["tdm/header"].id, by["tdm/meta"].id} & stored
    # A page that needs signing in is known by its status alone: no body is read or kept.
    login = by["tdm/login"]
    assert (login.status, login.reason, login.http_status) == ("failed", "http_error", 401)
    assert "signing in" in login.message and login.id not in stored
    assert "/tdm/members-only" not in shop.state.requests
    # Their links are unknown, so the coverage is partial and no rule judges the reserved pages.
    assert (crawl["coverage"]["state"], crawl["coverage"]["reason"]) == ("partial", "tdm_reserved")
    checks = client.get(f"{base(org)}/crawls/{crawl['id']}/checks", headers=H).json()
    assert any(r["notCheckedReasons"].get(TDM_RESERVED) for r in checks["rules"])
    decision = db.scalar(select(AuditEvent).where(AuditEvent.action == "public_crawl.decision"))
    assert (decision.outcome, decision.organization_id) == ("succeeded", org.id)
    assert decision.detail["decision"] == "allowed"
    detail = decision.detail
    assert (detail["tdm"]["status"], detail["tdm"]["reservedLocations"]) == ("found", ["/products/*"])
    assert (detail["robots"]["status"], detail["robots"]["group"]) == ("found", "zoiquestbot")
    assert (detail["purpose"], detail["scope"], detail["source_grant_id"]) == (
        "competitor_research",
        "local_test_site",
        site["sourceGrantId"],
    )
    assert detail["user_agent"] == "ZoiQuestBot/1.0" and detail["delay_ms"] >= 1000
    assert all(h["user-agent"] == "ZoiQuestBot/1.0" for h in shop.state.headers_seen)


@pytest.mark.parametrize(
    ("mode", "status", "reason"),
    [
        ("error", "failed", "tdm_unreachable"),
        ("invalid", "failed", "tdm_invalid"),
        ("all", "completed", "tdm_reserved"),
    ],
)
def test_a_public_crawl_stops_when_a_reservation_cannot_be_ruled_out(
    client, setup, settings, db, shop, shop_origin, mode, status, reason
):
    org, _site = setup
    shop.state.tdm_mode = mode
    _public, crawl = public_crawl(client, org, settings, shop_origin)
    assert (crawl["status"], crawl["endReason"], crawl["coverage"]["state"]) == (status, reason, "none")
    assert shop.state.requests == ["/robots.txt", "/.well-known/tdmrep.json"]
    assert db.scalar(select(func.count(PageSnapshot.id))) == 0
    decision = db.scalar(select(AuditEvent).where(AuditEvent.action == "public_crawl.decision"))
    assert (decision.outcome, decision.detail["decision"], decision.detail["reason"]) == (
        "refused",
        "stopped",
        reason,
    )


def test_no_tdm_file_holds_nothing_back_and_owned_crawls_never_read_it(
    client, setup, settings, db, shop, shop_origin
):
    org, owned = setup
    shop.state.tdm_mode = "html"  # a "not found" page answered with 200
    _public, crawl = public_crawl(client, org, settings, shop_origin, maxPages=3)
    assert (crawl["status"], crawl["endReason"]) == ("completed", "page_limit")
    assert db.scalar(select(func.count(PageSnapshot.id))) > 0
    shop.state.requests.clear()
    shop.state.tdm_mode = "all"
    own = crawl_and_run(client, org, owned, settings, maxPages=3)
    assert own["status"] == "completed" and "/.well-known/tdmrep.json" not in shop.state.requests
    assert not db.scalars(
        select(AuditEvent).where(
            AuditEvent.target_id == own["id"], AuditEvent.action == "public_crawl.decision"
        )
    ).all()


def test_a_reserved_page_is_never_checked_as_if_it_passed():
    context = CrawlContext.__new__(CrawlContext)  # classifying a skipped address reads nothing else
    for status, http_status in (("skipped", 200), ("skipped", None)):
        address = Address(1, "https://site.test/a", status, TDM_RESERVED, http_status, "link", None, None)
        assert context.classify(address) == Classified("not_checked", TDM_RESERVED)


# Opting out


def test_an_opt_out_revokes_every_public_analysis_and_deletes_its_data(
    client, setup, settings, db, shop_origin
):
    org, owned = setup
    _user, second = make_identity(db, SECOND, "Second test organization")
    site, crawl = public_crawl(client, org, settings, shop_origin, maxPages=3)
    other_site = add_public(client, second, shop_origin, headers=H2).json()
    assert start(client, second, other_site["id"], headers=H2, maxPages=3).status_code == 202
    assert run_once(make_runner(settings))
    own = crawl_and_run(client, org, owned, settings, maxPages=3)
    assert db.scalar(select(func.count(ContentBlob.id)).where(ContentBlob.mode == "public")) > 0

    def pages_of(organization, mode="public") -> int:
        return db.scalar(
            select(func.count(PageSnapshot.id)).where(
                PageSnapshot.organization_id == organization.id, PageSnapshot.mode == mode
            )
        )

    mine_before, theirs_before, owned_before = pages_of(org), pages_of(second), pages_of(org, "owned")
    assert mine_before and theirs_before and owned_before
    receipt = opt_outs.add(db, "zoiquest.test", source="email", reason="The owner asked by e-mail")
    assert receipt.complete and receipt.host == "zoiquest.test"
    mine, theirs = receipt.organizations[str(org.id)], receipt.organizations[str(second.id)]
    assert (mine.sites, mine.crawls_deleted, mine.crawls_stopping, mine.pages) == (1, 1, 0, mine_before)
    assert mine.addresses > 0 and mine.content_released > 0 and mine.bytes_released > 0
    assert (theirs.sites, theirs.crawls_deleted, theirs.pages) == (1, 1, theirs_before)
    db.expire_all()
    assert db.scalar(select(func.count(Crawl.id)).where(Crawl.mode == "public")) == 0
    assert db.scalar(select(func.count(PageSnapshot.id)).where(PageSnapshot.mode == "public")) == 0
    assert db.scalar(select(func.count(ContentBlob.id)).where(ContentBlob.mode == "public")) == 0
    assert db.scalar(select(func.count(SiteUrl.id)).where(SiteUrl.site_id == site["id"])) == 0
    # Each site keeps its own record, revoked with its source grant, so the organization sees why.
    listed = client.get(f"{base(org)}/public-sites", headers=H).json()
    assert [(s["id"], s["status"]) for s in listed] == [(site["id"], "revoked")]
    assert db.get(SourceGrant, site["sourceGrantId"]).status == "revoked"
    assert client.get(f"{base(org)}/crawls/{crawl['id']}", headers=H).status_code == 404
    # The owner's own analysis of the same host is untouched.
    assert client.get(f"{base(org)}/crawls/{own['id']}", headers=H).status_code == 200
    assert pages_of(org, "owned") == owned_before
    # One receipt id across the organizations' audit records.
    purges = db.scalars(select(AuditEvent).where(AuditEvent.action == "public_site.purge")).all()
    assert {(e.organization_id, e.detail["receipt"]) for e in purges} == {
        (org.id, receipt.receipt_id),
        (second.id, receipt.receipt_id),
    }
    added = db.scalar(select(AuditEvent).where(AuditEvent.action == "crawl_opt_out.add"))
    assert (added.target_id, added.detail) == (
        "zoiquest.test",
        {"source": "email", "receipt": receipt.receipt_id},
    )
    # While listed, it can be neither added nor crawled.
    assert add_public(client, org, shop_origin).json()["error"]["code"] == "opted_out"
    assert start(client, org, site["id"]).json()["error"]["code"] == "opted_out"


def test_a_running_public_crawl_stops_before_its_next_page_when_the_owner_opts_out(
    client, setup, settings, db, shop, shop_origin
):
    org, _site = setup
    site = add_public(client, org, shop_origin).json()
    crawl = start(client, org, site["id"], maxPages=10).json()
    seen: list[int] = []

    def opt_out_on_the_third_wait(calls: int) -> None:
        if calls == 3:
            with _factory()() as other:
                receipt = opt_outs.add(other, SHOP_HOST, source="form", reason=None)
            assert receipt.organizations[str(org.id)].crawls_stopping == 1 and not receipt.complete
            seen.append(len(shop.state.requests))

    assert run_once(make_runner(settings, sleep=Sleeps(opt_out_on_the_third_wait)))
    assert seen and len(shop.state.requests) <= seen[0] + 1  # only the request already under way
    db.expire_all()
    assert db.get(Crawl, uuid.UUID(crawl["id"])) is None  # deleted when it stopped
    assert db.scalar(select(func.count(PageSnapshot.id))) == 0
    finish = db.scalar(select(AuditEvent).where(AuditEvent.action == "crawl.finish"))
    assert (finish.detail["status"], finish.detail["reason"]) == ("cancelled", "opted_out")
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "crawl.purged")) is not None


def test_an_opted_out_sites_crawls_are_gone_and_never_checked(client, setup, settings, db, shop_origin):
    org, _site = setup
    site, crawl = public_crawl(client, org, settings, shop_origin, maxPages=2)
    db.add(CrawlOptOut(host=SHOP_HOST))  # listed, not deleted yet
    db.commit()
    for path in (f"crawls/{crawl['id']}", f"crawls/{crawl['id']}/checks", f"sites/{site['id']}/crawls"):
        gone = client.get(f"{base(org)}/{path}", headers=H)
        assert gone.status_code == 410 and gone.json()["error"]["code"] == "opted_out", path
    with pytest.raises(ChecksRefused) as refused:
        run_checks(db, uuid.UUID(crawl["id"]))
    assert refused.value.code == "opted_out"
    db.rollback()
    # The storage clean-up deletes what was left; its dry run only counts it.
    store = content_store(settings)
    assert run_cleanup(settings, _factory(), store=store, dry_run=True).opted_out_hosts == 1
    assert db.scalar(select(func.count(Crawl.id))) == 1
    assert run_cleanup(settings, _factory(), store=store, dry_run=False).opted_out_hosts == 1
    db.expire_all()
    assert db.scalar(select(func.count(Crawl.id))) == 0
    assert opt_outs.remaining(db, SHOP_HOST) == {"crawls": 0, "pages": 0, "addresses": 0}


def test_a_host_taken_off_the_list_can_be_added_again_with_a_new_confirmation(client, setup, db, shop_origin):
    org, _site = setup
    site = add_public(client, org, shop_origin).json()
    opt_outs.add(db, SHOP_HOST, source="email", reason=None)
    assert opt_outs.remove(db, SHOP_HOST, source="email")
    assert not opt_outs.remove(db, SHOP_HOST, source="email")
    again = add_public(client, org, shop_origin, purpose="market_research")
    assert again.status_code == 201 and again.json()["id"] == site["id"]
    assert (again.json()["status"], again.json()["publicPurpose"]) == ("authorized", "market_research")
    assert again.json()["sourceGrantId"] != site["sourceGrantId"]
    assert add_public(client, org, shop_origin).json()["error"]["code"] == "site_exists"
    for bad_host in ("https://example.com/", "192.0.2.1", "example.com:8080", "localhost"):
        with pytest.raises(ValueError):
            opt_outs.add(db, bad_host, source="email", reason=None)
    with pytest.raises(ValueError):
        opt_outs.add(db, "example.com", source="pigeon", reason=None)


def test_the_opt_out_command_prints_its_receipt(db, capsys):
    cli.opt_out("add", "Example.COM.", "The owner asked by letter", "letter")
    out = capsys.readouterr().out
    assert "added: example.com (receipt " in out and "no organization had analysed it" in out
    assert "all of its public data is deleted" in out
    cli.opt_out("list", None, None, None)
    listed = capsys.readouterr().out
    assert "example.com" in listed and "The owner asked by letter" in listed
    with pytest.raises(SystemExit):
        cli.opt_out("add", "example.org", None, None)  # how the request came is required
    cli.opt_out("remove", "example.com", None, "letter")
    assert "removed: example.com" in capsys.readouterr().out


# Quotas


def test_an_organization_adds_a_limited_number_of_public_sites_a_day(client, setup, settings, shop_origin):
    org, _site = setup
    use_settings(client, settings, public_max_new_sites_per_day=1)
    assert add_public(client, org, shop_origin).status_code == 201
    refused = add_public(client, org, OTHER.state.origin)
    assert refused.status_code == 429 and refused.json()["error"]["code"] == "quota_exceeded"
    assert 0 < int(refused.headers["Retry-After"]) <= 86_400


def test_public_crawls_at_once_and_pages_a_day_are_limited(client, setup, settings, shop_origin):
    org, _site = setup
    shop = add_public(client, org, shop_origin).json()
    other = add_public(client, org, OTHER.state.origin).json()
    first = start(client, org, shop["id"], maxPages=20)
    assert first.status_code == 202
    busy = start(client, org, other["id"])
    assert busy.status_code == 429 and "1 public analysis running" in busy.json()["error"]["message"]
    assert start(client, org, shop["id"]).json()["error"]["code"] == "crawl_active"  # its own site says more

    use_settings(client, settings, public_max_active_crawls_per_organization=2, public_max_pages_per_day=30)
    over = start(client, org, other["id"], maxPages=15)  # the running crawl counts at its limit of 20
    assert over.status_code == 429 and "10 more public pages" in over.json()["error"]["message"]
    assert int(over.headers["Retry-After"]) > 0
    assert start(client, org, other["id"], maxPages=10).status_code == 202
    shown = client.get(f"{base(org)}/public-analysis", headers=H).json()
    assert shown["usage"] == {"activeCrawls": 2, "sitesAdded": 2, "pagesRequested": 30}


def test_one_site_gets_a_limited_number_of_public_analyses_from_all_organizations(
    client, setup, settings, db, shop_origin
):
    org, _site = setup
    _user, second = make_identity(db, SECOND, "Second test organization")
    use_settings(client, settings, public_max_crawls_per_host_per_day=1)
    mine = add_public(client, org, shop_origin).json()
    assert start(client, org, mine["id"], maxPages=2).status_code == 202
    theirs = add_public(client, second, shop_origin, headers=H2).json()
    refused = start(client, second, theirs["id"], headers=H2, maxPages=2)
    assert refused.status_code == 429 and refused.json()["error"]["code"] == "quota_exceeded"
    message = refused.json()["error"]["message"]
    assert org.name not in message and str(org.id) not in message  # never who else analysed it


# Full copies


def test_full_copies_of_public_pages_are_not_downloaded(client, setup, settings, db, shop_origin):
    org, _site = setup
    _public, crawl = public_crawl(client, org, settings, shop_origin, maxPages=2)
    page = db.scalar(select(PageSnapshot).where(PageSnapshot.crawl_id == crawl["id"]))
    url = f"{base(org)}/crawls/{crawl['id']}/pages/{page.id}"
    refused = client.get(f"{url}/content", headers=H)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "public_download_not_allowed"
    assert client.get(url, headers=H).status_code == 200  # what was extracted stays readable
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "page_content.read"))
    assert (event.outcome, event.detail["code"]) == ("refused", "public_download_not_allowed")
    use_settings(client, settings, public_content_downloads=True)
    assert client.get(f"{url}/content?format=markdown", headers=H).status_code == 200
