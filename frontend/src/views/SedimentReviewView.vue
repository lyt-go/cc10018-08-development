<template>
  <section class="page" data-module="sediment-review">
    <header class="page-head">
      <div>
        <h2>剖面复核</h2>
        <p class="page-desc">
          选中同一监测站点的沉积物样品批量送审，生成一张剖面复核单。不同站点的样品不能归入同一剖面，跨区域行会被逐行拦截。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="submit-review" type="button" @click="onSubmitReview">
          批量送审（已选 {{ selectedIds.length }} 条）
        </button>
      </div>
    </header>

    <div v-if="feedback" class="feedback" :class="feedback.ok ? 'ok' : 'warn'" data-testid="review-feedback">
      {{ feedback.message }}
    </div>
    <div v-if="rejectedRows.length" class="reject-panel" data-testid="reject-panel">
      <h4>本次被拦截的样品行（{{ rejectedRows.length }}）</h4>
      <ul>
        <li v-for="row in rejectedRows" :key="`${row.sample_id}-${row.原因}`">
          样品 #{{ row.sample_id }}｜{{ row.采样站点 || '未知站点' }}｜{{ row.采样深度 || '-' }} 米 —— {{ row.原因 }}
        </li>
      </ul>
    </div>

    <h3>可送审沉积物样品</h3>
    <table class="data-table">
      <thead>
        <tr>
          <th>选择</th>
          <th>ID</th>
          <th>采样站点</th>
          <th>采样深度(米)</th>
          <th>样号</th>
          <th>有机碳含量</th>
          <th>重金属指标</th>
          <th>当前状态</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in samples" :key="String(row.id)" :data-status="String(row.status)">
          <td>
            <input
              type="checkbox"
              :data-testid="`pick-${row.id}`"
              :value="Number(row.id)"
              v-model="selectedIds"
              :disabled="!selectable(row)"
            />
          </td>
          <td>{{ row.id }}</td>
          <td>{{ row['采样站点'] }}</td>
          <td>{{ row['采样深度'] }}</td>
          <td>{{ row['样号'] ?? '—' }}</td>
          <td>{{ row['有机碳含量'] || '—' }}</td>
          <td>{{ row['重金属指标'] || '—' }}</td>
          <td>
            <span :class="['status-tag', statusClass(String(row.status))]">{{ row.status }}</span>
          </td>
        </tr>
      </tbody>
    </table>

    <h3 style="margin-top:24px">剖面复核单</h3>
    <div v-for="sheet in sheets" :key="sheet.id" class="sheet-card" :data-testid="`sheet-${sheet.id}`">
      <div class="sheet-head">
        <div>
          <strong>复核单 #{{ sheet.id }}｜{{ sheet['采样站点'] }}</strong>
          <span :class="['status-tag', sheetStatusClass(sheet.status)]">{{ sheet.status }}</span>
        </div>
        <div class="row-actions">
          <button class="btn" type="button" @click="toggleDetail(sheet.id)">
            {{ expanded === sheet.id ? '收起明细' : '查看明细' }}
          </button>
          <button
            class="btn primary"
            type="button"
            :data-testid="`accept-${sheet.id}`"
            :disabled="sheet.status === '已受理'"
            @click="onAccept(sheet.id)"
          >
            整单受理
          </button>
        </div>
      </div>

      <div v-if="expanded === sheet.id" class="sheet-detail">
        <table class="data-table">
          <thead>
            <tr>
              <th>深度(米)</th>
              <th>样号</th>
              <th>有机碳原值</th>
              <th>重金属原值</th>
              <th>复核状态</th>
              <th>阻塞原因 / 补测项</th>
              <th>复核操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in sheet.items" :key="item.item_id" :class="{ archived: item.superseded }">
              <td>{{ item['采样深度'] }}</td>
              <td>{{ item['样号'] }}<span v-if="item.superseded" class="archived-flag">（已留痕）</span></td>
              <td>{{ item['有机碳含量'] }}</td>
              <td>{{ item['重金属指标'] }}</td>
              <td>
                <span :class="['status-tag', itemStatusClass(item.review_status)]">{{ item.review_status }}</span>
              </td>
              <td>
                <template v-if="item.review_status === '已退回'">
                  <div>{{ item['退回原因'] }}</div>
                  <div class="muted">需补测：{{ item['需要补测'].join('、') || '—' }}</div>
                </template>
                <span v-else class="muted">—</span>
              </td>
              <td class="row-actions">
                <template v-if="item.review_status === '待复核'">
                  <button class="link" type="button" @click="onDecide(sheet.id, item.sample_id, '通过')">通过</button>
                  <button class="link danger" type="button" @click="onReject(sheet.id, item)">退回</button>
                </template>
                <span v-else class="muted">已结论</span>
              </td>
            </tr>
          </tbody>
        </table>

        <div v-if="resubmittableSamples(sheet).length" class="resubmit-box">
          <h4>补交挂单（仅列出该站点「已提交」的补测样品，挂回本单且保留原退回原值）</h4>
          <label v-for="sample in resubmittableSamples(sheet)" :key="Number(sample.id)" class="resubmit-item">
            <input type="checkbox" :value="Number(sample.id)" v-model="resubmitIds[sheet.id]" />
            #{{ sample.id }} {{ sample['样号'] }}｜{{ sample['采样深度'] }} 米｜{{ sample['重金属指标'] }}
          </label>
          <button
            class="btn primary"
            type="button"
            :data-testid="`resubmit-${sheet.id}`"
            @click="onResubmit(sheet.id)"
          >
            补交选中样品到本单
          </button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ samples.length }} 条沉积物样品，{{ sheets.length }} 张复核单</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  acceptReviewSheet,
  getReviewSheet,
  listReviewSheets,
  recordReviewDecisions,
  resubmitToSheet,
  submitForReview,
} from '@/api/review-service'
import type { RejectedRow, ReviewItem, ReviewSheet } from '@/api/review-types'
import type { EntryRow } from '@/data/types'

const samples = ref<EntryRow[]>([])
const sheets = ref<ReviewSheet[]>([])
const selectedIds = ref<number[]>([])
const rejectedRows = ref<RejectedRow[]>([])
const feedback = ref<{ ok: boolean; message: string } | null>(null)
const errorMessage = ref('')
const expanded = ref<number | null>(null)
const resubmitIds = reactive<Record<number, number[]>>({})

function selectable(row: EntryRow): boolean {
  return row.status === '已提交'
}

function statusClass(status: string): string {
  if (status === '已复核') return 'pass'
  if (status === '复核退回') return 'reject'
  if (status === '复核中') return 'pending'
  return 'neutral'
}

function sheetStatusClass(status: string): string {
  if (status === '已受理') return 'pass'
  if (status === '部分退回') return 'reject'
  if (status === '待整单确认') return 'pending'
  return 'neutral'
}

function itemStatusClass(status: string): string {
  if (status === '已通过') return 'pass'
  if (status === '已退回') return 'reject'
  return 'pending'
}

function resubmittableSamples(sheet: ReviewSheet): EntryRow[] {
  const onSheet = new Set(sheet.items.map((item) => item.sample_id))
  return samples.value.filter(
    (row) =>
      row['采样站点'] === sheet['采样站点'] &&
      row.status === '已提交' &&
      !onSheet.has(Number(row.id)),
  )
}

async function loadAll() {
  errorMessage.value = ''
  try {
    const [samplePage, sheetPage] = await Promise.all([
      listEntries('sediment_analysis', {}),
      listReviewSheets(),
    ])
    samples.value = samplePage.items
    sheets.value = sheetPage.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '数据加载失败'
  }
}

async function onSubmitReview() {
  errorMessage.value = ''
  if (!selectedIds.value.length) {
    feedback.value = { ok: false, message: '请先勾选同一站点需要送审的沉积物样品' }
    return
  }
  try {
    const result = await submitForReview(selectedIds.value)
    feedback.value = { ok: result.ok, message: result.message }
    rejectedRows.value = result.rejected_rows
    selectedIds.value = []
    await loadAll()
    if (result.sheet) expanded.value = result.sheet.id
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量送审失败'
  }
}

async function onDecide(sheetId: number, sampleId: number, result: string) {
  try {
    const outcome = await recordReviewDecisions(sheetId, [{ sample_id: sampleId, result }])
    feedback.value = { ok: outcome.ok, message: outcome.message }
    await loadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复核操作失败'
  }
}

async function onReject(sheetId: number, item: ReviewItem) {
  const reason = window.prompt(`请输入 ${item.样号}（${item['采样深度']}米）的退回原因`, '检测结果复核不合格')
  if (reason === null) return
  const supplementsRaw = window.prompt('需要补测的项目（用顿号分隔，可留空）', '重金属指标')
  const supplements = (supplementsRaw ?? '')
    .split(/[、,，]/)
    .map((value) => value.trim())
    .filter(Boolean)
  try {
    const outcome = await recordReviewDecisions(sheetId, [
      { sample_id: item.sample_id, result: '退回', reason, supplements },
    ])
    feedback.value = { ok: outcome.ok, message: outcome.message }
    await loadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '退回操作失败'
  }
}

async function onAccept(sheetId: number) {
  try {
    const outcome = await acceptReviewSheet(sheetId)
    feedback.value = { ok: outcome.ok, message: outcome.message }
    await loadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '整单受理失败'
  }
}

async function onResubmit(sheetId: number) {
  const ids = resubmitIds[sheetId] ?? []
  if (!ids.length) {
    feedback.value = { ok: false, message: '请先勾选要补交的补测样品' }
    return
  }
  try {
    const outcome = await resubmitToSheet(sheetId, ids)
    feedback.value = { ok: outcome.ok, message: outcome.message }
    rejectedRows.value = outcome.rejected_rows
    resubmitIds[sheetId] = []
    await loadAll()
    expanded.value = sheetId
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补交失败'
  }
}

async function toggleDetail(sheetId: number) {
  if (expanded.value === sheetId) {
    expanded.value = null
    return
  }
  try {
    const fresh = await getReviewSheet(sheetId)
    const index = sheets.value.findIndex((sheet) => sheet.id === sheetId)
    if (index >= 0) sheets.value[index] = fresh
    expanded.value = sheetId
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复核单读取失败'
  }
}

onMounted(loadAll)
</script>

<style scoped>
.feedback { border-radius: 8px; padding: 10px 12px; margin: 8px 0; font-size: 13px; }
.feedback.ok { background: #ecfdf3; border: 1px solid #75e0a7; color: #067647; }
.feedback.warn { background: #fffaeb; border: 1px solid #fedf89; color: #b54708; }
.reject-panel { background: #fef3f2; border: 1px solid #fda29b; border-radius: 8px; padding: 10px 14px; margin: 8px 0; }
.reject-panel h4 { margin: 0 0 6px; color: #b42318; }
.reject-panel ul { margin: 0; padding-left: 18px; font-size: 13px; }
.sheet-card { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; margin: 12px 0; }
.sheet-head { display: flex; justify-content: space-between; align-items: center; }
.sheet-detail { margin-top: 10px; }
.status-tag { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; }
.status-tag.pass { background: #ecfdf3; color: #067647; }
.status-tag.reject { background: #fef3f2; color: #b42318; }
.status-tag.pending { background: #fffaeb; color: #b54708; }
.status-tag.neutral { background: #f2f4f7; color: #475467; }
.link.danger { color: #b42318; }
.muted { color: var(--muted); font-size: 12px; }
.archived { background: #f9fafb; color: var(--muted); }
.archived-flag { font-size: 12px; color: var(--muted); }
.resubmit-box { margin-top: 12px; padding: 10px 12px; background: #f8fafc; border: 1px dashed var(--border); border-radius: 8px; }
.resubmit-item { display: flex; gap: 6px; align-items: center; font-size: 13px; margin: 4px 0; }
</style>
