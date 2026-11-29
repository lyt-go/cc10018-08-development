<template>
  <section class="page" data-module="report-evidence">
    <header class="page-head">
      <div>
        <h2>评价报告证据管理</h2>
        <p class="page-desc">
          报告证据只采纳剖面复核单中已通过复核的取样深度；起草时即可看到哪些依据现已能用、哪些仍须补证，未复核读数不会进入已提交报告的证据列表。
        </p>
      </div>
    </header>

    <form class="analysis-form" @submit.prevent="onPreview">
      <label>
        采样站点
        <input v-model="station" data-testid="station-input" placeholder="如：黄海监测站" required />
      </label>
      <label>
        覆盖深度（米，逗号分隔，留空=全剖面）
        <input v-model="depthInput" data-testid="depth-input" placeholder="5,15" />
      </label>
      <button class="btn primary" data-testid="preview-btn" type="submit">查看证据可用性</button>
    </form>

    <div v-if="feedback" class="feedback" :class="feedback.ok ? 'ok' : 'warn'" data-testid="report-feedback">
      {{ feedback.message }}
    </div>

    <template v-if="preview">
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">可用深度</span>
          <strong class="stat-value">{{ preview.可用深度数 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">阻塞深度</span>
          <strong class="stat-value">{{ preview.阻塞深度数 }}</strong>
        </article>
      </div>

      <h3>现已能用的依据（含每条平行样原值）</h3>
      <table class="data-table" data-testid="usable-table">
        <thead>
          <tr>
            <th>采样深度(米)</th>
            <th>样号</th>
            <th>有机碳读数</th>
            <th>重金属指标</th>
            <th>来源复核单</th>
            <th>复核状态</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="group in preview.可用依据" :key="group.采样深度">
            <tr v-for="evidence in group.平行样" :key="evidence.item_id">
              <td>{{ evidence.采样深度 }}</td>
              <td>{{ evidence.样号 }}</td>
              <td>{{ evidence.有机碳含量 }}</td>
              <td>{{ evidence.重金属指标 }}</td>
              <td>#{{ evidence.sheet_id }}（{{ evidence.sheet_status }}）</td>
              <td><span class="status-tag pass">{{ evidence.review_status }}</span></td>
            </tr>
          </template>
          <tr v-if="!preview.可用依据.length">
            <td colspan="6" class="empty-state">当前没有通过复核的深度可用于报告</td>
          </tr>
        </tbody>
      </table>

      <h3 style="margin-top:20px">仍须补证的深度（阻塞原因与补测项）</h3>
      <table class="data-table" data-testid="blocked-table">
        <thead>
          <tr>
            <th>采样深度(米)</th>
            <th>阻塞原因</th>
            <th>需要补测的样品/项目</th>
            <th>待复核/退回条数</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="blocked in preview.阻塞依据" :key="blocked.采样深度">
            <td>{{ blocked.采样深度 }}</td>
            <td>{{ blocked.阻塞原因 }}</td>
            <td>{{ blocked.需要补测.join('、') || '—' }}</td>
            <td>待复核 {{ blocked.待复核条数 }} / 退回 {{ blocked.退回条数 }}</td>
          </tr>
          <tr v-if="!preview.阻塞依据.length">
            <td colspan="4" class="empty-state">所选深度均已通过复核，可直接进入报告</td>
          </tr>
        </tbody>
      </table>

      <form class="draft-box" @submit.prevent="onCreateDraft">
        <h3>发起草稿受理</h3>
        <label>报告标题<input v-model="draftTitle" data-testid="draft-title" required /></label>
        <label>监测周期<input v-model="draftPeriod" placeholder="2026-09" required /></label>
        <label>评价海域<input v-model="draftArea" placeholder="黄海" required /></label>
        <label>编制人<input v-model="draftAuthor" placeholder="报告员" /></label>
        <button class="btn primary" data-testid="create-draft" type="submit">创建草稿（只覆盖所选深度）</button>
      </form>
    </template>

    <h3 style="margin-top:24px">报告档案与证据回查</h3>
    <table class="data-table" data-testid="reports-table">
      <thead>
        <tr>
          <th>ID</th>
          <th>报告标题</th>
          <th>关联站点/深度</th>
          <th>状态</th>
          <th>证据条数</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="report in reports" :key="Number(report.id)">
          <td>{{ report.id }}</td>
          <td>{{ report['报告标题'] }}</td>
          <td>{{ report._sediment_station || '—' }}｜{{ (report._requested_depths ?? []).join('、') || '—' }} 米</td>
          <td>
            <span :class="['status-tag', report.status === '已提交' ? 'pass' : 'pending']">{{ report.status }}</span>
            <span v-if="report._sediment_station && report._draft_ready === false" class="status-tag reject">待整单确认</span>
          </td>
          <td>{{ (report._evidence_snapshot ?? []).length }}</td>
          <td class="row-actions">
            <button
              v-if="report.status === '编写中' && report['_sediment_station']"
              class="link"
              type="button"
              :data-testid="`submit-report-${report.id}`"
              @click="onSubmitReport(Number(report.id))"
            >
              提交报告
            </button>
            <button class="link" type="button" :data-testid="`evidence-${report.id}`" @click="onViewEvidence(Number(report.id))">
              回查证据
            </button>
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="evidenceDetail" class="evidence-modal" data-testid="evidence-modal">
      <div class="modal">
        <h3>{{ evidenceDetail.报告标题 }} —— 证据快照（{{ evidenceDetail.evidence_count }} 条）</h3>
        <p class="muted">
          状态：{{ evidenceDetail.报告状态 }}｜站点：{{ evidenceDetail.采样站点 }}｜深度：{{ evidenceDetail.覆盖深度.join('、') }} 米
        </p>
        <table class="data-table">
          <thead>
            <tr>
              <th>深度(米)</th>
              <th>样号</th>
              <th>有机碳读数</th>
              <th>重金属指标</th>
              <th>复核单</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in evidenceDetail.evidence" :key="item.item_id">
              <td>{{ item.采样深度 }}</td>
              <td>{{ item.样号 }}</td>
              <td>{{ item.有机碳含量 }}</td>
              <td>{{ item.重金属指标 }}</td>
              <td>#{{ item.sheet_id }}</td>
            </tr>
            <tr v-if="!evidenceDetail.evidence.length">
              <td colspan="5" class="empty-state">该报告尚未纳入任何已复核证据（草稿或提交被拦截）</td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions" style="margin-top:12px">
          <button class="btn" type="button" @click="evidenceDetail = null">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  createReportDraft,
  getReportEvidence,
  previewEvidence,
  submitReport,
} from '@/api/review-service'
import type { EvidencePreview, ReportEvidence } from '@/api/review-types'
import type { EntryRow } from '@/data/types'

type ReportRow = EntryRow & {
  _sediment_station?: string
  _requested_depths?: string[]
  _draft_ready?: boolean
  _evidence_snapshot?: unknown[]
}

const station = ref('黄海监测站')
const depthInput = ref('5,15')
const preview = ref<EvidencePreview | null>(null)
const reports = ref<ReportRow[]>([])
const feedback = ref<{ ok: boolean; message: string } | null>(null)
const errorMessage = ref('')
const evidenceDetail = ref<ReportEvidence | null>(null)

const draftTitle = ref('')
const draftPeriod = ref('')
const draftArea = ref('')
const draftAuthor = ref('')

function parseDepths(): string[] {
  return depthInput.value
    .split(/[，,]/)
    .map((value) => value.trim())
    .filter(Boolean)
}

async function onPreview() {
  errorMessage.value = ''
  try {
    preview.value = await previewEvidence(station.value, parseDepths())
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '证据预览失败'
  }
}

async function onSubmitReport(reportId: number) {
  errorMessage.value = ''
  try {
    const result = await submitReport(reportId)
    feedback.value = { ok: result.ok, message: result.message }
    await loadReports()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '报告提交失败'
  }
}

async function onCreateDraft() {
  errorMessage.value = ''
  try {
    const result = await createReportDraft({
      title: draftTitle.value,
      period: draftPeriod.value,
      area: draftArea.value,
      station: station.value,
      depths: parseDepths(),
      author: draftAuthor.value,
    })
    feedback.value = { ok: result.ok, message: result.message }
    await loadReports()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '草稿创建失败'
  }
}

async function onViewEvidence(reportId: number) {
  try {
    evidenceDetail.value = await getReportEvidence(reportId)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '证据回查失败'
  }
}

async function loadReports() {
  const page = await listEntries('assessment_report', {})
  reports.value = page.items as ReportRow[]
}

onMounted(async () => {
  await Promise.all([onPreview(), loadReports()])
})
</script>

<style scoped>
.feedback { border-radius: 8px; padding: 10px 12px; margin: 8px 0; font-size: 13px; }
.feedback.ok { background: #ecfdf3; border: 1px solid #75e0a7; color: #067647; }
.feedback.warn { background: #fffaeb; border: 1px solid #fedf89; color: #b54708; }
.draft-box { margin-top: 16px; padding: 14px; background: #fff; border: 1px solid var(--border); border-radius: 10px; display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; }
.draft-box h3 { width: 100%; margin: 0; }
.draft-box label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.draft-box input { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; }
.status-tag { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; margin-right: 4px; }
.status-tag.pass { background: #ecfdf3; color: #067647; }
.status-tag.reject { background: #fef3f2; color: #b42318; }
.status-tag.pending { background: #fffaeb; color: #b54708; }
.evidence-modal { position: fixed; inset: 0; background: rgb(15 23 42 / 35%); display: grid; place-items: center; padding: 20px; z-index: 30; }
.evidence-modal .modal { width: min(760px, 100%); max-height: 88vh; overflow: auto; background: #fff; border-radius: 12px; padding: 20px; }
.muted { color: var(--muted); font-size: 12px; }
</style>
