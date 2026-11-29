"""沉积物分析领域服务。

在通用资源骨架之上承载「按剖面批量送审」的领域逻辑：
- 同一站点不同深度的沉积物样品批量生成一张剖面复核单；
- 跨站点送审按行拦截，明确给出被拦的样品行；
- 同一剖面并发/重复送审只保留一份当前（未受理）复核单；
- 退回的检测值永久留痕，补交样品挂回原复核单并保留原值；
- 评价报告只能采纳复核通过的取样深度（见 assessment_report 服务）。
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 复核单整体状态
SHEET_REVIEWING = "复核中"
SHEET_PARTIAL_REJECTED = "部分退回"
SHEET_WAITING_ACCEPT = "待整单确认"
SHEET_ACCEPTED = "已受理"
ACTIVE_SHEET_STATUSES = (SHEET_REVIEWING, SHEET_PARTIAL_REJECTED, SHEET_WAITING_ACCEPT)

# 复核单内单条样品的复核状态
ITEM_PENDING = "待复核"
ITEM_PASSED = "已通过"
ITEM_REJECTED = "已退回"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class SedimentAnalysisService(BaseModuleService):
    MODULE = "sediment_analysis"
    ENTITY = "沉积物样品"
    OPERATION_TERM = "开始分析"
    LIST_FIELDS = [
        "采样站点", "采样深度", "样号", "粒度组成", "有机碳含量",
        "重金属指标", "分析人", "分析日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["采样站点", "采样深度", "粒度组成"]
    STATUS_ORDER = ["待分析", "分析中", "已提交", "复核中", "已复核", "复核退回"]
    ACTION_RULES = {"开始分析": "分析中", "提交结果": "已提交"}
    NEGATIVE_ACTIONS = ["复核退回"]

    def __init__(self) -> None:
        # 送审涉及「查当前单 → 建/并单 → 改样品状态」多步写入，加锁保证同一剖面只生成一份当前复核单。
        self._submit_lock = threading.Lock()

    # ------------------------------------------------------------------ 通用动作
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 单条「复核通过」已被按剖面的批量复核取代，避免绕过复核单直接放行。
        if action == "复核通过":
            return None, "沉积物复核已改为按剖面批量送审，请在剖面复核单中完成复核"
        return super().run_action(entry_id, action)

    # ------------------------------------------------------------------ 复核单查询
    def list_review_sheets(self, station: str | None = None) -> list[dict[str, Any]]:
        sheets = store.review_sheets
        if station:
            sheets = [sheet for sheet in sheets if sheet["采样站点"] == station]
        return sorted(sheets, key=lambda sheet: int(sheet["id"]), reverse=True)

    def get_review_sheet(self, sheet_id: int) -> dict[str, Any] | None:
        for sheet in store.review_sheets:
            if int(sheet["id"]) == sheet_id:
                return sheet
        return None

    def _current_sheet(self, station: str) -> dict[str, Any] | None:
        """同一站点只允许一张未受理的当前复核单。"""
        for sheet in store.review_sheets:
            if sheet["采样站点"] == station and sheet["status"] in ACTIVE_SHEET_STATUSES:
                return sheet
        return None

    @staticmethod
    def _snapshot_sample(row: dict[str, Any]) -> dict[str, Any]:
        """送审/补交时固化原值，后续样品行变化不影响复核证据。"""
        return {
            "采样深度": str(row.get("采样深度", "")),
            "样号": str(row.get("样号", "")),
            "粒度组成": str(row.get("粒度组成", "")),
            "有机碳含量": str(row.get("有机碳含量", "")),
            "重金属指标": str(row.get("重金属指标", "")),
            "分析人": str(row.get("分析人", "")),
            "分析日期": str(row.get("分析日期", "")),
        }

    @staticmethod
    def _recompute_sheet_status(sheet: dict[str, Any]) -> None:
        # 同一深度已有通过的平行样/补交样时，该深度历史退回行转为留痕，不再阻塞整单。
        passed_depths = {
            item["采样深度"] for item in sheet["items"]
            if item["review_status"] == ITEM_PASSED
        }
        for item in sheet["items"]:
            if item["review_status"] == ITEM_REJECTED and item["采样深度"] in passed_depths:
                item["superseded"] = True
            elif item["review_status"] == ITEM_REJECTED:
                item["superseded"] = False

        active = [item for item in sheet["items"] if not item.get("superseded")]
        active_statuses = [item["review_status"] for item in active]
        if active_statuses and all(status == ITEM_PASSED for status in active_statuses):
            sheet["status"] = SHEET_WAITING_ACCEPT
        elif any(status == ITEM_REJECTED for status in active_statuses):
            sheet["status"] = SHEET_PARTIAL_REJECTED
        else:
            sheet["status"] = SHEET_REVIEWING
        sheet["updated_at"] = _now()

    # ------------------------------------------------------------------ 批量送审
    def submit_for_review(
        self, sample_ids: list[int]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        """批量送审：返回（复核单或None, 提示语, 被拦截行清单）。"""
        if not sample_ids:
            return None, "未选择任何沉积物样品", []

        rows = store.rows(self.MODULE)

        # 锁外只做与并发状态无关的存在性校验；「复核中/重复」判定必须放进锁内，
        # 否则并发提交时会读到其它线程刚改的状态而误拦。
        candidates: list[dict[str, Any]] = []
        rejected_rows: list[dict[str, Any]] = []
        for sample_id in sample_ids:
            row = next((item for item in rows if int(item.get("id", 0)) == sample_id), None)
            if row is None:
                rejected_rows.append({
                    "sample_id": sample_id, "采样站点": "", "采样深度": "",
                    "原因": "样品不存在或已归档",
                })
                continue
            candidates.append(row)

        if not candidates:
            return None, "所选样品均不满足送审条件", rejected_rows

        with self._submit_lock:
            valid_rows: list[dict[str, Any]] = []
            for row in candidates:
                if row.get("status") == "复核中" or self._in_active_sheet(int(row["id"])):
                    rejected_rows.append({
                        "sample_id": int(row["id"]),
                        "采样站点": row.get("采样站点", ""), "采样深度": row.get("采样深度", ""),
                        "原因": "该样品已在剖面复核单中，不能重复送审",
                    })
                    continue
                if row.get("status") != "已提交":
                    rejected_rows.append({
                        "sample_id": int(row["id"]),
                        "采样站点": row.get("采样站点", ""), "采样深度": row.get("采样深度", ""),
                        "原因": f"只有「已提交」的样品可以送审，当前状态为「{row.get('status')}」",
                    })
                    continue
                valid_rows.append(row)

            if not valid_rows:
                return None, "所选样品均不满足送审条件", rejected_rows

            stations = {str(row.get("采样站点", "")) for row in valid_rows}
            # 不同站点样品不能归入同一剖面：以提交顺序中第一个合法样品的站点为剖面站点，
            # 其余站点按行拦截，明确指出被拦的是哪一行。
            station = str(valid_rows[0].get("采样站点", ""))
            if len(stations) > 1:
                kept_rows: list[dict[str, Any]] = []
                for row in valid_rows:
                    if str(row.get("采样站点", "")) == station:
                        kept_rows.append(row)
                    else:
                        rejected_rows.append({
                            "sample_id": int(row["id"]),
                            "采样站点": row.get("采样站点", ""), "采样深度": row.get("采样深度", ""),
                            "原因": f"跨区域送审被拦：剖面复核单只接受「{station}」的样品，该行属于「{row.get('采样站点', '')}」",
                        })
                valid_rows = kept_rows

            sheet = self._current_sheet(station)
            if sheet is None:
                sheet = {
                    "id": store.next_review_sheet_id(),
                    "采样站点": station,
                    "status": SHEET_REVIEWING,
                    "created_at": _now(),
                    "updated_at": _now(),
                    "items": [],
                    "history": [],
                }
                store.review_sheets.append(sheet)
                sheet["history"].append({
                    "time": sheet["created_at"], "action": "创建复核单",
                    "detail": f"站点「{station}」剖面批量送审，共 {len(valid_rows)} 个样品",
                })
                message = f"已生成剖面复核单 #{sheet['id']}"
            else:
                message = f"该剖面已有进行中的复核单 #{sheet['id']}，新送审样品并入原单"

            existing_sample_ids = {int(item["sample_id"]) for item in sheet["items"]}
            # 并发重试：整批样品都已在当前单中时，幂等返回原单而不是报错。
            if valid_rows and all(int(row["id"]) in existing_sample_ids for row in valid_rows):
                return sheet, f"所选样品均已在当前复核单 #{sheet['id']} 中，未重复生成复核单", rejected_rows
            added = 0
            for row in valid_rows:
                sample_id = int(row["id"])
                if sample_id in existing_sample_ids:
                    # 并发/重复提交同一剖面：不重复生成明细，只保留一份。
                    continue
                snapshot = self._snapshot_sample(row)
                sheet["items"].append({
                    "item_id": len(sheet["items"]) + 1,
                    "sample_id": sample_id,
                    **snapshot,
                    "review_status": ITEM_PENDING,
                    "退回原因": None,
                    "需要补测": [],
                    "replacement_of": None,
                    "superseded": False,
                    "复核记录": [{
                        "time": _now(), "action": "送审",
                        "detail": "随剖面复核单批量送审",
                    }],
                })
                row["status"] = "复核中"
                row["pending"] = True
                added += 1

            if added == 0 and "已生成" not in message:
                message = f"所选样品均已在当前复核单 #{sheet['id']} 中，未重复生成复核单"
            sheet["history"].append({
                "time": _now(), "action": "批量送审",
                "detail": f"本次新增 {added} 条待复核明细，拦截 {len(rejected_rows)} 行",
            })
            self._recompute_sheet_status(sheet)
            return sheet, message, rejected_rows

    def _in_active_sheet(self, sample_id: int) -> bool:
        for sheet in store.review_sheets:
            if sheet["status"] not in ACTIVE_SHEET_STATUSES:
                continue
            if any(int(item["sample_id"]) == sample_id for item in sheet["items"]):
                return True
        return False

    # ------------------------------------------------------------------ 复核结论
    def review_items(
        self, sheet_id: int, decisions: list[dict[str, Any]]
    ) -> tuple[dict[str, Any] | None, str]:
        sheet = self.get_review_sheet(sheet_id)
        if sheet is None:
            return None, f"剖面复核单 {sheet_id} 不存在"
        if sheet["status"] == SHEET_ACCEPTED:
            return None, f"复核单 #{sheet_id} 已受理归档，不能再录入复核结论"
        if not decisions:
            return None, "未提供任何复核结论"

        rows = store.rows(self.MODULE)
        processed = 0
        for decision in decisions:
            sample_id = int(decision.get("sample_id", 0))
            result = str(decision.get("result", "")).strip()
            item = next(
                (entry for entry in sheet["items"]
                 if int(entry["sample_id"]) == sample_id and entry["review_status"] == ITEM_PENDING),
                None,
            )
            if item is None:
                continue
            reason = str(decision.get("reason", "") or "").strip()
            supplements = [
                str(value).strip()
                for value in decision.get("supplements", [])
                if str(value).strip()
            ]
            if result == "通过":
                item["review_status"] = ITEM_PASSED
                item["退回原因"] = None
                item["需要补测"] = []
                detail = "复核通过"
            elif result == "退回":
                item["review_status"] = ITEM_REJECTED
                item["退回原因"] = reason or "检测结果复核不合格"
                item["需要补测"] = supplements
                detail = f"复核退回：{item['退回原因']}"
            else:
                continue
            item["复核记录"].append({"time": _now(), "action": result, "detail": detail})
            sample_row = next(
                (row for row in rows if int(row.get("id", 0)) == sample_id), None)
            if sample_row is not None:
                if result == "通过":
                    sample_row["status"] = "已复核"
                    sample_row["pending"] = False
                    sample_row["abnormal"] = False
                else:
                    sample_row["status"] = "复核退回"
                    sample_row["pending"] = True
                    sample_row["abnormal"] = True
            processed += 1

        if processed == 0:
            return None, "没有可录入结论的待复核明细（可能已复核或已被退回）"
        self._recompute_sheet_status(sheet)
        sheet["history"].append({
            "time": _now(), "action": "录入复核结论",
            "detail": f"本次处理 {processed} 条明细，复核单状态：{sheet['status']}",
        })
        return sheet, f"已录入 {processed} 条复核结论，复核单 #{sheet_id} 当前状态：{sheet['status']}"

    def accept_sheet(self, sheet_id: int) -> tuple[dict[str, Any] | None, str]:
        sheet = self.get_review_sheet(sheet_id)
        if sheet is None:
            return None, f"剖面复核单 {sheet_id} 不存在"
        if sheet["status"] == SHEET_ACCEPTED:
            return sheet, f"复核单 #{sheet_id} 已受理，请勿重复操作"
        active_items = [item for item in sheet["items"] if not item.get("superseded")]
        if any(item["review_status"] != ITEM_PASSED for item in active_items):
            blocked = [
                f"{item['采样深度']}米（{item['样号']}）：{item['退回原因'] or '尚待复核'}"
                for item in active_items if item["review_status"] != ITEM_PASSED
            ]
            return None, "仍有取样深度未通过复核，不能整单受理：" + "；".join(blocked)
        sheet["status"] = SHEET_ACCEPTED
        sheet["updated_at"] = _now()
        sheet["history"].append({"time": _now(), "action": "整单受理", "detail": "全部深度复核通过，复核单受理归档"})
        return sheet, f"复核单 #{sheet_id} 已受理，全部取样深度的复核证据可用于评价报告"

    # ------------------------------------------------------------------ 补交挂回原单
    def resubmit_samples(
        self, sheet_id: int, sample_ids: list[int]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        sheet = self.get_review_sheet(sheet_id)
        if sheet is None:
            return None, f"剖面复核单 {sheet_id} 不存在", []
        if sheet["status"] == SHEET_ACCEPTED:
            return None, f"复核单 #{sheet_id} 已受理，无需补交", []
        if not sample_ids:
            return None, "未选择补交样品", []

        rows = store.rows(self.MODULE)
        rejected_depths = {
            item["采样深度"]
            for item in sheet["items"] if item["review_status"] == ITEM_REJECTED
        }

        with self._submit_lock:
            rejected_rows: list[dict[str, Any]] = []
            valid_rows: list[dict[str, Any]] = []
            existing_sample_ids = {int(item["sample_id"]) for item in sheet["items"]}

            for sample_id in sample_ids:
                row = next((item for item in rows if int(item.get("id", 0)) == sample_id), None)
                if row is None:
                    rejected_rows.append({"sample_id": sample_id, "采样站点": "", "采样深度": "", "原因": "样品不存在或已归档"})
                    continue
                if str(row.get("采样站点", "")) != sheet["采样站点"]:
                    rejected_rows.append({
                        "sample_id": sample_id,
                        "采样站点": row.get("采样站点", ""), "采样深度": row.get("采样深度", ""),
                        "原因": f"补交样品不属于本复核单站点「{sheet['采样站点']}」",
                    })
                    continue
                if int(row["id"]) in existing_sample_ids:
                    rejected_rows.append({
                        "sample_id": sample_id,
                        "采样站点": row.get("采样站点", ""), "采样深度": row.get("采样深度", ""),
                        "原因": "该样品已在本复核单中，补交请登记新检测样品",
                    })
                    continue
                if str(row.get("采样深度", "")) not in rejected_depths:
                    rejected_rows.append({
                        "sample_id": sample_id,
                        "采样站点": row.get("采样站点", ""), "采样深度": row.get("采样深度", ""),
                        "原因": "该深度没有被退回的复核明细，不需要补交",
                    })
                    continue
                if row.get("status") not in ("已提交", "复核退回"):
                    rejected_rows.append({
                        "sample_id": sample_id,
                        "采样站点": row.get("采样站点", ""), "采样深度": row.get("采样深度", ""),
                        "原因": f"补交样品需为「已提交」状态，当前为「{row.get('status')}」",
                    })
                    continue
                valid_rows.append(row)

            if not valid_rows:
                return None, "没有可补交的样品", rejected_rows

            added = 0
            for row in valid_rows:
                sample_id = int(row["id"])
                depth = str(row.get("采样深度", ""))
                # 找到该深度最近一条被退回的明细，补交行挂在它后面，原值全部保留。
                predecessor = next(
                    (item for item in reversed(sheet["items"])
                     if item["采样深度"] == depth and item["review_status"] == ITEM_REJECTED),
                    None,
                )
                snapshot = self._snapshot_sample(row)
                sheet["items"].append({
                    "item_id": len(sheet["items"]) + 1,
                    "sample_id": sample_id,
                    **snapshot,
                    "review_status": ITEM_PENDING,
                    "退回原因": None,
                    "需要补测": [],
                    "replacement_of": predecessor["item_id"] if predecessor else None,
                    "superseded": False,
                    "复核记录": [{
                        "time": _now(), "action": "补交送审",
                        "detail": (
                            f"补交由明细 #{predecessor['item_id']}（样号 {predecessor['样号']}）退回的 {depth} 米项目"
                            if predecessor else f"补交 {depth} 米项目"
                        ),
                    }],
                })
                row["status"] = "复核中"
                row["pending"] = True
                added += 1
            sheet["history"].append({
                "time": _now(), "action": "补交挂单",
                "detail": f"{added} 个补交样品继续原复核单 #{sheet_id}，拦截 {len(rejected_rows)} 行",
            })
            self._recompute_sheet_status(sheet)
            return sheet, f"补交样品已挂回原复核单 #{sheet_id}，原退回明细继续保留可查", rejected_rows

    # ------------------------------------------------------------------ 报告可用证据
    def profile_evidence(self, station: str) -> dict[str, Any]:
        """汇总某站点全部复核单的按深度证据，供评价报告判断哪些依据可用。

        判据：同一深度的全部「活跃」明细（未被补交替代）均复核通过，该深度才可用于报告；
        被补交替代的退回行以 superseded=true 留痕，仍可回查原值但不参与阻塞判断。
        同一深度的每条平行样原值都单独保留。
        """
        depths: dict[str, list[dict[str, Any]]] = {}
        for sheet in store.review_sheets:
            if sheet["采样站点"] != station:
                continue
            for item in sheet["items"]:
                depths.setdefault(item["采样深度"], []).append({
                    "sheet_id": sheet["id"],
                    "sheet_status": sheet["status"],
                    "item_id": item["item_id"],
                    "sample_id": item["sample_id"],
                    "样号": item["样号"],
                    "采样深度": item["采样深度"],
                    "有机碳含量": item["有机碳含量"],
                    "重金属指标": item["重金属指标"],
                    "粒度组成": item["粒度组成"],
                    "review_status": item["review_status"],
                    "退回原因": item["退回原因"],
                    "需要补测": item["需要补测"],
                    "replacement_of": item["replacement_of"],
                    "superseded": bool(item.get("superseded")),
                })

        usable: list[dict[str, Any]] = []
        blocked: list[dict[str, Any]] = []
        all_depths: list[dict[str, Any]] = []
        for depth in sorted(depths, key=lambda value: float(value or 0)):
            entries = depths[depth]
            active = [entry for entry in entries if not entry["superseded"]]
            passed = [entry for entry in active if entry["review_status"] == ITEM_PASSED]
            all_depths.append({"采样深度": depth, "平行样": entries})
            if active and all(entry["review_status"] == ITEM_PASSED for entry in active):
                # 同深度平行样：每条原值都保留，报告可逐条引用。
                usable.append({"采样深度": depth, "证据条数": len(passed), "平行样": passed})
                continue

            pending = [entry for entry in active if entry["review_status"] == ITEM_PENDING]
            rejected = [entry for entry in active if entry["review_status"] == ITEM_REJECTED]
            reasons = sorted({
                entry["退回原因"] for entry in rejected if entry["退回原因"]
            })
            supplements = sorted({
                item for entry in rejected for item in entry["需要补测"]
            })
            blocked.append({
                "采样深度": depth,
                "阻塞原因": "；".join(reasons) if reasons else (
                    "该深度仍在复核中，尚未取得通过结论" if pending else "该深度没有有效复核证据"),
                "需要补测": supplements,
                "待复核条数": len(pending),
                "退回条数": len(rejected),
                "明细": entries,
            })
        return {
            "采样站点": station,
            "usable_depths": usable,
            "blocked_depths": blocked,
            "all_depths": all_depths,
        }
