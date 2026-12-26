"""A finished crawl's analysis as a PDF report (app.reports.pdf). Organization members can download
it; the crawl is read through the organization, like every other crawl result."""

import re
import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.core.config import Settings, get_settings
from app.crawling import service as crawls
from app.db.session import get_session
from app.reports import pdf

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["reports"])


def _file_name(host: str, report: dict) -> str:
    day = report["analysed_at"].strftime("%Y-%m-%d") if report["analysed_at"] else "report"
    return f"zoiquest-{re.sub(r'[^a-z0-9.-]+', '-', host.lower())}-{day}.pdf"


@router.get(
    "/crawls/{crawl_id}/report.pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def report_pdf(
    crawl_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    """The report of a finished crawl: its health score, the issues to fix first, charts of its
    pages, every recommendation and the checks. 409 until its final checks and analysis are ready."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    report = pdf.collect(session, access, crawl)
    # The database is not needed while the report prints.
    session.close()
    content = pdf.print_pdf(pdf.page_html(report), report["host"], settings)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{_file_name(report["host"], report)}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
