/** 剖面复核单与评价报告证据的领域类型，与后端 routers/review.py 的返回结构对齐。 */

export type ReviewItemStatus = '待复核' | '已通过' | '已退回'

export type SheetStatus = '复核中' | '部分退回' | '待整单确认' | '已受理'

export type RejectedRow = {
  sample_id: number
  采样站点: string
  采样深度: string
  原因: string
}

export type ReviewItem = {
  item_id: number
  sample_id: number
  采样深度: string
  样号: string
  粒度组成: string
  有机碳含量: string
  重金属指标: string
  分析人: string
  分析日期: string
  review_status: ReviewItemStatus
  退回原因: string | null
  需要补测: string[]
  replacement_of: number | null
  superseded: boolean
  复核记录: { time: string; action: string; detail: string }[]
}

export type ReviewSheet = {
  id: number
  采样站点: string
  status: SheetStatus
  created_at: string
  updated_at: string
  items: ReviewItem[]
  history: { time: string; action: string; detail: string }[]
}

export type ReviewActionResult = {
  ok: boolean
  message: string
  sheet: ReviewSheet | null
  entry?: Record<string, unknown> | null
  rejected_rows: RejectedRow[]
}

export type ParallelEvidence = {
  sheet_id: number
  sheet_status: SheetStatus
  item_id: number
  sample_id: number
  样号: string
  采样深度: string
  有机碳含量: string
  重金属指标: string
  粒度组成: string
  review_status: ReviewItemStatus
  退回原因: string | null
  需要补测: string[]
  replacement_of: number | null
  superseded: boolean
}

export type UsableDepth = {
  采样深度: string
  证据条数: number
  平行样: ParallelEvidence[]
}

export type BlockedDepth = {
  采样深度: string
  阻塞原因: string
  需要补测: string[]
  待复核条数: number
  退回条数: number
  明细: ParallelEvidence[]
}

export type ProfileEvidence = {
  采样站点: string
  usable_depths: UsableDepth[]
  blocked_depths: BlockedDepth[]
  all_depths: { 采样深度: string; 平行样: ParallelEvidence[] }[]
}

export type EvidencePreview = {
  采样站点: string
  覆盖深度: string | string[]
  可用依据: UsableDepth[]
  阻塞依据: BlockedDepth[]
  可用深度数: number
  阻塞深度数: number
}

export type ReportEvidence = {
  ok: boolean
  report_id: number
  报告标题: string
  报告状态: string
  采样站点: string
  覆盖深度: string[]
  evidence: ParallelEvidence[]
  evidence_count: number
  log: { time: string; action: string; detail: string }[]
}
