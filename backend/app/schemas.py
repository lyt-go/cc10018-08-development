"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class ReportResult(BaseModel):
    """剖面复核/报告证据动作的统一返回，被拦截行逐行列出。"""
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    sheet: dict[str, Any] | None = None
    rejected_rows: list[dict[str, Any]] = Field(default_factory=list)


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class ReviewSubmitPayload(BaseModel):
    sample_ids: list[int] = Field(default_factory=list)


class ReviewDecision(BaseModel):
    sample_id: int
    result: str  # 通过 / 退回
    reason: str | None = None
    supplements: list[str] = Field(default_factory=list)


class ReviewDecisionsPayload(BaseModel):
    decisions: list[ReviewDecision] = Field(default_factory=list)


class ResubmitPayload(BaseModel):
    sample_ids: list[int] = Field(default_factory=list)


class DraftReportPayload(BaseModel):
    title: str
    period: str
    area: str
    station: str
    depths: list[str] = Field(default_factory=list)
    author: str | None = None


class EvidencePreviewPayload(BaseModel):
    station: str
    depths: list[str] = Field(default_factory=list)
