"""Incident report generation, listing, viewing, and file download endpoints."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.security import require_role
from app.database.session import get_db
from app.models.assistant import GeneratedReport
from app.models.core import User, Workspace
from app.models.incidents import Incident
from app.reports.generator import generate_incident_report
from app.schemas.recovery import ReportGenerateRequest

router = APIRouter(prefix="/api/reports", tags=["Reports"])


@router.post("/generate", status_code=201)
async def create_report(
    payload: ReportGenerateRequest,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    inc = (
        await db.execute(
            select(Incident).where(Incident.id == payload.incident_id, Incident.workspace_id == workspace.id)
        )
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")

    report = await generate_incident_report(
        db,
        incident=inc,
        report_format=payload.report_format,
        generated_by=user.id,
    )
    return {
        "id": report.id,
        "incident_id": report.incident_id,
        "title": report.title,
        "report_format": report.report_format,
        "markdown_content": report.markdown_content,
        "created_at": report.created_at.isoformat(),
    }


@router.get("")
async def list_reports(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(GeneratedReport)
        .where(GeneratedReport.workspace_id == workspace.id)
        .order_by(desc(GeneratedReport.created_at))
    )
    return [
        {
            "id": r.id,
            "incident_id": r.incident_id,
            "title": r.title,
            "report_format": r.report_format,
            "created_at": r.created_at.isoformat(),
        }
        for r in res.scalars().all()
    ]


@router.get("/{report_id}")
async def get_report(
    report_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    report = (
        await db.execute(
            select(GeneratedReport).where(
                GeneratedReport.id == report_id, GeneratedReport.workspace_id == workspace.id
            )
        )
    ).scalar_one_or_none()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return {
        "id": report.id,
        "incident_id": report.incident_id,
        "title": report.title,
        "report_format": report.report_format,
        "markdown_content": report.markdown_content,
        "created_at": report.created_at.isoformat(),
    }


@router.get("/{report_id}/download")
async def download_report(
    report_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    report = (
        await db.execute(
            select(GeneratedReport).where(
                GeneratedReport.id == report_id, GeneratedReport.workspace_id == workspace.id
            )
        )
    ).scalar_one_or_none()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    if report.file_path and Path(report.file_path).exists():
        media_type = "application/pdf" if report.report_format == "pdf" else "text/markdown"
        return FileResponse(
            path=report.file_path,
            media_type=media_type,
            filename=Path(report.file_path).name,
        )

    return PlainTextResponse(
        content=report.markdown_content,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{report.title}.md"'},
    )
