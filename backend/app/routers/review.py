"""剖面复核与报告证据路由。

固定路径 /api/review-sheets/* 与 /api/report-evidence/* 在 main.py 中先于
通用资源路由 /api/{module} 注册，避免被动态路径抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.schemas import (
    DraftReportPayload,
    EvidencePreviewPayload,
    ReportResult,
    ResubmitPayload,
    ReviewDecisionsPayload,
    ReviewSubmitPayload,
)
from app.services import service_for

router = APIRouter(prefix="/api", tags=["剖面复核与报告证据"])


def sediment_service():
    service = service_for("sediment_analysis")
    if service is None:
        raise HTTPException(status_code=404, detail="沉积物分析模块未注册")
    return service


def report_service():
    service = service_for("assessment_report")
    if service is None:
        raise HTTPException(status_code=404, detail="评价报告模块未注册")
    return service


# ---------------------------------------------------------------- 剖面复核单
@router.get("/review-sheets", response_model=dict)
def list_review_sheets(station: str | None = None) -> dict[str, Any]:
    service = sediment_service()
    sheets = service.list_review_sheets(station)
    return {"items": sheets, "total": len(sheets)}


@router.get("/review-sheets/{sheet_id}", response_model=dict)
def get_review_sheet(sheet_id: int) -> dict[str, Any]:
    sheet = sediment_service().get_review_sheet(sheet_id)
    if sheet is None:
        raise HTTPException(status_code=404, detail=f"剖面复核单 {sheet_id} 不存在")
    return sheet


@router.post("/review-sheets/submit", response_model=ReportResult)
def submit_samples_for_review(payload: ReviewSubmitPayload) -> ReportResult:
    """批量送审：同站点多深度生成/并入一张剖面复核单，跨站点行被拦截并逐行说明。"""
    sheet, message, rejected_rows = sediment_service().submit_for_review(payload.sample_ids)
    return ReportResult(
        ok=sheet is not None,
        message=message,
        sheet=sheet,
        rejected_rows=rejected_rows,
    )


@router.post("/review-sheets/{sheet_id}/decisions", response_model=ReportResult)
def record_review_decisions(sheet_id: int, payload: ReviewDecisionsPayload) -> ReportResult:
    decisions = [item.model_dump() for item in payload.decisions]
    sheet, message = sediment_service().review_items(sheet_id, decisions)
    return ReportResult(ok=sheet is not None, message=message, sheet=sheet)


@router.post("/review-sheets/{sheet_id}/accept", response_model=ReportResult)
def accept_review_sheet(sheet_id: int) -> ReportResult:
    sheet, message = sediment_service().accept_sheet(sheet_id)
    return ReportResult(ok=sheet is not None, message=message, sheet=sheet)


@router.post("/review-sheets/{sheet_id}/resubmit", response_model=ReportResult)
def resubmit_to_sheet(sheet_id: int, payload: ResubmitPayload) -> ReportResult:
    """补交样品继续挂回原复核单，原退回明细原样保留。"""
    sheet, message, rejected_rows = sediment_service().resubmit_samples(
        sheet_id, payload.sample_ids)
    return ReportResult(
        ok=sheet is not None,
        message=message,
        sheet=sheet,
        rejected_rows=rejected_rows,
    )


@router.get("/sediment-profile/{station}", response_model=dict)
def sediment_profile_evidence(station: str) -> dict[str, Any]:
    """按站点查看剖面证据：可用深度、阻塞深度（含阻塞原因与补测项）。"""
    return sediment_service().profile_evidence(station)


# ---------------------------------------------------------------- 评价报告证据
@router.post("/report-evidence/preview", response_model=dict)
def evidence_preview(payload: EvidencePreviewPayload) -> dict[str, Any]:
    return report_service().report_evidence_preview(payload.station, payload.depths)


@router.post("/assessment-report/draft", response_model=ReportResult)
def create_report_draft(payload: DraftReportPayload) -> ReportResult:
    """发起只覆盖指定深度的草稿受理，返回当下可继续还是须待整单确认。"""
    entry, message, missing = report_service().create_draft(
        title=payload.title,
        period=payload.period,
        area=payload.area,
        station=payload.station,
        depths=payload.depths,
        author=payload.author or "",
    )
    return ReportResult(
        ok=entry is not None,
        message=message,
        entry=entry,
        rejected_rows=[{"原因": field} for field in missing],
    )


@router.post("/assessment-report/{report_id}/submit", response_model=ReportResult)
def submit_assessment_report(report_id: int) -> ReportResult:
    entry, message = report_service().submit_report(report_id)
    return ReportResult(ok=entry is not None, message=message, entry=entry)


@router.get("/assessment-report/{report_id}/evidence", response_model=dict)
def get_report_evidence(report_id: int) -> dict[str, Any]:
    return report_service().report_evidence(report_id)


@router.get("/report-evidence/references", response_model=dict)
def evidence_references() -> dict[str, Any]:
    """已用于（已提交/已发布）报告的复核证据仍可按引用关系回查。"""
    items = report_service().evidence_references()
    return {"items": items, "total": len(items)}


@router.get("/report-evidence/accepted-sheets/{station}", response_model=dict)
def accepted_sheets(station: str) -> dict[str, Any]:
    return report_service().accepted_sheet_summary(station)
