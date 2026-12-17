import api from './client'
import { deviceId } from '../hooks/useDeviceId'
import { downloadFile } from './download'
import { adminAuth } from './adminAuth'

// ── shapes ───────────────────────────────────────────────────────────────────

export type ClaimLine = {
  code?: string
  poa?: string
  ccmcc?: string
  modifier?: string
  units?: number | string
  pointers?: string[]
}

export type Claim = {
  pdx_code: string
  pdx_poa: string
  sdx: ClaimLine[]
  pcs: ClaimLine[]
  cpt: ClaimLine[]
  facility_level?: string
  profee_level?: string
}

/**
 * What the auditor records. Deliberately the same shape the ground truth takes,
 * so scoring is a comparison rather than a translation.
 */
export type Finding = {
  section: string
  action: 'Add' | 'Revise' | 'Delete'
  field?: string
  line?: number
  claim_value?: string
  correct_value?: string
  poa?: string
  modifier?: string
  units?: string | number
  ccmcc?: string
}

export type SectionSpec = {
  key: string
  actions: string[]
  fields: string[]
}

export type FormSpec = {
  specialty: string
  sections: SectionSpec[]
  supports_query: boolean
}

export type AuditChart = {
  chart_id: number
  chart_number: string
  category: string
  claim: Claim
  draft: {
    section_verdicts: Record<string, string>
    findings: Finding[]
    query_flag: boolean
    query_text: string | null
    auditor_notes: string | null
    flagged?: boolean
  } | null
}

export type AuditSessionData = {
  session_id: number
  auditor_name: string
  emp_id?: string | null
  specialty: string
  status: string
  supports_query: boolean
  show_results: boolean
  submitted_at: string | null
  form?: FormSpec
  charts: AuditChart[]
  results?: AuditResultRow[]
  /** The configured pass line; sent with results. */
  pass_threshold?: number
  summary?: AuditSummary | null
}

/** One line of an auditor's own results: an error they missed, a correction
 *  that was wrong, or a change that needed none — with the right answer. */
export type AuditResultLine = {
  outcome: 'missed' | 'detected_not_corrected' | 'over_call'
  action?: string; section?: string; field?: string | null; line?: number | null
  claim_value?: string | null; correct_value?: string | null; pcs_character?: string | null
  auditor_value?: string | null
}

/**
 * Note what is absent: no chart type, no source, no error count. Charts
 * recycle through cycles, so telling an auditor a chart was clean hands them
 * the answer the next time they meet it.
 */
export type AuditResultRow = {
  chart_id: number
  chart_number: string
  /** The chart's Audit Score (detection and review blended). */
  audit_score?: number | null
  review_score?: number | null
  review_correct?: number | null
  review_total?: number | null
  audit_accuracy: number
  add_accuracy: number | null
  revise_accuracy: number | null
  delete_accuracy: number | null
  missed: Record<string, unknown>[]
  detected_not_corrected: Record<string, unknown>[]
  over_calls: number
  query_correct: boolean | null
  lines?: AuditResultLine[]
  /** The coder-shaped review: every line, classified (services/audit_review.py). */
  review?: { sections: any[]; summary: Record<string, number> }
}

export type AuditSummary = {
  charts: number
  audit_score?: number | null
  review_score?: number | null
  audit_accuracy: number
  audit_accuracy_basis: string
  clean_charts: number
  opportunity_charts: number
  clean_accuracy: number | null
  opportunity_accuracy: number | null
  add_accuracy: number | null
  add_found: number
  add_planted: number
  revise_accuracy: number | null
  revise_found: number
  revise_planted: number
  delete_accuracy: number | null
  delete_found: number
  delete_planted: number
  component_basis: string
  drg_accuracy: number | null
  drg_impacting_found: number
  drg_impacting_introduced: number
  query_accuracy: number | null
  query_charts: number
  query_correct: number
  over_calls: number
  detected_not_corrected: number
  opportunities: number
  pass_fail: string | null
  verdict_withheld_reason: string | null
}

export type ChartWork = {
  chart_id: number
  section_verdicts: Record<string, string>
  findings: Finding[]
  query_flag: boolean
  query_text?: string | null
  auditor_notes?: string | null
  flagged?: boolean
}

// ── auditor-facing ───────────────────────────────────────────────────────────

/** Trainer: let go of the browser holding an auditor's session. Drafts are untouched. */
export async function releaseAuditSession(sessionId: number, releasedBy: string) {
  const { data } = await api.post(`/auditor/sessions/${sessionId}/release`, { released_by: releasedBy })
  return data
}

/** Trainer: add auditors who were missed; with allocate, they join the current cycle with a code. */
export async function addAuditorsToBatch(batchId: number, auditors: { name: string; emp_id: string }[], addedBy: string) {
  const { data } = await api.post(`/auditor/batches/${batchId}/auditors`, { auditors, added_by: addedBy, allocate: true })
  return data as { added: { name: string; emp_id: string | null }[]; skipped_duplicates: string[];
                   access_codes: { auditor_name: string; token: string; charts: number }[]; allocated: boolean }
}

/** Trainer: replace an auditor's access code; the old one stops working, the work stays. */
export async function reissueAuditSession(sessionId: number, reissuedBy: string) {
  const { data } = await api.post(`/auditor/sessions/${sessionId}/reissue`, { reissued_by: reissuedBy })
  return data as { session_id: number; old_token: string; token: string }
}

export async function openAuditSession(token: string): Promise<AuditSessionData> {
  const { data } = await api.get(`/auditor/sessions/by-token/${token}`, { params: { device: deviceId() } })
  return data
}

export async function saveAuditDraft(sessionId: number, charts: ChartWork[]) {
  const { data } = await api.post(`/auditor/sessions/${sessionId}/save-draft`, { charts, device: deviceId() })
  return data
}

export async function submitAuditSession(sessionId: number, charts: ChartWork[]) {
  const { data } = await api.post(`/auditor/sessions/${sessionId}/submit`, { charts, device: deviceId() })
  return data as {
    submitted: boolean
    show_results: boolean
    pass_threshold?: number
    summary: AuditSummary
    results: AuditResultRow[]
  }
}

// ── trainer-facing ───────────────────────────────────────────────────────────


export async function getAuditConfig() {
  const { data } = await api.get('/auditor/config')
  return data
}

export async function updateAuditConfig(payload: Record<string, unknown>) {
  const { data } = await api.put('/auditor/config', payload)
  return data
}

export async function listAuditBatches(
  opts: { status?: string; search?: string; limit?: number; offset?: number } = {},
) {
  const { data } = await api.get('/auditor/batches', { params: opts })
  return data as {
    batches: Record<string, unknown>[]
    total: number; limit: number; offset: number
    counts: { open: number; closed: number; all: number }
  }
}

export async function getAuditBatch(batchId: number) {
  const { data } = await api.get(`/auditor/batches/${batchId}`)
  return data
}

export async function createAuditBatch(payload: Record<string, unknown>) {
  const { data } = await api.post('/auditor/batches', payload)
  return data
}

export async function runAuditAllocation(batchId: number, payload: Record<string, unknown>) {
  const { data } = await api.post(`/auditor/batches/${batchId}/run-allocation`, payload)
  return data
}

export async function getAuditPlantings(
  batchId: number, opts: { auditor?: string; limit?: number; offset?: number } = {},
) {
  const { data } = await api.get(`/auditor/batches/${batchId}/plantings`, { params: opts })
  return data as {
    plantings: Record<string, any>[]; total: number; limit: number; offset: number
  }
}

export async function regenerateAssignment(assignmentId: number, runBy: string) {
  const { data } = await api.post(`/auditor/assignments/${assignmentId}/regenerate`,
    { run_by: runBy })
  return data
}

export async function closeAuditBatch(batchId: number, closedBy: string) {
  const { data } = await api.post(`/auditor/batches/${batchId}/close`, { closed_by: closedBy })
  return data
}

export async function forceCloseAuditBatch(
  batchId: number, closedBy: string, reason: string, passphrase: string,
) {
  const { data } = await api.post(`/auditor/batches/${batchId}/force-close`, {
    closed_by: closedBy, reason, passphrase,
  })
  return data
}

export async function reopenAuditBatch(batchId: number, reopenedBy: string, passphrase: string) {
  const { data } = await api.post(`/auditor/batches/${batchId}/reopen`,
    { reopened_by: reopenedBy, passphrase })
  return data
}

export async function getAuditReview(sessionId: number) {
  const { data } = await api.get(`/auditor/sessions/${sessionId}/review`)
  return data
}

export async function listAuditKeySets(specialty?: string, opts: { search?: string; page?: number; limit?: number } = {}) {
  const { data } = await api.get('/auditor/keys', { params: specialty ? { specialty, ...opts } : opts })
  return data
}

export async function getAuditableCharts(params: {
  specialty: string; q?: string; category?: string; difficulty?: string
}) {
  const { data } = await api.get('/auditor/charts', { params })
  return data as { charts: Record<string, any>[] }
}

export async function getAuditKeyStatus(specialty: string) {
  const { data } = await api.get('/auditor/keys/status', { params: { specialty } })
  return data as {
    specialty: string; total_charts: number; auditable: number
    curated: number; uncurated: number; no_answer_key: number
  }
}

export async function getUncuratedCharts(specialty: string, opts: { search?: string; page?: number; limit?: number } = {}) {
  const { data } = await api.get('/auditor/keys/uncurated', { params: { specialty, ...opts } })
  return data as { total: number; page: number; page_size: number; charts: Record<string, any>[] }
}

export async function getAuditKeysForChart(chartId: number) {
  const { data } = await api.get(`/auditor/keys/chart/${chartId}`)
  return data
}

export async function previewAuditKeySet(chartId: number, mutations: Finding[]) {
  const { data } = await api.post(`/auditor/keys/chart/${chartId}/preview`, { mutations })
  return data
}

export async function createAuditKeySet(chartId: number, payload: Record<string, unknown>) {
  const { data } = await api.post(`/auditor/keys/chart/${chartId}`, payload)
  return data
}

export async function updateAuditKeySet(setId: number, payload: Record<string, unknown>) {
  const { data } = await api.put(`/auditor/keys/${setId}`, payload)
  return data
}

export async function deleteAuditKeySet(setId: number, passphrase: string) {
  const { data } = await api.post(`/auditor/keys/${setId}/delete`, { passphrase })
  return data
}

// ── analytics ────────────────────────────────────────────────────────────────

export async function getAuditOverview(params: Record<string, unknown> = {}) {
  const { data } = await api.get('/auditor/analytics/overview', { params })
  return data
}

export async function getAuditBySpecialty(params: Record<string, unknown> = {}) {
  const { data } = await api.get('/auditor/analytics/by-specialty', { params })
  return data as { specialties: Record<string, any>[]; pass_threshold: number }
}

export async function getAuditByBatch(params: Record<string, unknown> = {}) {
  const { data } = await api.get('/auditor/analytics/by-batch', { params })
  return data as { batches: Record<string, any>[]; matched?: number }
}

export async function getAuditByAuditor(params: Record<string, unknown> = {}) {
  const { data } = await api.get('/auditor/analytics/by-auditor', { params })
  return data as { auditors: Record<string, any>[]; matched?: number; pass_threshold: number }
}

export async function getAuditPattern(params: Record<string, unknown>) {
  const { data } = await api.get('/auditor/analytics/pattern', { params })
  return data
}

export async function getAuditDetection(params: Record<string, unknown> = {}) {
  const { data } = await api.get('/auditor/analytics/detection', { params })
  return data
}

export async function getAuditChartSignals(params: Record<string, unknown> = {}) {
  const { data } = await api.get('/auditor/analytics/chart-signals', { params })
  return data as {
    charts: Record<string, any>[]
    charts_total: number
    charts_with_signals: number
    charts_stable: number
    most_missed?: Record<string, any> | null
    most_over_called?: Record<string, any> | null
    priority_distribution: { label: string; count: number }[]
    returned: number
  }
}

// ── exports ──────────────────────────────────────────────────────────────────
// Opened rather than fetched, so the browser handles the download and the
// Content-Disposition filename survives — same as the coder exports.

export function downloadAuditBatchResults(batchId: number) {
  window.open(`${import.meta.env.VITE_API_URL || '/api'}/auditor/batches/${batchId}/export`, '_blank')
}

export async function downloadAuditBatchReportPdf(batchId: number) {
  const res = await api.get(`/auditor/batches/${batchId}/report.pdf`, { responseType: 'blob' })
  const url = URL.createObjectURL(res.data as Blob)
  window.open(url, '_blank')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

// The query string is appended AFTER the template literal rather than
// interpolated into it, so the path stays a readable literal — the contract
// checker scans these statically and cannot see through an interpolated one.

function qs(params: Record<string, unknown> = {}) {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== '') q.set(k, String(v))
  })
  return q.toString()
}

export function downloadAuditAnalytics(params: Record<string, unknown> = {}) {
  const url = `${import.meta.env.VITE_API_URL || '/api'}/auditor/analytics/export`
  const query = qs(params)
  window.open(query ? `${url}?${query}` : url, '_blank')
}

export async function downloadAuditAuditorReportPdf(auditor: string, params: Record<string, unknown> = {}) {
  const res = await api.get('/auditor/analytics/auditor-report.pdf', {
    params: { ...params, auditor },
    responseType: 'blob',
  })
  const url = URL.createObjectURL(res.data as Blob)
  window.open(url, '_blank')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

// Passphrase-gated: this file IS the answers, so it matches the coder
// answer-key export rather than the ungated batch-results one.
export async function downloadAuditKeys(passphrase: string, specialty?: string) {
  // Fetched rather than opened: window.open would put the master passphrase in
  // browser history as well as the server log, and this file IS the answers.
  await downloadFile(
    '/auditor/keys/export',
    specialty ? `Audit_Keys_${specialty.replace(/\W+/g, '_')}.xlsx` : 'Audit_Keys.xlsx',
    specialty ? { specialty } : undefined,
    adminAuth(passphrase).headers,
  )
}


/**
 * Mark whether a chart sits on the critical care boundary.
 *
 * The 99285/99291 planting is generated only where this says "borderline":
 * an answer key says which code is right, not whether the question is a fair
 * one to ask of this chart. Pass an empty string to take the mark off.
 */
export async function setAuditCcBoundary(chartId: number, value: string,
                                         passphrase: string) {
  const { data } = await api.post(`/auditor/keys/chart/${chartId}/cc-boundary`,
    { cc_boundary: value, passphrase })
  return data as { chart_id: number; cc_boundary: string | null }
}

// ── 2026-12: exports the Auditor module lacked beside PracticeLab ────────────

/** The trainer's line-by-line workbook for one audit session. */
export function downloadAuditSessionReview(sessionId: number, auditorName: string) {
  return downloadFile(`/auditor/sessions/${sessionId}/review/export`,
    `AuditReview_${auditorName.replace(/[^A-Za-z0-9]+/g, '_')}.xlsx`)
}

/** The auditor's own workbook, by access code — refused until results are released. */
export function downloadAuditSessionReviewByToken(token: string, auditorName: string) {
  return downloadFile(`/auditor/sessions/by-token/${token}/review/export`,
    `AuditReview_${auditorName.replace(/[^A-Za-z0-9]+/g, '_')}.xlsx`)
}

/** One audit session as a PDF report. */
export function downloadAuditSessionReportPdf(sessionId: number, auditorName: string) {
  return downloadFile(`/auditor/sessions/${sessionId}/report.pdf`,
    `AuditSession_${auditorName.replace(/[^A-Za-z0-9]+/g, '_')}.pdf`)
}

/** The audit batch list as filtered on screen. */
export function downloadAuditBatchList(filters: { status?: string; search?: string }) {
  return downloadFile('/auditor/batches/export.xlsx', 'Audit_Batches.xlsx',
    { status: filters.status || undefined, search: filters.search || undefined })
}

/** Audit performance by chart topic (PracticeLab's Topic Mastery, for auditors). */
export async function getAuditTopics(params: Record<string, unknown> = {}) {
  const { data } = await api.get('/auditor/analytics/topics', { params })
  return data as { topics: Record<string, any>[]; pass_threshold: number }
}

/** Auditors against specialties or batches (PracticeLab's Coder Matrix). */
export async function getAuditMatrix(params: Record<string, unknown> = {}) {
  const { data } = await api.get('/auditor/analytics/matrix', { params })
  return data as { group_by: string; columns: string[]; rows: Record<string, any>[]; pass_threshold: number }
}

/** Show or hide auditors' Accuracy (DPO) for one batch (PracticeLab's batch switch). */
export async function setAuditBatchDpo(batchId: number, useDpo: boolean) {
  const { data } = await api.patch(`/auditor/batches/${batchId}/dpo`, { use_dpo: useDpo })
  return data as { batch_id: number; use_dpo: boolean }
}

/** Release results to every auditor in the batch, submitted now or later. */
export async function releaseAuditResults(batchId: number, trainerName: string) {
  const { data } = await api.post(`/auditor/batches/${batchId}/release-results`, { trainer_name: trainerName })
  return data
}

/** Hide results again, however they were released. */
export async function withdrawAuditResults(batchId: number, trainerName: string) {
  const { data } = await api.post(`/auditor/batches/${batchId}/withdraw-results`, { trainer_name: trainerName })
  return data
}
