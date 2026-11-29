"""评价报告领域服务。

报告的沉积物证据只能来自剖面复核单中「已通过」的取样深度：
- 起草时按站点返回当前可用深度与被阻塞深度（含阻塞原因、需补测项）；
- 草稿可只覆盖表层等部分深度，但正式提交时未通过复核的深度会整单拦截；
- 提交成功即固化证据快照，之后复核单继续流转也不影响已提交/已发布报告的回查。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.sediment_analysis import (
    ITEM_PASSED,
    SHEET_ACCEPTED,
    SedimentAnalysisService,
)
from app.store import store


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class AssessmentReportService(BaseModuleService):
    MODULE = "assessment_report"
    ENTITY = "报告档案"
    OPERATION_TERM = "提交报告"
    LIST_FIELDS = ["报告标题", "监测周期", "评价海域", "环境等级", "主要结论", "编制人", "报告状态", "备注说明"]
    REQUIRED_FIELDS = ["报告标题", "监测周期", "评价海域"]
    STATUS_ORDER = ["编写中", "已提交", "已审定", "已发布"]
    ACTION_RULES = {"提交报告": "已提交", "审定通过": "已审定", "发布报告": "已发布"}
    NEGATIVE_ACTIONS = []

    def _sediment_service(self) -> SedimentAnalysisService:
        # 延迟取用单例，避免模块加载期的循环依赖。
        from app.services import service_for
        return service_for("sediment_analysis")  # type: ignore[return-value]

    # ------------------------------------------------------------ 证据预览（起草前）
    def report_evidence_preview(
        self, station: str, depth_filter: list[str] | None = None
    ) -> dict[str, Any]:
        """报告员起草前查看：哪些依据现已能用、哪些还须补证。"""
        profile = self._sediment_service().profile_evidence(station)
        wanted = {str(depth).strip() for depth in (depth_filter or []) if str(depth).strip()}
        usable = profile["usable_depths"]
        blocked = profile["blocked_depths"]
        if wanted:
            usable = [item for item in usable if item["采样深度"] in wanted]
            blocked = [item for item in blocked if item["采样深度"] in wanted]
        return {
            "采样站点": station,
            "覆盖深度": sorted(wanted, key=lambda value: float(value or 0)) if wanted else "全部剖面深度",
            "可用依据": usable,
            "阻塞依据": blocked,
            "可用深度数": len(usable),
            "阻塞深度数": len(blocked),
        }

    # ------------------------------------------------------------ 草稿受理
    def create_draft(
        self,
        *,
        title: str,
        period: str,
        area: str,
        station: str,
        depths: list[str],
        author: str = "",
    ) -> tuple[dict[str, Any] | None, str, list[str]]:
        """发起只覆盖指定深度（如 5 米表层）的草稿受理。

        草稿始终允许建立，但会明确标注当前可继续还是须等整单确认。
        """
        missing: list[str] = []
        if not title.strip():
            missing.append("报告标题")
        if not period.strip():
            missing.append("监测周期")
        if not area.strip():
            missing.append("评价海域")
        if not station.strip():
            missing.append("采样站点")
        if not depths:
            missing.append("覆盖采样深度")
        if missing:
            return None, f"缺少必填字段：{'、'.join(missing)}", missing

        wanted = [str(depth).strip() for depth in depths if str(depth).strip()]
        preview = self.report_evidence_preview(station, wanted)
        usable_depths = {item["采样深度"] for item in preview["可用依据"]}
        blocked = preview["阻塞依据"]
        # 草稿阶段不固化证据列表：只有正式提交通过证据闸后才写入快照，
        # 保证未获得复核的读数永远不会进入报告证据。
        ready = all(depth in usable_depths for depth in wanted) and bool(wanted)

        rows = store.rows(self.MODULE)
        entry: dict[str, Any] = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": "编写中",
            "pending": True,
            "abnormal": False,
            "报告标题": title.strip(),
            "监测周期": period.strip(),
            "评价海域": area.strip(),
            "环境等级": "",
            "主要结论": "",
            "编制人": author.strip() or "报告员",
            "报告状态": "编写中",
            "备注说明": f"草稿覆盖「{station}」深度：{'、'.join(wanted)} 米",
            # 以下划线开头的为领域内部字段，不进入列表/导出字段。
            "_sediment_station": station,
            "_requested_depths": wanted,
            "_draft_ready": ready,
            "_blocked_snapshot": blocked,
            "_evidence_snapshot": [],
            "_evidence_log": [{"time": _now(), "action": "创建草稿", "detail": f"覆盖深度 {wanted}"}],
        }
        rows.append(entry)
        if ready:
            message = (
                f"草稿 #{entry['id']} 已建立，覆盖深度 {wanted} 均已通过复核，可继续提交"
            )
        else:
            blocked_names = "、".join(item["采样深度"] for item in blocked)
            message = (
                f"草稿 #{entry['id']} 已建立但须待整单确认：深度 {blocked_names} 仍未通过复核，"
                "正式提交将被拦截，可在证据清单查看阻塞原因与补测项"
            )
        return entry, message, missing

    # ------------------------------------------------------------ 正式提交（证据闸）
    def submit_report(self, report_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, report_id)
        if entry is None:
            return None, f"{self.ENTITY} {report_id} 不存在或已归档"
        if entry.get("status") != "编写中":
            return None, f"报告 #{report_id} 当前状态为「{entry.get('status')}」，只有编写中的草稿可以提交"

        station = str(entry.get("_sediment_station", ""))
        wanted = list(entry.get("_requested_depths", []))
        if not station or not wanted:
            # 未走草稿受理流程的普通档案，沿用通用提交。
            entry["status"] = "已提交"
            entry["报告状态"] = "已提交"
            entry["pending"] = True
            return entry, f"报告 #{report_id} 已提交（未关联剖面复核证据）"

        preview = self.report_evidence_preview(station, wanted)
        usable_depths = {item["采样深度"] for item in preview["可用依据"]}
        blocked = [item for item in preview["阻塞依据"]]
        unresolved = [depth for depth in wanted if depth not in usable_depths]
        if unresolved:
            # 未获得复核的读数不能进入已提交报告的证据列表：整单拦截，不固化任何证据。
            detail = "；".join(
                f"{item['采样深度']}米（{item['阻塞原因']}；需补测：{'、'.join(item['需要补测']) or '无'}）"
                for item in blocked if item["采样深度"] in unresolved
            )
            entry["_blocked_snapshot"] = blocked
            entry.setdefault("_evidence_log", []).append({
                "time": _now(), "action": "提交拦截",
                "detail": f"深度 {unresolved} 未通过复核，待整单确认。{detail}",
            })
            return None, (
                f"报告 #{report_id} 提交被拦截，须待整单确认。未通过复核的深度："
                f"{'、'.join(unresolved)} 米。{detail}"
            )

        # 全部覆盖深度均有通过结论：固化证据快照后再提交。
        evidence = self._collect_evidence(station, wanted)
        entry["_evidence_snapshot"] = evidence
        entry["_blocked_snapshot"] = []
        entry["_draft_ready"] = True
        entry["status"] = "已提交"
        entry["报告状态"] = "已提交"
        entry["pending"] = True
        entry.setdefault("_evidence_log", []).append({
            "time": _now(), "action": "提交报告",
            "detail": f"纳入 {len(evidence)} 条已复核证据（深度 {wanted}），快照已固化",
        })
        return entry, (
            f"报告 #{report_id} 已提交，证据列表纳入深度 {wanted} 的 {len(evidence)} 条已复核读数"
        )

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if action == "提交报告" and entry is not None and entry.get("_sediment_station"):
            return self.submit_report(entry_id)
        return super().run_action(entry_id, action)

    # ------------------------------------------------------------ 证据回查
    def report_evidence(self, report_id: int) -> dict[str, Any]:
        """已提交/已发布报告回查它实际引用的复核证据（快照，不随后续复核变化）。"""
        entry = store.find(self.MODULE, report_id)
        if entry is None:
            return {"ok": False, "message": f"报告 {report_id} 不存在", "evidence": []}
        snapshot = list(entry.get("_evidence_snapshot", []))
        return {
            "ok": True,
            "report_id": report_id,
            "报告标题": entry.get("报告标题"),
            "报告状态": entry.get("status"),
            "采样站点": entry.get("_sediment_station", ""),
            "覆盖深度": entry.get("_requested_depths", []),
            "evidence": snapshot,
            "evidence_count": len(snapshot),
            "log": entry.get("_evidence_log", []),
        }

    def evidence_references(self) -> list[dict[str, Any]]:
        """每条已复核证据被哪些报告引用，支撑发布后的证据回查。"""
        references: list[dict[str, Any]] = []
        for row in store.rows(self.MODULE):
            snapshot = row.get("_evidence_snapshot", [])
            if not snapshot:
                continue
            for evidence in snapshot:
                references.append({
                    "report_id": row["id"],
                    "报告标题": row.get("报告标题"),
                    "报告状态": row.get("status"),
                    "sample_id": evidence.get("sample_id"),
                    "样号": evidence.get("样号"),
                    "采样深度": evidence.get("采样深度"),
                    "有机碳含量": evidence.get("有机碳含量"),
                    "重金属指标": evidence.get("重金属指标"),
                    "sheet_id": evidence.get("sheet_id"),
                    "review_status": evidence.get("review_status"),
                })
        return references

    # ------------------------------------------------------------ 内部工具
    def _collect_evidence(self, station: str, wanted: list[str]) -> list[dict[str, Any]]:
        """只收集已通过复核的平行样原值，未复核读数一律不进证据列表。"""
        profile = self._sediment_service().profile_evidence(station)
        wanted_set = set(wanted)
        evidence: list[dict[str, Any]] = []
        for group in profile["usable_depths"]:
            if group["采样深度"] not in wanted_set:
                continue
            for parallel in group["平行样"]:
                if parallel["review_status"] != ITEM_PASSED:
                    continue
                evidence.append({
                    "sheet_id": parallel["sheet_id"],
                    "sheet_status": parallel["sheet_status"],
                    "item_id": parallel["item_id"],
                    "sample_id": parallel["sample_id"],
                    "样号": parallel["样号"],
                    "采样站点": station,
                    "采样深度": parallel["采样深度"],
                    "有机碳含量": parallel["有机碳含量"],
                    "重金属指标": parallel["重金属指标"],
                    "粒度组成": parallel["粒度组成"],
                    "review_status": parallel["review_status"],
                    "snapshot_at": _now(),
                })
        return evidence

    def accepted_sheet_summary(self, station: str) -> dict[str, Any]:
        """核对原复核单受理情况及其深度覆盖。"""
        sheets = self._sediment_service().list_review_sheets(station)
        result = []
        for sheet in sheets:
            result.append({
                "sheet_id": sheet["id"],
                "status": sheet["status"],
                "已受理": sheet["status"] == SHEET_ACCEPTED,
                "深度": sorted({item["采样深度"] for item in sheet["items"]},
                               key=lambda value: float(value or 0)),
                "通过条数": sum(1 for item in sheet["items"] if item["review_status"] == ITEM_PASSED),
                "退回条数": sum(
                    1 for item in sheet["items"]
                    if item["review_status"] == "已退回" and not item.get("superseded")),
                "留痕条数": sum(1 for item in sheet["items"] if item.get("superseded")),
            })
        return {"采样站点": station, "sheets": result}
