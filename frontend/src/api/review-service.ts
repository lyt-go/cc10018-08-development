/** 剖面复核与报告证据接口封装：固定路径，先于通用资源路由注册。 */
import { request } from './client'
import type {
  EvidencePreview,
  ProfileEvidence,
  ReportEvidence,
  ReviewActionResult,
  ReviewSheet,
} from './review-types'

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

// ---------------------------------------------------------------- 剖面复核单
export async function listReviewSheets(station?: string): Promise<{ items: ReviewSheet[]; total: number }> {
  const query = station ? `?station=${encodeURIComponent(station)}` : ''
  return getJson(`/api/review-sheets${query}`)
}

export function getReviewSheet(id: number): Promise<ReviewSheet> {
  return getJson(`/api/review-sheets/${id}`)
}

export function submitForReview(sampleIds: number[]): Promise<ReviewActionResult> {
  return postJson('/api/review-sheets/submit', { sample_ids: sampleIds })
}

export function recordReviewDecisions(
  sheetId: number,
  decisions: { sample_id: number; result: string; reason?: string; supplements?: string[] }[],
): Promise<ReviewActionResult> {
  return postJson(`/api/review-sheets/${sheetId}/decisions`, { decisions })
}

export function acceptReviewSheet(sheetId: number): Promise<ReviewActionResult> {
  return postJson(`/api/review-sheets/${sheetId}/accept`, {})
}

export function resubmitToSheet(sheetId: number, sampleIds: number[]): Promise<ReviewActionResult> {
  return postJson(`/api/review-sheets/${sheetId}/resubmit`, { sample_ids: sampleIds })
}

export function getProfileEvidence(station: string): Promise<ProfileEvidence> {
  return getJson(`/api/sediment-profile/${encodeURIComponent(station)}`)
}

// ---------------------------------------------------------------- 评价报告证据
export function previewEvidence(station: string, depths: string[]): Promise<EvidencePreview> {
  return postJson('/api/report-evidence/preview', { station, depths })
}

export function createReportDraft(input: {
  title: string
  period: string
  area: string
  station: string
  depths: string[]
  author?: string
}): Promise<ReviewActionResult> {
  return postJson('/api/assessment-report/draft', input)
}

export function submitReport(reportId: number): Promise<ReviewActionResult> {
  return postJson(`/api/assessment-report/${reportId}/submit`, {})
}

export function getReportEvidence(reportId: number): Promise<ReportEvidence> {
  return getJson(`/api/assessment-report/${reportId}/evidence`)
}

export function getEvidenceReferences(): Promise<{
  items: Record<string, unknown>[]
  total: number
}> {
  return getJson('/api/report-evidence/references')
}

export function getAcceptedSheets(station: string): Promise<{
  采样站点: string
  sheets: Record<string, unknown>[]
}> {
  return getJson(`/api/report-evidence/accepted-sheets/${encodeURIComponent(station)}`)
}
