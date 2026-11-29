"""剖面批量送审与评价报告证据闸的端到端测试。

覆盖业务规则：
1. 同一剖面不同深度批量送审生成一张剖面复核单，并发只保留一份当前单；
2. 跨站点送审逐行拦截并指出被拦的是哪一行；
3. 复核结论按深度记录，退回原值留痕，补交样品挂回原单且保留每条原值（含平行样）；
4. 评价报告只采纳已通过复核的深度，草稿区分可继续/待整单确认；
5. 未复核读数不能进入已提交报告证据列表，提交时固化快照支持回查。
"""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _create_sample(station: str, depth: str, code: str, *, toc: str = "1.2",
                   metals: str = "Cu:18.5 Pb:22.3") -> int:
    """登记沉积物样品并推进到「已提交」，返回样品 id。"""
    resp = client.post("/api/sediment_analysis", json={"values": {
        "采样站点": station, "采样深度": depth, "样号": code,
        "粒度组成": "粉砂为主", "有机碳含量": toc, "重金属指标": metals,
        "分析人": "孙沉积", "分析日期": "2026-09-10", "备注说明": "测试样品",
    }})
    entry = resp.json()["entry"]
    sample_id = entry["id"]
    client.post(f"/api/sediment_analysis/{sample_id}/actions", json={"action": "开始分析"})
    client.post(f"/api/sediment_analysis/{sample_id}/actions", json={"action": "提交结果"})
    return sample_id


class TestProfileReviewSheet:
    """剖面复核单的生成、拦截与并发规则。"""

    def test_batch_submit_generates_one_sheet_for_profile(self):
        station = "规则验证站-批量"
        ids = [
            _create_sample(station, "5", "R1-S5"),
            _create_sample(station, "15", "R1-D15"),
        ]
        resp = client.post("/api/review-sheets/submit", json={"sample_ids": ids})
        data = resp.json()
        assert data["ok"] is True
        sheet = data["sheet"]
        assert len(sheet["items"]) == 2
        assert sheet["status"] == "复核中"
        # 样品状态同步进入复核中
        for sample_id in ids:
            row = client.get(f"/api/sediment_analysis/{sample_id}").json()
            assert row["status"] == "复核中"

    def test_cross_station_rows_are_rejected_individually(self):
        station_a = "规则验证站-甲"
        station_b = "规则验证站-乙"
        a_id = _create_sample(station_a, "5", "R2-A5")
        b_id = _create_sample(station_b, "5", "R2-B5")
        resp = client.post("/api/review-sheets/submit", json={"sample_ids": [a_id, b_id]})
        data = resp.json()
        assert data["ok"] is True  # 主站点样品仍然建单成功
        assert data["sheet"]["采样站点"] == station_a
        rejected = data["rejected_rows"]
        assert len(rejected) == 1
        assert rejected[0]["sample_id"] == b_id
        assert "跨区域送审被拦" in rejected[0]["原因"]
        # 被拦样品没有被改成复核中
        assert client.get(f"/api/sediment_analysis/{b_id}").json()["status"] == "已提交"

    def test_non_submitted_sample_cannot_be_sent(self):
        station = "规则验证站-状态"
        resp = client.post("/api/sediment_analysis", json={"values": {
            "采样站点": station, "采样深度": "5", "样号": "R3-NEW",
            "粒度组成": "粉砂", "有机碳含量": "1", "重金属指标": "Cu:1",
            "分析人": "孙", "分析日期": "2026-09-10", "备注说明": ""}})
        fresh_id = resp.json()["entry"]["id"]  # 待分析，未提交
        ok_id = _create_sample(station, "15", "R3-OK")
        data = client.post("/api/review-sheets/submit",
                           json={"sample_ids": [fresh_id, ok_id]}).json()
        assert data["ok"] is True
        reasons = {row["sample_id"]: row["原因"] for row in data["rejected_rows"]}
        assert fresh_id in reasons
        assert "已提交" in reasons[fresh_id]

    def test_concurrent_submit_creates_single_current_sheet(self):
        station = "规则验证站-并发"
        ids = [_create_sample(station, str(i + 1), f"R4-{i}") for i in range(6)]
        sheet_ids: list[int | None] = []

        def worker() -> None:
            local = TestClient(app)
            result = local.post("/api/review-sheets/submit", json={"sample_ids": ids}).json()
            sheet_ids.append(result["sheet"]["id"] if result["sheet"] else None)

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert len({sid for sid in sheet_ids if sid is not None}) == 1
        sheets = client.get(f"/api/review-sheets?station={station}").json()["items"]
        assert len(sheets) == 1
        assert len(sheets[0]["items"]) == 6  # 无重复明细

    def test_direct_review_action_on_sample_is_blocked(self):
        station = "规则验证站-动作"
        sample_id = _create_sample(station, "5", "R5-S5")
        result = client.post(
            f"/api/sediment_analysis/{sample_id}/actions",
            json={"action": "复核通过"},
        ).json()
        assert result["ok"] is False
        assert "剖面复核单" in result["message"]


class TestReviewDecisionsAndResubmit:
    """复核退回、补交挂单与平行样原值保留。"""

    def _build_sheet(self, station: str, depths_with_codes: list[tuple[str, str]]):
        ids = [_create_sample(station, depth, code) for depth, code in depths_with_codes]
        sheet = client.post("/api/review-sheets/submit", json={"sample_ids": ids}).json()["sheet"]
        return sheet["id"], ids

    def test_partial_rejection_keeps_original_values(self):
        station = "规则验证站-退回"
        sheet_id, ids = self._build_sheet(station, [
            ("5", "R6-S5A"), ("5", "R6-S5B"),
            ("15", "R6-D15A"), ("15", "R6-D15B"),
        ])
        decisions = [
            {"sample_id": ids[0], "result": "通过"},
            {"sample_id": ids[1], "result": "通过"},
            {"sample_id": ids[2], "result": "退回",
             "reason": "15米重金属结果被退回", "supplements": ["重金属指标"]},
            {"sample_id": ids[3], "result": "退回",
             "reason": "15米重金属平行样被退回", "supplements": ["重金属指标"]},
        ]
        result = client.post(f"/api/review-sheets/{sheet_id}/decisions",
                             json={"decisions": decisions}).json()
        assert result["ok"] is True
        assert result["sheet"]["status"] == "部分退回"

        sheet = client.get(f"/api/review-sheets/{sheet_id}").json()
        rejected = [item for item in sheet["items"] if item["review_status"] == "已退回"]
        assert len(rejected) == 2
        # 每条原值都保留，平行样没有被合并
        codes = {item["样号"] for item in rejected}
        assert codes == {"R6-D15A", "R6-D15B"}
        assert all(item["有机碳含量"] for item in rejected)
        assert all(item["需要补测"] == ["重金属指标"] for item in rejected)

    def test_accept_blocked_while_depth_pending(self):
        station = "规则验证站-受理拦截"
        sheet_id, ids = self._build_sheet(station, [("5", "R7-S5"), ("15", "R7-D15")])
        client.post(f"/api/review-sheets/{sheet_id}/decisions",
                    json={"decisions": [{"sample_id": ids[0], "result": "通过"}]})
        result = client.post(f"/api/review-sheets/{sheet_id}/accept").json()
        assert result["ok"] is False
        assert "15" in result["message"]

    def test_resubmit_continues_original_sheet_and_preserves_history(self):
        station = "规则验证站-补交"
        sheet_id, ids = self._build_sheet(station, [("5", "R8-S5"), ("15", "R8-D15")])
        client.post(f"/api/review-sheets/{sheet_id}/decisions", json={"decisions": [
            {"sample_id": ids[0], "result": "通过"},
            {"sample_id": ids[1], "result": "退回",
             "reason": "15米重金属被退回", "supplements": ["重金属指标"]},
        ]})
        # 登记补测样品（新样品行），挂回原单
        new_id = _create_sample(station, "15", "R8-D15-R", metals="Cu:20.0 Pb:24.0")
        result = client.post(f"/api/review-sheets/{sheet_id}/resubmit",
                             json={"sample_ids": [new_id]}).json()
        assert result["ok"] is True
        assert result["sheet"]["id"] == sheet_id  # 仍是同一张复核单

        sheet = client.get(f"/api/review-sheets/{sheet_id}").json()
        assert len(sheet["items"]) == 3
        replacement = next(item for item in sheet["items"] if item["样号"] == "R8-D15-R")
        old_rejected = next(item for item in sheet["items"] if item["样号"] == "R8-D15")
        assert replacement["replacement_of"] == old_rejected["item_id"]
        # 原退回行仍在且原值未被覆盖
        assert old_rejected["review_status"] == "已退回"
        assert old_rejected["重金属指标"] != replacement["重金属指标"]

        # 补交通过后，旧退回行转为留痕，整单可以受理
        client.post(f"/api/review-sheets/{sheet_id}/decisions",
                    json={"decisions": [{"sample_id": new_id, "result": "通过"}]})
        sheet = client.get(f"/api/review-sheets/{sheet_id}").json()
        assert sheet["status"] == "待整单确认"
        assert old_rejected["样号"] in {
            item["样号"] for item in sheet["items"] if item.get("superseded")}
        accept = client.post(f"/api/review-sheets/{sheet_id}/accept").json()
        assert accept["ok"] is True
        assert accept["sheet"]["status"] == "已受理"


class TestReportEvidenceGate:
    """评价报告证据闸与草稿受理。"""

    def _reviewed_profile(self, station: str) -> int:
        ids = [
            _create_sample(station, "5", "R9-S5A", toc="1.2"),
            _create_sample(station, "5", "R9-S5B", toc="1.25"),
            _create_sample(station, "15", "R9-D15A", toc="3.8"),
        ]
        sheet = client.post("/api/review-sheets/submit", json={"sample_ids": ids}).json()["sheet"]
        client.post(f"/api/review-sheets/{sheet['id']}/decisions", json={"decisions": [
            {"sample_id": ids[0], "result": "通过"},
            {"sample_id": ids[1], "result": "通过"},
            {"sample_id": ids[2], "result": "退回",
             "reason": "15米重金属被退回", "supplements": ["重金属指标", "有机碳含量"]},
        ]})
        return sheet["id"]

    def test_preview_shows_usable_and_blocked_depths(self):
        station = "规则验证站-预览"
        self._reviewed_profile(station)
        preview = client.post("/api/report-evidence/preview",
                              json={"station": station, "depths": ["5", "15"]}).json()
        assert [item["采样深度"] for item in preview["可用依据"]] == ["5"]
        blocked = preview["阻塞依据"][0]
        assert blocked["采样深度"] == "15"
        assert "重金属" in blocked["阻塞原因"]
        assert "重金属指标" in blocked["需要补测"]

    def test_surface_draft_can_continue_full_profile_must_wait(self):
        station = "规则验证站-草稿"
        self._reviewed_profile(station)
        surface = client.post("/api/assessment-report/draft", json={
            "title": "表层草稿", "period": "2026-09", "area": "黄海",
            "station": station, "depths": ["5"], "author": "报告员",
        }).json()
        assert surface["ok"] is True
        assert surface["entry"]["_draft_ready"] is True

        full = client.post("/api/assessment-report/draft", json={
            "title": "全剖面草稿", "period": "2026-09", "area": "黄海",
            "station": station, "depths": ["5", "15"], "author": "报告员",
        }).json()
        assert full["entry"]["_draft_ready"] is False
        assert "待整单确认" in full["message"]

    def test_submit_blocks_unreviewed_depth_and_keeps_evidence_clean(self):
        station = "规则验证站-提交拦截"
        self._reviewed_profile(station)
        draft = client.post("/api/assessment-report/draft", json={
            "title": "待拦截草稿", "period": "2026-09", "area": "黄海",
            "station": station, "depths": ["5", "15"],
        }).json()["entry"]
        result = client.post(f"/api/assessment-report/{draft['id']}/submit").json()
        assert result["ok"] is False
        assert "15" in result["message"]
        # 被拦截的报告证据列表为空：未复核读数不得进入
        evidence = client.get(f"/api/assessment-report/{draft['id']}/evidence").json()
        assert evidence["evidence_count"] == 0
        report = client.get(f"/api/assessment_report/{draft['id']}").json()
        assert report["status"] == "编写中"

    def test_surface_report_only_cites_reviewed_parallel_values(self):
        station = "规则验证站-表层报告"
        self._reviewed_profile(station)
        draft = client.post("/api/assessment-report/draft", json={
            "title": "表层报告", "period": "2026-09", "area": "黄海",
            "station": station, "depths": ["5"],
        }).json()["entry"]
        submitted = client.post(f"/api/assessment-report/{draft['id']}/submit").json()
        assert submitted["ok"] is True
        evidence = client.get(f"/api/assessment-report/{draft['id']}/evidence").json()
        assert evidence["evidence_count"] == 2  # 两条平行样原值都纳入
        assert {item["样号"] for item in evidence["evidence"]} == {"R9-S5A", "R9-S5B"}
        assert all(item["review_status"] == "已通过" for item in evidence["evidence"])

    def test_evidence_snapshot_is_immutable_after_submission(self):
        station = "规则验证站-快照"
        sheet_id = self._reviewed_profile(station)
        # 找到 15 米样品并补交通过、整单受理
        sheet = client.get(f"/api/review-sheets/{sheet_id}").json()
        rejected_sample = next(
            item["sample_id"] for item in sheet["items"] if item["样号"] == "R9-D15A")
        new_id = _create_sample(station, "15", "R10-D15-R", metals="Cu:19.9 Pb:23.5")
        client.post(f"/api/review-sheets/{sheet_id}/resubmit", json={"sample_ids": [new_id]})
        client.post(f"/api/review-sheets/{sheet_id}/decisions",
                    json={"decisions": [{"sample_id": new_id, "result": "通过"}]})
        client.post(f"/api/review-sheets/{sheet_id}/accept")

        draft = client.post("/api/assessment-report/draft", json={
            "title": "全剖面报告", "period": "2026-09", "area": "黄海",
            "station": station, "depths": ["5", "15"],
        }).json()["entry"]
        client.post(f"/api/assessment-report/{draft['id']}/submit")
        before = client.get(f"/api/assessment-report/{draft['id']}/evidence").json()

        # 后续再登记新样品/新复核单，不影响已提交报告的快照
        extra = _create_sample(station, "30", "R10-D30")
        new_sheet = client.post("/api/review-sheets/submit", json={"sample_ids": [extra]}).json()["sheet"]
        client.post(f"/api/review-sheets/{new_sheet['id']}/decisions",
                    json={"decisions": [{"sample_id": extra, "result": "通过"}]})
        after = client.get(f"/api/assessment-report/{draft['id']}/evidence").json()
        assert before["evidence"] == after["evidence"]
        assert all("30" != item["采样深度"] for item in after["evidence"])

        # 引用回查能找到这份报告使用的证据
        refs = client.get("/api/report-evidence/references").json()["items"]
        assert any(ref["report_id"] == draft["id"] and ref["样号"] == "R10-D15-R" for ref in refs)


class TestSeedScenarioAcceptance:
    """按需求脚本验收：黄海监测站 5 米、15 米送审 → 退回 15 米 → 表层报告 → 补交 → 核对。"""

    def test_huanghai_full_acceptance_script(self):
        # 种子数据：黄海站 5 米两条、15 米两条，均为已提交
        rows = client.get("/api/sediment_analysis?采样站点=黄海监测站").json()["items"]
        huanghai = [row["id"] for row in rows]
        assert len(huanghai) == 4
        submit = client.post("/api/review-sheets/submit", json={"sample_ids": huanghai}).json()
        sheet_id = submit["sheet"]["id"]
        assert submit["sheet"]["采样站点"] == "黄海监测站"

        decisions = []
        for row in submit["sheet"]["items"]:
            if row["采样深度"] == "5":
                decisions.append({"sample_id": row["sample_id"], "result": "通过"})
            else:
                decisions.append({
                    "sample_id": row["sample_id"], "result": "退回",
                    "reason": "15米重金属结果被退回", "supplements": ["重金属指标"],
                })
        client.post(f"/api/review-sheets/{sheet_id}/decisions", json={"decisions": decisions})
        sheet = client.get(f"/api/review-sheets/{sheet_id}").json()
        assert sheet["status"] == "部分退回"

        # 尝试提交表层报告：当下可继续（只覆盖 5 米）
        surface_draft = client.post("/api/assessment-report/draft", json={
            "title": "黄海表层沉积物评价", "period": "2026-09", "area": "黄海",
            "station": "黄海监测站", "depths": ["5"],
        }).json()
        assert surface_draft["entry"]["_draft_ready"] is True
        surface_submit = client.post(
            f"/api/assessment-report/{surface_draft['entry']['id']}/submit").json()
        assert surface_submit["ok"] is True

        # 全剖面报告此时必须待整单确认
        full_draft = client.post("/api/assessment-report/draft", json={
            "title": "黄海全剖面评价", "period": "2026-09", "area": "黄海",
            "station": "黄海监测站", "depths": ["5", "15"],
        }).json()
        assert full_draft["entry"]["_draft_ready"] is False
        blocked_submit = client.post(
            f"/api/assessment-report/{full_draft['entry']['id']}/submit").json()
        assert blocked_submit["ok"] is False

        # 补交 15 米深层项目，继续原复核单
        new_ids = [
            _create_sample("黄海监测站", "15", "HH-D15-R1", metals="Cu:20.1 Pb:24.0"),
            _create_sample("黄海监测站", "15", "HH-D15-R2", metals="Cu:19.8 Pb:23.7"),
        ]
        resubmit = client.post(
            f"/api/review-sheets/{sheet_id}/resubmit", json={"sample_ids": new_ids}).json()
        assert resubmit["ok"] is True
        assert resubmit["sheet"]["id"] == sheet_id
        client.post(f"/api/review-sheets/{sheet_id}/decisions", json={"decisions": [
            {"sample_id": sample_id, "result": "通过"} for sample_id in new_ids
        ]})
        accept = client.post(f"/api/review-sheets/{sheet_id}/accept").json()
        assert accept["ok"] is True

        # 全剖面报告重新提交成功
        full_submit = client.post(
            f"/api/assessment-report/{full_draft['entry']['id']}/submit").json()
        assert full_submit["ok"] is True

        # 核对原单受理与两份报告分别引用的深度
        accepted = client.get(
            "/api/report-evidence/accepted-sheets/黄海监测站").json()["sheets"]
        assert any(item["sheet_id"] == sheet_id and item["已受理"] for item in accepted)
        surface_ev = client.get(
            f"/api/assessment-report/{surface_draft['entry']['id']}/evidence").json()
        full_ev = client.get(
            f"/api/assessment-report/{full_draft['entry']['id']}/evidence").json()
        assert {item["采样深度"] for item in surface_ev["evidence"]} == {"5"}
        assert {item["采样深度"] for item in full_ev["evidence"]} == {"5", "15"}
