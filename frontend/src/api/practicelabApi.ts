/// <reference types="vite/client" />
import api from './client'
import { detailOf, downloadFile, saveBlob } from './download'
import { adminAuth } from './adminAuth'

export function downloadAnswerKeyTemplate(specialty: string) {
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/answer-key/template?specialty=${specialty}`)
}

export async function uploadAnswerKeys(file: File, specialty: string, enteredBy: string, replace = false, passphrase = '') {
  const form = new FormData()
  form.append('file', file)
  form.append('specialty', specialty)
  form.append('entered_by', enteredBy)
  form.append('replace', String(replace))
  form.append('passphrase', passphrase)
  const { data } = await api.post('/practicelab/answer-key/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data as {
    stored: string[]; replaced: string[]; skipped_duplicates: string[]
    not_found: string[]; wrong_specialty: string[]
    // null means the CMS code sets are not loaded, so nothing was checked —
    // which is a different statement from "checked and all found".
    unknown_codes: { chart: string; code: string; system: string }[] | null
    codes_checked: boolean
    // Same null convention. Only reported in the one unambiguous direction —
    // see ccmcc_mismatches on the backend for why.
    ccmcc_mismatches: { chart: string; code: string; claimed: string; published: string }[] | null
  }
}

/**
 * Fetched, not opened.
 *
 * This used to build the passphrase into a URL and hand it to window.open,
 * which put the master credential in browser history as well as in the server
 * log. A blob download carries it in a header instead, and shows a real error
 * rather than a blank tab full of JSON when the passphrase is wrong.
 */
export async function downloadAnswerKeyExport(passphrase: string, specialty?: string) {
  await downloadFile(
    '/practicelab/answer-key/export',
    specialty ? `Answer_Keys_${specialty.replace(/\W+/g, '_')}.xlsx` : 'Answer_Keys.xlsx',
    specialty ? { specialty } : undefined,
    adminAuth(passphrase).headers,
  )
}

export async function deleteAnswerKey(chartId: number, passphrase: string) {
  const { data } = await api.delete(`/practicelab/answer-key/${chartId}`, adminAuth(passphrase))
  return data
}

export async function getAnswerKeyStatus(specialty?: string) {
  const { data } = await api.get('/practicelab/answer-key/status', { params: { specialty } })
  return data as { total_charts: number; with_answer_key: number; without_answer_key: number }
}

type AnswerKeyListRow = { chart_id: number; chart_number: string; specialty: string; category: string; entered_by: string; created_at: string | null }
type Paged<T> = { total: number; page: number; page_size: number; results: T[] }

export async function getAnswerKeyList(specialty?: string): Promise<AnswerKeyListRow[]>
export async function getAnswerKeyList(specialty: string | undefined, opts: { search?: string; page: number; page_size?: number }): Promise<Paged<AnswerKeyListRow>>
export async function getAnswerKeyList(specialty?: string, opts: { search?: string; page?: number; page_size?: number } = {}) {
  const { data } = await api.get('/practicelab/answer-key/list', { params: { specialty, ...opts } })
  return data
}

type MissingKeyChartRow = { chart_id: number; chart_number: string; specialty: string; category: string; can_purge: boolean }

export async function getChartsMissingKeys(specialty?: string): Promise<MissingKeyChartRow[]>
export async function getChartsMissingKeys(specialty: string | undefined, opts: { search?: string; page: number; page_size?: number }): Promise<Paged<MissingKeyChartRow>>
export async function getChartsMissingKeys(specialty?: string, opts: { search?: string; page?: number; page_size?: number } = {}) {
  const { data } = await api.get('/practicelab/answer-key/missing', { params: { specialty, ...opts } })
  return data
}

export async function getPoolPreview(specialty: string, categories?: string, difficulties?: string) {
  const { data } = await api.get('/practicelab/batches/pool-preview', {
    params: { specialty, categories, difficulties },
  })
  return data as { total_matching: number; with_answer_key: number }
}

export function downloadCoderListTemplate() {
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/coders/template`)
}

export async function parseCoderList(file: File): Promise<{ name: string; emp_id: string }[]> {
  const form = new FormData()
  form.append('file', file)
  const { data } = await api.post('/practicelab/coders/parse', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

export async function getScoringConfigs() {
  const { data } = await api.get('/practicelab/config/scoring')
  return data
}

export async function rescoreInpatientResults(payload: {
  include_closed: boolean; apply: boolean; passphrase?: string; updated_by?: string;
}) {
  const { data } = await api.post('/practicelab/config/scoring/rescore-ip', payload)
  return data
}

export async function rescoreEmResults(payload: {
  include_closed: boolean; apply: boolean; passphrase?: string; updated_by?: string;
}) {
  const { data } = await api.post('/practicelab/config/scoring/rescore-em', payload)
  return data
}

export async function rescoreOpResults(payload: {
  include_closed: boolean; apply: boolean; passphrase?: string; updated_by?: string;
}) {
  const { data } = await api.post('/practicelab/config/scoring/rescore-op', payload)
  return data
}

export async function updateScoringConfig(payload: {
  specialty_type: string; pdx_weight: number; sdx_weight: number;
  pcs_weight?: number; drg_weight?: number; cpt_weight?: number;
  facility_level_weight?: number; profee_level_weight?: number;
  pass_threshold: number; drg_triggers: string[];
  overcoding_penalty: boolean;
  extra_code_points?: number; extra_code_cap?: number;
  weighted_enabled: boolean; dpo_enabled: boolean; dpo_pass_threshold: number;
  passphrase: string; updated_by: string;
}) {
  const { data } = await api.put('/practicelab/config/scoring', payload)
  return data
}

export async function searchChartsForBatch(specialty: string, q?: string, category?: string, difficulty?: string) {
  const { data } = await api.get('/practicelab/batches/chart-search', { params: { specialty, q, category, difficulty } })
  return data as { id: number; chart_number: string; specialty: string; category: string; difficulty: string }[]
}

export async function createBatch(payload: {
  name: string; specialty: string; categories: string[]; difficulties: string[];
  charts_per_coder: number; coders: { name: string; emp_id: string }[]; created_by: string;
  use_weighted?: boolean; use_dpo?: boolean; dpo_reports?: boolean; is_direct_assignment?: boolean;
}) {
  const { data } = await api.post('/practicelab/batches', payload)
  return data as { batch_id: number; name: string; warning?: string; skipped_duplicates?: string[] }
}

export async function runAllocation(batchId: number, payload: {
  charts_per_coder?: number; manual_chart_ids?: number[]; run_by: string; notes?: string; exclude_coders?: string[];
}) {
  const { data } = await api.post(`/practicelab/batches/${batchId}/run-allocation`, payload)
  return data as { cycle_id: number; cycle_number: number; assigned: Record<string, number>; warnings: string[] }
}

export async function closeBatch(batchId: number, closedBy: string) {
  const { data } = await api.post(`/practicelab/batches/${batchId}/close`, { closed_by: closedBy })
  return data
}


export async function addBatchNote(batchId: number, text: string, author: string) {
  const { data } = await api.post(`/practicelab/batches/${batchId}/notes`, { text, author })
  return data
}

export async function addCodersToBatch(batchId: number, coders: { name: string; emp_id: string }[]) {
  const { data } = await api.post(`/practicelab/batches/${batchId}/coders`, {
    coders, added_by: localStorage.getItem("trainer_name")?.trim() || "",
  })
  return data as { added: string[]; skipped_duplicates: string[] }
}


export async function listBatchesPage(opts: {
  directOnly?: boolean; search?: string; limit?: number; offset?: number; status?: string
} = {}) {
  const res = await api.get('/practicelab/batches', {
    params: {
      direct_only: opts.directOnly, search: opts.search || undefined,
      limit: opts.limit, offset: opts.offset, status: opts.status,
    },
  })
  const total = Number(res.headers['x-total-count'] ?? (res.data as any[]).length)
  return { items: res.data as any[], total }
}


export async function getBatch(batchId: number) {
  const { data } = await api.get(`/practicelab/batches/${batchId}`)
  return data
}

export async function getDRGReview(batchId: number) {
  const { data } = await api.get(`/practicelab/batches/${batchId}/drg-review`)
  return data
}

export async function submitDRGDecision(resultId: number, drgError: boolean, reviewer: string) {
  const { data } = await api.post(`/practicelab/results/${resultId}/drg-decision`, {
    drg_error: drgError, reviewer,
  })
  return data
}

/**
 * Turn the scoring methods on or off for an existing batch.
 *
 * DPO is computed for every chart whose specialty supports it whatever the
 * batch says — the flag only decides whether the figures are shown. A trainer
 * who meant to enable it and did not has the numbers already; this reveals
 * them without re-grading anything.
 */
export async function setBatchScoring(batchId: number, useWeighted: boolean, useDpo: boolean,
                                      dpoReports?: boolean) {
  const { data } = await api.patch(`/practicelab/batches/${batchId}/scoring`, {
    use_weighted: useWeighted, use_dpo: useDpo,
    ...(dpoReports === undefined ? {} : { dpo_reports: dpoReports }),
  })
  return data as { batch_id: number; use_weighted: boolean; use_dpo: boolean; dpo_reports: boolean;
                   dpo_supported: boolean }
}

export async function getBatchResults(batchId: number) {
  const { data } = await api.get(`/practicelab/batches/${batchId}/results`)
  return data
}

export async function getBatchInsights(batchId: number) {
  const { data } = await api.get(`/practicelab/batches/${batchId}/insights`)
  return data
}

export function downloadBatchResultsExcel(batchId: number) {
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/batches/${batchId}/results/export`, '_blank')
}

export interface EDRubricPayload {
  coder_name: string
  chart_id: number
  review_pass: boolean
  research_coding_pass: boolean
  research_payer_pass: boolean
  research_nuances_pass: boolean
  resolution_pass: boolean
  rationale_tier: 'acceptable' | 'needs_improvement' | 'not_acceptable'
  trainer_note?: string
  graded_by: string
  regrade?: boolean
}

export async function gradeEDChart(batchId: number, payload: EDRubricPayload) {
  const { data } = await api.post(`/practicelab/batches/${batchId}/grade-ed`, payload)
  return data
}

export async function getEDGrades(batchId: number) {
  const { data } = await api.get(`/practicelab/batches/${batchId}/ed-grades`)
  return data as Array<{
    result_id: number
    coder_name: string
    chart_id: number
    total_score: number
    pass_fail: string | null
    graded_at: string | null
    rubric: {
      review_pass: boolean
      research_coding_pass: boolean
      research_payer_pass: boolean
      research_nuances_pass: boolean
      resolution_pass: boolean
      rationale_tier: string
      trainer_note: string | null
      graded_by: string
    } | null
  }>
}

export interface PLFilters {
  from_date?: string
  to_date?: string
  specialty?: string
}

function fp(f: PLFilters) {
  const p: Record<string, string> = {}
  if (f.from_date) p.from_date = f.from_date
  if (f.to_date) p.to_date = f.to_date
  if (f.specialty) p.specialty = f.specialty
  return p
}

export async function getPLAnalyticsOverview(f: PLFilters = {}, scope: 'formal' | 'direct' | 'all' = 'formal') {
  const { data } = await api.get('/practicelab/analytics/overview', { params: { ...fp(f), scope } })
  return data
}

export async function getPLAnalyticsBySpecialty(f: PLFilters = {}, scope: 'formal' | 'direct' | 'all' = 'formal') {
  const { data } = await api.get('/practicelab/analytics/by-specialty', { params: { ...fp(f), scope } })
  return data
}

export async function getPLSpecialtyProfile(specialty: string, f: PLFilters = {}, scope: 'formal' | 'direct' | 'all' = 'formal') {
  const { data } = await api.get('/practicelab/analytics/specialty-profile', { params: { ...fp(f), specialty, scope } })
  return data
}

export async function getPLAnalyticsByChart(f: PLFilters = {}, scope: 'formal' | 'direct' | 'all' = 'formal') {
  const { data } = await api.get('/practicelab/analytics/by-chart', { params: { ...fp(f), scope } })
  return data
}

export async function getPLAnalyticsByBatch(f: PLFilters = {}, scope: 'formal' | 'direct' | 'all' = 'formal') {
  const { data } = await api.get('/practicelab/analytics/by-batch', { params: { ...fp(f), scope } })
  return data
}

export async function getCoderTrend(coderName: string, f: PLFilters = {}, empId?: string | null) {
  const { data } = await api.get('/practicelab/analytics/coder-trend', { params: { coder_name: coderName, emp_id: empId || undefined, ...fp(f) } })
  return data
}

export async function getCoderSummary(coderName: string, f: PLFilters = {}, empId?: string | null) {
  const { data } = await api.get('/practicelab/analytics/coder-summary', { params: { coder_name: coderName, emp_id: empId || undefined, ...fp(f) } })
  return data
}

/**
 * Fetches the report as a blob rather than window.open()-ing the URL.
 *
 * window.open sends the browser to the endpoint directly, so a 404 (no results
 * in the selected range) rendered the raw JSON error in a blank tab. Fetching
 * lets the caller surface a normal message instead.
 *
 * Throws with the server's detail message when there is nothing to report.
 */
export async function downloadCoderReportPdf(coderName: string, f: PLFilters = {}, empId?: string | null) {
  const { data } = await api.get('/practicelab/analytics/coder-report.pdf', {
    params: { coder_name: coderName, emp_id: empId || undefined, ...fp(f) },
    responseType: 'blob',
  })
  const url = URL.createObjectURL(data as Blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${coderName.replace(/\s+/g, '_')}_Performance_Report.pdf`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export function downloadSessionCoderReportPdf(sessionId: number) {
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/practice-sessions/${sessionId}/coder-report.pdf`, '_blank')
}

/**
 * Fetches before opening, so a failure surfaces as a message rather than a new
 * tab containing an error page. window.open() cannot tell success from a 500 —
 * it hands the response to the browser either way.
 */
export async function downloadBatchReportPdf(batchId: number) {
  const res = await api.get(`/practicelab/batches/${batchId}/insights/report.pdf`,
                            { responseType: 'blob' })
  const url = URL.createObjectURL(res.data as Blob)
  window.open(url, '_blank')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

/**
 * The post-submit review as a formatted workbook. Literal paths on purpose:
 * check_api_contracts.py reads api.get('...') calls statically, and a path
 * held in a variable is invisible to it.
 */
export async function downloadPracticeReview(sessionId: number, filename: string) {
  try {
    const res = await api.get(`/practicelab/practice-sessions/${sessionId}/review/export`,
                              { responseType: 'blob' })
    saveBlob(res.data as Blob, filename)
  } catch (e) {
    throw new Error(await detailOf(e))
  }
}

/** The coder's own copy, by access code. Refused until results are released. */
export async function downloadPracticeReviewByToken(token: string, filename: string) {
  try {
    const res = await api.get(`/practicelab/practice-sessions/by-token/${token}/review/export`,
                              { responseType: 'blob' })
    saveBlob(res.data as Blob, filename)
  } catch (e) {
    throw new Error(await detailOf(e))
  }
}

export async function getPLAnalyticsByCategory(f: PLFilters = {}, scope: 'formal' | 'direct' | 'all' = 'formal') {
  const { data } = await api.get('/practicelab/analytics/by-category', { params: { ...fp(f), scope } })
  return data as { team: any[]; coder_category: any[] }
}

export async function getPLChartTeachingValue(f: PLFilters = {}, scope: 'formal' | 'direct' | 'all' = 'formal') {
  const { data } = await api.get('/practicelab/analytics/chart-teaching-value', { params: { ...fp(f), scope } })
  return data as any[]
}

export async function getPLCoderMatrix(f: PLFilters = {}, scope: 'formal' | 'direct' | 'all' = 'formal',
                                      groupBy: 'batch' | 'specialty' = 'specialty',
                                      opts: { limit?: number; search?: string; belowOnly?: boolean; sort?: string } = {}) {
  const { data } = await api.get('/practicelab/analytics/coder-matrix', {
    params: {
      ...fp(f), scope, group_by: groupBy,
      limit: opts.limit ?? 25,
      search: opts.search?.trim() || undefined,
      below_target_only: opts.belowOnly || undefined,
      sort: opts.sort,
    },
  })
  return data as { batches: any[]; coders: string[]; coder_emp_ids?: Record<string, string>; cells: any[] }
}

export async function getPLChartDetail(chartNumber: string) {
  const { data } = await api.get(`/practicelab/analytics/chart-detail/${encodeURIComponent(chartNumber)}`)
  return data as { chart_number: string; coders: { coder_name: string; batch_name: string; total_score: number; pass_fail: string; missed_codes: string[] }[] }
}

// ── E/M MDM API ──────────────────────────────────────────────────────────────


export async function listEMAnswerKeys(): Promise<any[]>
export async function listEMAnswerKeys(opts: { search?: string; page: number; page_size?: number }): Promise<Paged<any>>
export async function listEMAnswerKeys(opts: { search?: string; page?: number; page_size?: number } = {}) {
  const { data } = await api.get('/practicelab/em/answer-key/list', { params: opts })
  return data
}

export async function upsertEMAnswerKey(payload: Record<string, any>) {
  const { data } = await api.post('/practicelab/em/answer-key', payload)
  return data as {
    status: string; copa_level: string; dr_level: string; risk_level: string
    created: boolean; regraded: number; skipped_closed: number; sessions: number
  }
}

/** One E/M key in full, including the element ticks the list omits. */
export async function getEMAnswerKey(chartId: number) {
  const { data } = await api.get(`/practicelab/em/answer-key/${chartId}`)
  return data as Record<string, any>
}

export async function deleteEMAnswerKey(chartId: number, passphrase: string) {
  const { data } = await api.delete(`/practicelab/em/answer-key/${chartId}`, adminAuth(passphrase))
  return data
}

export async function getEMScoringConfig() {
  const { data } = await api.get('/practicelab/em/scoring-config')
  return data
}

export async function updateEMScoringConfig(payload: Record<string, any>) {
  const { data } = await api.put('/practicelab/em/scoring-config', payload)
  return data
}

export function downloadEMAnswerKeyTemplate() {
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/em/answer-key/template`)
}

export async function uploadEMAnswerKeys(
  file: File,
  enteredBy: string,
  replace: boolean,
  passphrase: string,
) {
  const form = new FormData()
  form.append('file', file)
  form.append('entered_by', enteredBy)
  form.append('replace', String(replace))
  form.append('passphrase', passphrase)
  const { data } = await api.post('/practicelab/em/answer-key/upload', form)
  return data as {
    stored: string[]
    replaced: string[]
    skipped_duplicates: string[]
    not_found: string[]
  }
}

/** E/M MDM across every batch, honouring the page filters. */
export async function getEMMdmCumulative(f: PLFilters = {}) {
  const { data } = await api.get('/practicelab/analytics/em-mdm', { params: fp(f) })
  return data as any
}

export async function getBatchEMBreakdown(batchId: number) {
  const { data } = await api.get(`/practicelab/practice-sessions/batch/${batchId}/em-breakdown`)
  return data as {
    has_data: boolean
    team: {
      chart_count: number; avg_total: number
      avg_coding_accuracy: number; avg_reasoning_accuracy: number
      copa_pct: number; dr_pct: number; risk_pct: number; em_level_pct: number
      right_code_wrong_reasoning_count: number; pass_count: number
    }
    coders: Array<{
      coder_name: string; chart_count: number; avg_total: number
      avg_coding_accuracy: number; avg_reasoning_accuracy: number
      copa_pct: number; dr_pct: number; risk_pct: number; em_level_pct: number
      right_code_wrong_reasoning_count: number; pass_count: number
    }>
  }
}

// ── In-interface answer key editing ─────────────────────────────────────────

export interface AnswerKeyDetail {
  chart_id: number; chart_number: string; specialty: string; category: string
  exists: boolean; is_ip: boolean; uses_pointers: boolean; uses_units: boolean; single_path: boolean
  pdx_code: string; pdx_poa: string
  sdx: Array<{ code: string; poa?: string; ccmcc?: string }>
  pcs: Array<{ code: string }>
  cpt: Array<{ code: string; modifier?: string; pointers?: string[]; units?: number | string }>
  facility_level: string | null; profee_level: string | null
  entered_by: string | null
}

export interface AnswerKeyImpact {
  total_results: number; coders_affected: number
  batches: Array<{ batch_id: number; name: string; status: string; results: number }>
  closed_batches: number; drg_decisions_preserved: number
  released_to_coders: number; blocked: boolean
}

export async function getAnswerKeyDetail(chartId: number) {
  const { data } = await api.get(`/practicelab/answer-key/${chartId}/detail`)
  return data as AnswerKeyDetail
}

export async function getAnswerKeyImpact(chartId: number) {
  const { data } = await api.get(`/practicelab/answer-key/${chartId}/impact`)
  return data as AnswerKeyImpact
}

/**
 * Reopen a closed batch.
 *
 * The endpoint has existed since force-close was added — a batch closed with
 * work outstanding would otherwise strand that work permanently — but nothing
 * in the UI called it, which made closing a one-way door. Passphrase-gated,
 * because reopening makes graded results editable again.
 */
export async function reopenBatch(batchId: number, reopenedBy: string,
                                  passphrase: string, reason = '') {
  const { data } = await api.post(`/practicelab/batches/${batchId}/reopen`,
    { reopened_by: reopenedBy, passphrase, reason })
  return data
}

export async function saveAnswerKeyInline(chartId: number, payload: {
  pdx_code: string; pdx_poa?: string
  sdx: Array<{ code: string; poa?: string; ccmcc?: string }>
  pcs: Array<{ code: string }>
  cpt: Array<{ code: string; modifier?: string; pointers?: string[]; units?: number | string }>
  facility_level?: string | null; profee_level?: string | null
  entered_by: string; passphrase?: string; regrade_closed?: boolean
}) {
  const { data } = await api.put(`/practicelab/answer-key/${chartId}`, payload)
  return data as { saved: boolean; created: boolean; regraded: number; skipped_closed: number; sessions: number }
}

// ── Coder directory ─────────────────────────────────────────────────────────

export interface CoderDirectoryEntry {
  coder_name: string
  emp_id: string | null
  result_count: number
  last_activity: string | null
  /** Populated only when one emp_id has been spelled more than one way. */
  name_variants: string[]
}

export async function searchCoders(q?: string, limit = 50) {
  const { data } = await api.get('/practicelab/coders', { params: { q, limit } })
  return data as { coders: CoderDirectoryEntry[]; total: number }
}

/**
 * Coder performance: one row per graded chart, three sheets.
 * Blob-fetched rather than window.open()'d so an error is a message, not a
 * blank tab rendering JSON.
 */
export async function downloadCoderPerformanceXlsx(f: PLFilters = {}, coderName?: string, empId?: string | null) {
  const { data } = await api.get('/practicelab/analytics/coder-performance.xlsx', {
    params: { ...fp(f), coder_name: coderName || undefined, emp_id: empId || undefined },
    responseType: 'blob',
  })
  const url = URL.createObjectURL(data as Blob)
  const a = document.createElement('a')
  a.href = url
  a.download = coderName
    ? `CoderPerformance_${coderName.replace(/\s+/g, '_')}.xlsx`
    : 'CoderPerformance.xlsx'
  document.body.appendChild(a); a.click(); a.remove()
  URL.revokeObjectURL(url)
}

/**
 * The batch list panel as Excel — the rows on screen, one per batch.
 * Honours the panel's filters and deliberately ignores its paging.
 */
export function downloadBatchListXlsx(opts: { status?: string; search?: string; specialty?: string } = {}) {
  const p = new URLSearchParams()
  if (opts.status) p.set('status', opts.status)
  if (opts.search?.trim()) p.set('search', opts.search.trim())
  if (opts.specialty) p.set('specialty', opts.specialty)
  // Query built outside the template literal — a nested one here reads as a
  // different path to anything scanning these calls, including our own
  // UI -> API contract check.
  const qs = p.toString() ? `?${p.toString()}` : ''
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/batches/export.xlsx` + qs, '_blank')
}

/** The Analytics -> By Batch table as Excel: same rows, filters and scope. */
export function downloadBatchAnalyticsXlsx(f: PLFilters = {}, scope: 'formal' | 'direct' | 'all' = 'formal') {
  const p = new URLSearchParams({ ...fp(f), scope })
  const qs = p.toString() ? `?${p.toString()}` : ''
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/analytics/by-batch.xlsx` + qs, '_blank')
}

/**
 * Grid exports: the WHOLE grid, not the page on screen.
 *
 * The screen caps columns and pages rows because that is what stays readable.
 * These answer the other question — everything at once — so they take the same
 * filters and deliberately ignore the paging.
 */
export function downloadCoderMatrixXlsx(f: PLFilters = {}, scope = 'formal',
                                        groupBy: 'batch' | 'specialty' = 'specialty',
                                        opts: { search?: string; belowOnly?: boolean } = {}) {
  const p = new URLSearchParams({ ...fp(f), scope, group_by: groupBy })
  if (opts.search?.trim()) p.set('search', opts.search.trim())
  if (opts.belowOnly) p.set('below_target_only', 'true')
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/analytics/coder-matrix.xlsx?` + p.toString(), '_blank')
}

export function downloadTopicHeatmapXlsx(f: PLFilters = {}, scope = 'formal') {
  const p = new URLSearchParams({ ...fp(f), scope })
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/analytics/topic-heatmap.xlsx?` + p.toString(), '_blank')
}

export function downloadChartSignalsXlsx(f: PLFilters = {}, scope = 'formal') {
  const p = new URLSearchParams({ ...fp(f), scope })
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/analytics/chart-signals.xlsx?` + p.toString(), '_blank')
}

/** Errors as the unit — which mistakes, by whom, on what, and trending how. */
export async function getPLErrorAnalysis(f: PLFilters = {}, scope = 'formal',
                                         opts: { section?: string; issueType?: string;
                                                 codeSearch?: string; pattern?: string;
                                                 includeScattered?: boolean;
                                                 limit?: number } = {}) {
  const { data } = await api.get('/practicelab/analytics/error-analysis', {
    params: {
      ...fp(f), scope,
      section: opts.section || undefined,
      issue_type: opts.issueType || undefined,
      code_search: opts.codeSearch?.trim() || undefined,
      pattern: opts.pattern || undefined,
      include_scattered: opts.includeScattered || undefined,
      limit: opts.limit ?? 25,
    },
  })
  return data as any
}

export async function getPLErrorDetail(code: string, f: PLFilters = {}, scope = 'formal') {
  const { data } = await api.get('/practicelab/analytics/error-detail', {
    params: { ...fp(f), scope, code },
  })
  return data as any
}

/** Error analysis as Excel — same filters as the screen, without its paging. */
export function downloadErrorAnalysisXlsx(f: PLFilters = {}, scope = 'formal',
                                          opts: { section?: string; issueType?: string;
                                                  codeSearch?: string; pattern?: string;
                                                  includeScattered?: boolean } = {}) {
  const p = new URLSearchParams({ ...fp(f), scope })
  if (opts.section) p.set('section', opts.section)
  if (opts.issueType) p.set('issue_type', opts.issueType)
  if (opts.codeSearch?.trim()) p.set('code_search', opts.codeSearch.trim())
  if (opts.pattern) p.set('pattern', opts.pattern)
  if (opts.includeScattered) p.set('include_scattered', 'true')
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/practicelab/analytics/error-analysis.xlsx?` + p.toString(), '_blank')
}

/** Coders ranked by error density, with per-coder trend and coaching advice. */
export async function getPLErrorCoders(f: PLFilters = {}, scope = 'formal', topN = 5) {
  const { data } = await api.get('/practicelab/analytics/error-coders', {
    params: { ...fp(f), scope, top_n: topN },
  })
  return data as any
}


/**
 * Check the answer keys already stored, rather than only those being uploaded.
 *
 * `unknown_codes` and `ccmcc_mismatches` are null when no CMS code set is
 * loaded — "not checked", which must never render as "nothing wrong".
 */
export async function checkAnswerKeyCodes(specialty?: string) {
  const { data } = await api.get('/practicelab/answer-key/check', {
    params: { specialty: specialty && specialty !== 'All' ? specialty : undefined },
  })
  return data as {
    keys_checked: number; keys_total: number; truncated: boolean
    codes_checked: boolean
    unknown_codes: { chart: string; code: string; system: string }[] | null
    ccmcc_mismatches: { chart: string; code: string; claimed: string; published: string }[] | null
  }
}


/**
 * Unspecified-code usage and specificity drops.
 *
 * The one figure in this module computed over everything a coder SUBMITTED
 * rather than over their errors, so it is a rate rather than a share. Returns
 * available:false with a reason when it cannot be computed — no code sets, or
 * work from the removed Excel workflow which never recorded submitted codes.
 */
export async function getPLSpecificity(f: PLFilters = {}, scope = 'formal') {
  const { data } = await api.get('/practicelab/analytics/specificity',
    { params: { ...f, scope } })
  return data as {
    available: boolean; reason?: string
    team: { submitted: number; resolved: number; unspecified: number
            rate: number | null; codes: { code: string; count: number }[] } | null
    by_coder: any[]; drops: any[]
    charts_in_scope?: number; charts_with_submissions?: number
  }
}


/**
 * Which way E/M level errors went.
 *
 * Reads both places a level is coded — the E/M specialties and ED Facility,
 * where the level is an ordinary CPT line. Empty is a real answer; the payload
 * says how many code pairs it examined so an empty tab is not mistaken for
 * nothing having been looked at.
 */
export async function getPLEmLevels(f: PLFilters = {}, scope = 'formal') {
  const { data } = await api.get('/practicelab/analytics/em-levels',
    { params: { ...f, scope } })
  return data as {
    team: Record<string, any>
    by_coder: any[]; trend: any[]
    labels: Record<string, string>
    graded_charts: number; code_pairs_examined: number
  }
}

/**
 * Every analytics tab in one workbook, a sheet per tab, current filters and
 * scope applied — the same pattern as the Auditor module's export (2026-12).
 */
export async function downloadPLAnalyticsWorkbook(f: PLFilters = {}, scope = 'formal') {
  const { data } = await api.get('/practicelab/analytics/workbook.xlsx', {
    params: { ...fp(f), scope }, responseType: 'blob',
  })
  const url = URL.createObjectURL(data as Blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'PracticeLab_Analytics.xlsx'
  document.body.appendChild(a); a.click(); a.remove()
  URL.revokeObjectURL(url)
}
