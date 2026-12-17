import { useEffect, useState } from 'react'
import { Trash2, RefreshCw, Copy, Clock, AlertCircle, Download, Eye, X, CheckCircle, XCircle, Unlock } from 'lucide-react'
import toast from 'react-hot-toast'
import {
  listAssessmentHistory,
  listAssessmentSessions, deleteAssessmentSessions,
  overrideAssessmentAnswer, releaseAssessmentSession, reissueAssessmentSession, reactivateAssessmentSession, addLateCandidates,
  downloadAssessmentResponsesXlsx,
  exportAssessmentPDF, exportAnswerKey,
  releaseAssessmentResults, withdrawAssessmentResults,
  SessionRow, ResultsRelease,
} from '../../api'
import api from '../../api/client'
import { errorMessage } from '../../api/errors'
import { getPassphrase, rememberPassphrase } from '../../api/assessmentAuth'

/** Whoever is signed in on this browser, for the audit trail. */
const trainerName = () => localStorage.getItem('trainer_name')?.trim() || 'Trainer'
import { AddLatePerson } from '../../components/AddLatePerson'
import { ReleaseResults } from '../../components/ReleaseResults'
import { SessionActivity } from '../../components/SessionActivity'
import { JoinPanel } from '../../components/JoinPanel'
import RandomisationStatsCard, { RandomisationStats } from '../../components/RandomisationStatsCard'

const STATUS_STYLE: Record<string, { bg: string; text: string; label: string }> = {
  pending:      { bg: '#fef9c3', text: '#854d0e', label: 'Pending' },
  in_progress:  { bg: '#dbeafe', text: '#1d4ed8', label: 'In Progress' },
  submitted:    { bg: '#dcfce7', text: '#15803d', label: 'Submitted' },
  expired:      { bg: '#f3f4f6', text: '#6b7280', label: 'Expired' },
  auto_submitted: { bg: '#ede9fe', text: '#6d28d9', label: 'Auto-submitted' },
}

interface Assessment { id: number; assessment_name: string; config_name?: string | null; student_count?: number; generated_by?: string; generated_at?: string | null; questions_per_student?: number; randomisation_stats?: RandomisationStats | null }
const SESSION_PAGE_SIZE = 50
const EMPTY_COUNTS = { pending: 0, in_progress: 0, submitted: 0, expired: 0, auto_submitted: 0 }

interface ReviewQuestion {
  index: number
  question_text: string
  difficulty: string
  topic: string
  options: { letter: string; text: string; selected: boolean; is_correct: boolean }[]
  selected_answer: string | null
  correct_answer: string
  is_correct: boolean
  /** What the auto-grader decided, kept so a correction reads as a correction. */
  auto_is_correct: boolean
  overridden: boolean
  override_reason: string | null
  override_by: string | null
  override_at: string | null
  answered: boolean
  /** Voided for the whole assessment after the sitting: shown, never counted. */
  voided?: boolean
  key_corrected?: boolean
}
interface ReviewData {
  coder_name: string
  score_pct: number | null
  correct_count: number | null
  total_questions: number
  submitted_at: string | null
  corrections: number
  questions: ReviewQuestion[]
}

export function SessionsView() {
  const [assessments, setAssessments] = useState<Assessment[]>([])
  const [selectedId, setSelectedId] = useState<number | ''>('')
  const [sessions, setSessions] = useState<SessionRow[]>([])
  const [loadingAssessments, setLoadingAssessments] = useState(false)
  const [loadingSessions, setLoadingSessions] = useState(false)
  const [reviewData, setReviewData] = useState<ReviewData | null>(null)
  const [reviewLoading, setReviewLoading] = useState(false)
  // The bar this paper was judged against, not a hardcoded 80/90 that may
  // belong to a different assessment entirely.
  const [passThreshold, setPassThreshold] = useState(90)
  const [lastRefreshed, setLastRefreshed] = useState<Date | null>(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [sessionPage, setSessionPage] = useState(1)
  const [sessionTotal, setSessionTotal] = useState(0)
  const [sessionCounts, setSessionCounts] = useState(EMPTY_COUNTS)
  const [release, setRelease] = useState<ResultsRelease | null>(null)

  /** Colour a SCORE against this paper's own mark. */
  function scoreColour(pct: number | null): string {
    if (pct == null) return '#9ca3af'
    if (pct >= passThreshold) return '#15803d'
    if (pct >= passThreshold - 10) return '#d97706'
    return '#dc2626'
  }
  const [reviewSessionId, setReviewSessionId] = useState<number | null>(null)
  // Which question is being corrected, and the justification for it. The note
  // is required: a correction without a reason cannot be told apart from a
  // mistake later.
  const [correcting, setCorrecting] = useState<number | null>(null)
  const [reason, setReason] = useState('')
  const [correctionPassphrase, setCorrectionPassphrase] = useState('')
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deletePassphrase, setDeletePassphrase] = useState('')
  const [deleting, setDeleting] = useState(false)
  const [saving, setSaving] = useState(false)

  async function loadAssessments() {
    setLoadingAssessments(true)
    try {
      const data = await listAssessmentHistory()
      setAssessments(data)
    } catch { toast.error('Failed to load assessments') }
    finally { setLoadingAssessments(false) }
  }

  useEffect(() => { loadAssessments() }, [])

  async function loadSessions(id: number, targetPage = sessionPage) {
    setLoadingSessions(true)
    try {
      const data = await listAssessmentSessions(id, {
        search: search.trim() || undefined,
        status: statusFilter || undefined,
        page: targetPage,
        page_size: SESSION_PAGE_SIZE,
      })
      setSessions(data.sessions)
      setPassThreshold(data.pass_threshold ?? 90)
      setSessionTotal(data.total ?? data.sessions.length)
      setSessionPage(data.page ?? targetPage)
      setSessionCounts({ ...EMPTY_COUNTS, ...(data.status_counts || {}) })
      setRelease(data.results ?? null)
      setLastRefreshed(new Date())
    } catch (e) { toast.error(errorMessage(e, 'Failed to load sessions')) }
    finally { setLoadingSessions(false) }
  }

  useEffect(() => {
    if (!selectedId) return
    loadSessions(Number(selectedId), sessionPage)
  }, [selectedId, sessionPage, search, statusFilter])

  /**
   * The ids still worth sending. Copying ALL of them re-sends codes to coders
   * who have already sat the paper, which is noise at best and an invitation to
   * a second attempt at worst.
   */
  async function copyPendingTokens() {
    if (!selectedId) return
    try {
      const pending: SessionRow[] = []
      let page = 1
      let total = 0
      do {
        const data = await listAssessmentSessions(Number(selectedId), {
          status: 'pending',
          page,
          page_size: 200,
        })
        pending.push(...data.sessions.filter(r => r.status === 'pending'))
        total = data.total
        page += 1
      } while (pending.length < total)
      if (!pending.length) { toast.error('No pending Assessment IDs to copy.'); return }
      navigator.clipboard.writeText(
        pending.map(r => `${r.coder_name}\t${r.employee_id || ''}\t${r.session_token}`).join('\n'))
      toast.success(`${pending.length} pending Assessment ID${pending.length > 1 ? 's' : ''} copied`)
    } catch (e) {
      toast.error(errorMessage(e, 'Could not copy pending Assessment IDs'))
    }
  }

  function handleSelectAssessment(id: number | '') {
    setSelectedId(id)
    setSessions([])
    setSessionTotal(0)
    setSessionCounts(EMPTY_COUNTS)
    setSessionPage(1)
  }

  async function handleDelete() {
    if (!selectedId) return
    const passphrase = getPassphrase() || deletePassphrase.trim()
    if (!passphrase) { toast.error('Enter the trainer passphrase.'); return }
    setDeleting(true)
    try {
      const out = await deleteAssessmentSessions(selectedId as number, passphrase, trainerName())
      if (deletePassphrase.trim()) rememberPassphrase(deletePassphrase.trim())
      setSessions([])
      setSessionTotal(0)
      setSessionCounts(EMPTY_COUNTS)
      setDeleteOpen(false)
      setDeletePassphrase('')
      toast.success(`Deleted ${out.sessions} codes`)
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string } } }
      toast.error(err?.response?.data?.detail || 'Failed to delete sessions')
    } finally {
      setDeleting(false)
    }
  }

  /**
   * Papers and the answer key. Both hand over the exam, so both are
   * passphrase-gated; the passphrase comes from whatever was verified
   * elsewhere in the module this session.
   */
  async function runDownload(what: 'papers' | 'key') {
    if (!selectedId) return
    try {
      await (what === 'papers'
        ? exportAssessmentPDF(Number(selectedId))
        : exportAnswerKey(Number(selectedId)))
    } catch (e) {
      toast.error(errorMessage(e, 'Download failed'))
    }
  }

  async function downloadResponsesExcel() {
    if (!selectedId) return
    try {
      await downloadAssessmentResponsesXlsx(Number(selectedId))
    } catch (e) {
      toast.error(errorMessage(e, 'Could not download the responses'))
    }
  }

  async function openReview(sessionId: number) {
    if (!selectedId) return
    setReviewLoading(true)
    setReviewSessionId(sessionId)
    setCorrecting(null)
    setReason('')
    setCorrectionPassphrase('')
    try {
      const { data } = await api.get(`/assessment/${selectedId}/session/${sessionId}/review`)
      setReviewData(data)
    } catch (e) { toast.error(errorMessage(e, 'Failed to load review')) }
    finally { setReviewLoading(false) }
  }

  /**
   * Correct one answer. Auto-grading compares letters — it cannot know a key
   * was wrong, or that a coder explained a defensible reading offline.
   */
  async function saveCorrection(questionIndex: number, isCorrect: boolean) {
    if (!selectedId || reviewSessionId == null) return
    const note = reason.trim()
    if (note.length < 5) { toast.error('Enter a justification before correcting.'); return }
    const passphrase = getPassphrase() || correctionPassphrase.trim()
    if (!passphrase) { toast.error('Enter the trainer passphrase.'); return }
    if (correctionPassphrase.trim()) rememberPassphrase(correctionPassphrase.trim())
    setSaving(true)
    try {
      await overrideAssessmentAnswer(Number(selectedId), reviewSessionId, questionIndex, {
        is_correct: isCorrect, reason: note, trainer_name: trainerName(),
      }, passphrase)
      // Reload rather than patching locally: the score, the corrections count
      // and the session row all move together, and re-reading is the only way
      // to be sure the screen shows what was actually stored.
      await openReview(reviewSessionId)
      await loadSessions(Number(selectedId), sessionPage)
      toast.success('Correction saved — score updated.')
      setCorrectionPassphrase('')
    } catch (e) {
      toast.error(errorMessage(e, 'Could not save the correction'))
    } finally { setSaving(false) }
  }

  async function releaseDevice(row: SessionRow) {
    if (!window.confirm(`Release the browser holding ${row.coder_name}'s paper?\n\n` +
      'Their answers and remaining time are kept; they can carry on from another browser. ' +
      'Do this only when they have asked — it is also how a second machine would get in.')) return
    try {
      await releaseAssessmentSession(row.session_id, trainerName())
      toast.success(`Released — ${row.coder_name} can open the paper again`)
      if (selectedId) loadSessions(selectedId as number)
    } catch (e) {
      toast.error(errorMessage(e, 'Could not release the session'))
    }
  }

  async function addLate(name: string, empId: string): Promise<boolean> {
    if (!selectedId) return false
    try {
      const out = await addLateCandidates(selectedId as number, [{ coder_name: name, employee_id: empId || undefined }], trainerName())
      if (!out.added.length) { toast.error(`${name} is already on this assessment`); return false }
      const a = out.added[0]
      toast.success(`${name} added — Assessment ID ${a.session_token} (${a.questions} questions, ${out.duration_minutes} min)`, { duration: 8000 })
      loadSessions(selectedId as number)
      return true
    } catch (e) {
      toast.error(errorMessage(e, 'Could not add the candidate'))
      return false
    }
  }

  async function reissueCode(row: SessionRow) {
    if (!window.confirm(`Issue ${row.coder_name} a new Assessment ID?\n\n` +
      'The current ID stops working immediately. Their answers, remaining time and any result are kept. ' +
      'The start window is not extended. Give them the new ID.')) return
    try {
      const out = await reissueAssessmentSession(row.session_id, trainerName())
      navigator.clipboard?.writeText(out.token).catch(() => {})
      toast.success(`New ID for ${row.coder_name}: ${out.token} (copied)`, { duration: 8000 })
      if (selectedId) loadSessions(selectedId as number)
    } catch (e) {
      toast.error(errorMessage(e, 'Could not reissue the ID'))
    }
  }

  async function reactivate(row: SessionRow) {
    if (!window.confirm(`Reactivate ${row.coder_name}'s Assessment ID?\n\n` +
      'The same ID and the same paper open again for 8 hours from now. ' +
      'Their time limit starts only when they begin.')) return
    try {
      await reactivateAssessmentSession(row.session_id, trainerName())
      toast.success(`${row.coder_name} can start now: ${row.session_token}`, { duration: 6000 })
      if (selectedId) loadSessions(selectedId as number)
    } catch (e) {
      toast.error(errorMessage(e, 'Could not reactivate the ID'))
    }
  }

  function copyToken(token: string) {
    navigator.clipboard.writeText(token)
    toast.success('Assessment ID copied')
  }

  const hasSessions = sessions.length > 0
  const pending = sessionCounts.pending
  const inProgress = sessionCounts.in_progress
  const submitted = sessionCounts.submitted + (sessionCounts.auto_submitted || 0)
  const selectedAssessment = assessments.find(a => a.id === selectedId) ?? null
  // Whole-assessment counts from the server, never the loaded page or the
  // search. "expired" is left out: it also counts codes that lapsed unused,
  // which may still be deleted — the server decides those, and refuses
  // anything that was started.
  const issuedCodes = Object.values(sessionCounts).reduce((a, b) => a + (b || 0), 0)
  const anyoneStarted = inProgress + submitted > 0

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>

      {/* Assessment selector */}
      <div style={s.card}>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' as const }}>
          <div style={{ flex: 1, minWidth: 200 }}>
            <label style={s.label}>Select Assessment</label>
            <select
              style={s.select}
              value={selectedId}
              disabled={loadingAssessments}
              onFocus={() => { if (!assessments.length) loadAssessments() }}
              onChange={e => handleSelectAssessment(e.target.value ? Number(e.target.value) : '')}
            >
              <option value="">— Choose an assessment —</option>
              {assessments.map(a => (
                <option key={a.id} value={a.id}>{a.assessment_name} (#{a.id})</option>
              ))}
            </select>
          </div>
          {selectedId && (
            <>
              <button style={s.btnOutline} onClick={() => loadSessions(selectedId as number, sessionPage)} disabled={loadingSessions}>
                <RefreshCw size={13} style={loadingSessions ? { animation: 'spin 1s linear infinite' } : {}} />
                Refresh
              </button>
              {hasSessions && (
                <>
                  <AddLatePerson what="candidate" onAdd={addLate} />
                  <button style={s.btnOutline} onClick={copyPendingTokens}
                    title="Copy only the ids for coders who have not sat it yet">
                    <Copy size={13} /> Copy Pending IDs
                  </button>
                  <button style={s.btnOutline} onClick={downloadResponsesExcel} title="Download full per-question breakdown as Excel">
                    <Download size={13} /> Responses (.xlsx)
                  </button>
                  {release && selectedId && (
                    <ReleaseResults state={release} people="coder"
                      sees={`their score, and the questions they got wrong with the correct answers for ${release.review_days} days`}
                      onRelease={async () => { await releaseAssessmentResults(selectedId as number, trainerName()); loadSessions(selectedId as number) }}
                      onWithdraw={async () => { await withdrawAssessmentResults(selectedId as number, trainerName()); loadSessions(selectedId as number) }} />
                  )}
                  {/* These lived on History, which is a read-only record and
                      the wrong place to act from. Here the assessment is
                      already chosen and the other downloads sit alongside. */}
                  <button style={s.btnOutline} onClick={() => runDownload('papers')}
                    title="Every coder's question paper, as a .zip of PDFs">
                    <Download size={13} /> Papers (.zip)
                  </button>
                  <button style={{ ...s.btnOutline, color: '#4f46e5' }} onClick={() => runDownload('key')}
                    title="The answer key for this assessment">
                    <Download size={13} /> Answer Key
                  </button>
                  <button
                    style={anyoneStarted ? { ...s.btnDanger, opacity: 0.45, cursor: 'not-allowed' } : s.btnDanger}
                    disabled={anyoneStarted}
                    onClick={() => setDeleteOpen(o => !o)}
                    title={anyoneStarted
                      ? 'Someone has already started this assessment, so its codes can no longer be deleted'
                      : 'Delete every issued code for this assessment'}>
                    <Trash2 size={13} /> Delete Sessions
                  </button>
                </>
              )}
            </>
          )}
        </div>
        {deleteOpen && !anyoneStarted && (
          <div style={{ marginTop: 12, padding: 12, borderRadius: 8, border: '1px solid #fca5a5', background: '#fef2f2' }}>
            <div style={{ fontSize: 12, fontWeight: 700, color: '#991b1b' }}>
              Delete all {issuedCodes} issued codes for this assessment?
            </div>
            <div style={{ fontSize: 12, color: '#7f1d1d', marginTop: 4 }}>
              This cannot be undone. Codes already handed out will stop working.
            </div>
            <div style={{ display: 'flex', gap: 8, marginTop: 10, alignItems: 'center', flexWrap: 'wrap' as const }}>
              {!getPassphrase() && (
                <input
                  type="password"
                  autoComplete="current-password"
                  value={deletePassphrase}
                  onChange={e => setDeletePassphrase(e.target.value)}
                  placeholder="Trainer passphrase"
                  style={{ width: 220, padding: '7px 10px', borderRadius: 8, border: '1px solid #fca5a5', fontSize: 12 }}
                />
              )}
              <button style={s.btnDanger} onClick={handleDelete}
                disabled={deleting || (!getPassphrase() && !deletePassphrase.trim())}>
                <Trash2 size={13} /> {deleting ? 'Deleting…' : 'Delete codes'}
              </button>
              <button style={s.btnOutline} onClick={() => { setDeleteOpen(false); setDeletePassphrase('') }}>
                Cancel
              </button>
            </div>
          </div>
        )}
      </div>

      {(hasSessions || (selectedId && (search || statusFilter))) && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' as const }}>
          <input
            value={search}
            onChange={e => { setSearch(e.target.value); setSessionPage(1) }}
            onKeyDown={e => { if (e.key === 'Escape') setSearch('') }}
            placeholder="Find a coder or employee ID…"
            style={{ ...s.select, maxWidth: 240 }}
          />
          <select value={statusFilter} onChange={e => { setStatusFilter(e.target.value); setSessionPage(1) }}
            style={{ ...s.select, maxWidth: 170 }}>
            <option value="">All statuses</option>
            <option value="pending">Pending</option>
            <option value="in_progress">In progress</option>
            <option value="submitted">Submitted</option>
            <option value="expired">Expired</option>
          </select>
          {(search || statusFilter || sessionTotal > SESSION_PAGE_SIZE) && (
            <span style={{ fontSize: 11, color: '#6b7280' }}>
              {sessions.length} on this page · {sessionTotal} total
            </span>
          )}
          {/* Sessions change while a trainer watches — a coder submits, a clock
              runs out — so the screen should say how old what it shows is. */}
          {lastRefreshed && (
            <span style={{ marginLeft: 'auto', fontSize: 11, color: '#9ca3af' }}>
              Updated {lastRefreshed.toLocaleTimeString()}
            </span>
          )}
        </div>
      )}

      {/* Randomisation stats — shown once an assessment is selected */}
      {selectedAssessment?.randomisation_stats && (
        <RandomisationStatsCard
          stats={selectedAssessment.randomisation_stats}
          itemLabel="questions"
        />
      )}

      {/* Sessions table */}
      {hasSessions ? (
        <>
          {/* Summary stats */}
          <div style={{ display: 'flex', gap: 12 }}>
            {[
              { label: 'Total', value: sessionTotal, bg: 'rgba(255,255,255,0.85)', color: '#374151', border: '1px solid #d1d5db' },
              { label: 'Pending', value: pending, bg: '#fef9c3', color: '#854d0e', border: '1px solid #fde68a' },
              { label: 'In Progress', value: inProgress, bg: '#bfdbfe', color: '#1e40af', border: '1px solid #93c5fd' },
              { label: 'Submitted', value: submitted, bg: '#dcfce7', color: '#15803d', border: '1px solid #86efac' },
            ].map(stat => (
              <div key={stat.label} style={{ ...s.statBox, background: stat.bg, color: stat.color, border: stat.border }}>
                <div style={{ fontSize: 22, fontWeight: 800 }}>{stat.value}</div>
                <div style={{ fontSize: 11, fontWeight: 600 }}>{stat.label}</div>
              </div>
            ))}
          </div>

          {selectedId && <JoinPanel module="assessment" batchId={selectedId as number} trainer={trainerName()} reloadKey={sessions} />}
          <div style={s.tableWrap}>
            <table style={s.table}>
              <thead>
                <tr style={s.thead}>
                  {['Coder', 'Emp ID', 'Assessment ID', 'Status', 'Score', 'Time Taken', 'Submitted', 'Expires', 'Actions'].map(h => (
                    <th key={h} style={s.th}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sessions.map(row => {
                  const ast = STATUS_STYLE[row.status] || STATUS_STYLE.pending
                  const timeTaken = row.time_taken_seconds
                    ? `${Math.floor(row.time_taken_seconds / 60)}m ${row.time_taken_seconds % 60}s`
                    : '—'
                  return (
                    <tr key={row.session_id} style={s.tr}>
                      <td style={{ ...s.td, fontWeight: 600 }}>{row.coder_name}</td>
                      <td style={{ ...s.td, fontSize: 12, color: '#6b7280' }}>{row.employee_id || '—'}</td>
                      <td style={s.td}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                          <code style={{ fontSize: 12, background: '#f3f4f6', padding: '2px 6px', borderRadius: 4, whiteSpace: 'nowrap' }}>
                            {row.session_token}
                          </code>
                          <button
                            style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#6b7280', padding: 2 }}
                            onClick={() => copyToken(row.session_token)}
                            title="Copy Assessment ID"
                          >
                            <Copy size={12} />
                          </button>
                          <button
                            style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#6b7280', padding: 2 }}
                            onClick={() => reissueCode(row)}
                            title="Issue a new Assessment ID — the old one stops working; answers are kept"
                          >
                            <RefreshCw size={12} />
                          </button>
                        </div>
                      </td>
                      <td style={s.td}>
                        <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 9px', borderRadius: 20, background: ast.bg, color: ast.text, whiteSpace: 'nowrap' as const }}>
                          {ast.label}
                        </span>
                        {row.status === 'expired' && !row.started_at && (
                          <button
                            onClick={() => reactivate(row)}
                            title="Open this ID again for 8 hours: same ID, same paper"
                            style={{ marginLeft: 6, fontSize: 11, fontWeight: 600, padding: '2px 8px', borderRadius: 6,
                                     border: '1px solid #99f6e4', background: '#f0fdfa', color: '#0f766e', cursor: 'pointer' }}
                          >
                            Reactivate
                          </button>
                        )}
                        {row.review_until && (
                          <div style={{ fontSize: 10, color: '#6b7280', marginTop: 3, whiteSpace: 'nowrap' }}
                            title="The score stays visible; the review of wrong answers closes on this date">
                            {new Date(row.review_until) > new Date()
                              ? `Review open until ${new Date(row.review_until).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}`
                              : 'Review closed · score visible'}
                          </div>
                        )}
                      </td>
                      <td style={{ ...s.td, fontWeight: 700, color: scoreColour(row.score_pct) }}>
                        {row.score_pct !== null ? `${row.score_pct}%` : '—'}
                        {row.correct_count !== null && row.total_questions !== null && (
                          <span style={{ fontSize: 11, fontWeight: 400, color: '#9ca3af', marginLeft: 4 }}>
                            ({row.correct_count}/{row.total_questions})
                          </span>
                        )}
                      </td>
                      <td style={{ ...s.td, fontSize: 12, color: '#6b7280' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                          <Clock size={11} />
                          {timeTaken}
                        </div>
                      </td>
                      <td style={{ ...s.td, fontSize: 12, color: '#6b7280' }}>
                        {row.submitted_at
                          ? new Date(row.submitted_at).toLocaleString()
                          : '—'}
                        {row.auto_submitted && (
                          <span style={{ fontSize: 10, marginLeft: 4, color: '#7c3aed' }}>(auto)</span>
                        )}
                        {/* A score that was moved by hand should say so on the
                            row, not only inside the review it came from. */}
                        {row.corrected && (
                          <span title="A trainer corrected at least one answer — open the review for the reason"
                            style={{ fontSize: 9, marginLeft: 6, fontWeight: 800, color: '#7c3aed', background: '#ede9fe', borderRadius: 20, padding: '2px 7px' }}>
                            CORRECTED
                          </span>
                        )}
                      </td>
                      {/* Expiry is only news for a session nobody has sat: once
                          submitted the deadline no longer decides anything. */}
                      <td style={{ ...s.td, fontSize: 12, whiteSpace: 'nowrap' as const,
                                   color: row.status === 'pending' ? '#92400e' : '#9ca3af' }}>
                        {row.status === 'pending' || row.status === 'in_progress'
                          ? new Date(row.expires_at).toLocaleString()
                          : '—'}
                      </td>
                      <td style={s.td}>
                        {(row.status === 'submitted' || row.status === 'auto_submitted') ? (
                          <button
                            style={{ display: 'flex', alignItems: 'center', gap: 4, padding: '4px 10px', background: '#ede9fe', color: '#6d28d9', border: '1px solid #c4b5fd', borderRadius: 7, cursor: 'pointer', fontSize: 11, fontWeight: 700 }}
                            onClick={() => openReview(row.session_id)}
                          >
                            <Eye size={12} /> Review
                          </button>
                        ) : row.held ? (
                          <button
                            title={`Held by a browser, active ${row.held_minutes_ago ?? 0} min ago`}
                            style={{ display: 'flex', alignItems: 'center', gap: 4, padding: '4px 10px', background: '#fff7ed', color: '#c2410c', border: '1px solid #fed7aa', borderRadius: 7, cursor: 'pointer', fontSize: 11, fontWeight: 700, whiteSpace: 'nowrap' as const }}
                            onClick={() => releaseDevice(row)}
                          >
                            <Unlock size={12} /> Release device
                          </button>
                        ) : (
                          <span style={{ color: '#d1d5db', fontSize: 11 }}>—</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {sessionTotal > SESSION_PAGE_SIZE && (
            <Pager page={sessionPage} total={sessionTotal} pageSize={SESSION_PAGE_SIZE} onPage={setSessionPage} />
          )}
          {selectedId && <SessionActivity url={`/assessment/${selectedId}/session-events`} reloadKey={sessions} />}

          <div style={{ fontSize: 12, color: '#9ca3af', display: 'flex', alignItems: 'center', gap: 6 }}>
            <AlertCircle size={12} />
            Share Assessment IDs with coders. They access the assessment at <strong>/take-assessment</strong> on this portal.
          </div>
        </>
      ) : selectedId && !loadingSessions && (search || statusFilter) ? (
        <div style={s.emptyState}>No session matches the current filter.</div>
      ) : null}

      {/* Review Modal */}
      {(reviewLoading || reviewData) && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 1000, display: 'flex', alignItems: 'flex-start', justifyContent: 'center', overflowY: 'auto', padding: '32px 16px' }}>
          <div style={{ background: '#fff', borderRadius: 16, width: '100%', maxWidth: 860, boxShadow: '0 20px 60px rgba(0,0,0,0.18)', position: 'relative' }}>
            {reviewLoading ? (
              <div style={{ padding: 48, textAlign: 'center', color: '#9ca3af', fontSize: 14 }}>Loading review…</div>
            ) : reviewData && (
              <>
                {/* Modal header */}
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '18px 24px', borderBottom: '1px solid #f3f4f6' }}>
                  <div>
                    <div style={{ fontWeight: 800, fontSize: 16, color: '#111' }}>{reviewData.coder_name} — Answer Review</div>
                    <div style={{ fontSize: 12, color: '#6b7280', marginTop: 2 }}>
                      Score: <strong style={{ color: scoreColour(reviewData.score_pct) }}>{reviewData.score_pct !== null ? `${reviewData.score_pct}%` : '—'}</strong>
                      {' '}· {reviewData.correct_count ?? '—'}/{reviewData.total_questions} correct
                      {reviewData.submitted_at && ` · Submitted ${new Date(reviewData.submitted_at).toLocaleString()}`}
                      {reviewData.corrections > 0 && (
                        <span style={{ marginLeft: 8, fontSize: 11, fontWeight: 800, color: '#7c3aed', background: '#ede9fe', borderRadius: 20, padding: '2px 8px' }}>
                          {reviewData.corrections} corrected
                        </span>
                      )}
                    </div>
                  </div>
                  <button onClick={() => setReviewData(null)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#6b7280', padding: 4 }}>
                    <X size={20} />
                  </button>
                </div>

                {/* Questions */}
                <div style={{ padding: '16px 24px', display: 'flex', flexDirection: 'column', gap: 16 }}>
                  {reviewData.questions.map((q, qi) => (
                    <div key={qi} style={{ border: `1.5px solid ${q.voided ? '#e5e7eb' : q.answered ? (q.is_correct ? '#86efac' : '#fca5a5') : '#e5e7eb'}`, borderRadius: 10, overflow: 'hidden' }}>
                      {/* Q header */}
                      <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10, padding: '12px 16px', background: q.voided ? '#fafafa' : q.answered ? (q.is_correct ? '#f0fdf4' : '#fef2f2') : '#fafafa' }}>
                        <span style={{ fontWeight: 800, fontSize: 12, color: '#6b7280', minWidth: 28 }}>Q{qi + 1}</span>
                        <div style={{ flex: 1 }}>
                          <div style={{ fontSize: 13, fontWeight: 600, color: '#111', lineHeight: 1.5 }}>{q.question_text}</div>
                          <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
                            <span style={{ fontSize: 11, color: '#9ca3af' }}>{q.topic}</span>
                            <span style={{ fontSize: 11, color: '#9ca3af' }}>·</span>
                            <span style={{ fontSize: 11, color: '#9ca3af' }}>{q.difficulty}</span>
                          </div>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                          {q.key_corrected && (
                            <span title="The answer key was corrected after this paper was sat; it is graded on the corrected key."
                              style={{ fontSize: 10, fontWeight: 800, color: '#7c3aed', background: '#ede9fe', borderRadius: 20, padding: '2px 8px' }}>
                              KEY CORRECTED
                            </span>
                          )}
                          {q.voided ? (
                            <span style={{ fontSize: 12, color: '#6b7280', fontWeight: 700 }}>Voided, not scored</span>
                          ) : q.answered ? (
                            q.is_correct
                              ? <span style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 12, fontWeight: 700, color: '#15803d' }}><CheckCircle size={14} /> Correct</span>
                              : <span style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 12, fontWeight: 700, color: '#dc2626' }}><XCircle size={14} /> Wrong</span>
                          ) : (
                            <span style={{ fontSize: 12, color: '#9ca3af' }}>Unanswered</span>
                          )}
                          {q.overridden && (
                            <span title={`Corrected by ${q.override_by}: ${q.override_reason}`}
                              style={{ fontSize: 10, fontWeight: 800, color: '#7c3aed', background: '#ede9fe', borderRadius: 20, padding: '2px 8px' }}>
                              CORRECTED
                            </span>
                          )}
                          {q.answered && !q.voided && (
                            <button
                              onClick={() => { setCorrecting(correcting === qi ? null : qi); setReason(q.override_reason || '') }}
                              style={{ fontSize: 11, fontWeight: 700, color: '#7c3aed', background: 'none', border: 'none', cursor: 'pointer', textDecoration: 'underline', padding: 0 }}>
                              {correcting === qi ? 'Cancel' : q.overridden ? 'Change' : 'Correct'}
                            </button>
                          )}
                        </div>
                      </div>

                      {/* A correction needs a reason before it can be saved —
                          without one it cannot be told apart from a mistake,
                          and this is the only place a coder's result moves
                          after the fact. */}
                      {correcting === qi && (
                        <div style={{ padding: '12px 16px', background: '#faf5ff', borderTop: '1px solid #e9d5ff' }}>
                          <div style={{ fontSize: 11, fontWeight: 700, color: '#6b21a8', marginBottom: 6 }}>
                            Why is this being corrected? (required)
                          </div>
                          <textarea
                            value={reason}
                            onChange={e => setReason(e.target.value)}
                            rows={2}
                            placeholder="e.g. Answer key was wrong — E11.22 sequencing is also defensible; discussed with coder."
                            style={{ width: '100%', padding: '8px 10px', borderRadius: 8, border: '1px solid #e9d5ff', fontSize: 12, fontFamily: 'inherit', resize: 'vertical' }}
                          />
                          {!getPassphrase() && (
                            <div style={{ marginTop: 8 }}>
                              <div style={{ fontSize: 11, fontWeight: 700, color: '#6b21a8', marginBottom: 6 }}>
                                Trainer passphrase
                              </div>
                              <input
                                type="password"
                                autoComplete="current-password"
                                value={correctionPassphrase}
                                onChange={e => setCorrectionPassphrase(e.target.value)}
                                placeholder="Required to save correction"
                                style={{ width: 260, maxWidth: '100%', padding: '8px 10px', borderRadius: 8, border: '1px solid #e9d5ff', fontSize: 12 }}
                              />
                            </div>
                          )}
                          <div style={{ display: 'flex', gap: 8, marginTop: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                            <button disabled={saving || reason.trim().length < 5 || (!getPassphrase() && !correctionPassphrase.trim())}
                              onClick={() => saveCorrection(qi, true)}
                              style={{ display: 'flex', alignItems: 'center', gap: 5, padding: '6px 12px', borderRadius: 8, border: 'none', background: (reason.trim().length < 5 || (!getPassphrase() && !correctionPassphrase.trim())) ? '#e5e7eb' : '#16a34a', color: (reason.trim().length < 5 || (!getPassphrase() && !correctionPassphrase.trim())) ? '#9ca3af' : '#fff', cursor: (reason.trim().length < 5 || (!getPassphrase() && !correctionPassphrase.trim())) ? 'not-allowed' : 'pointer', fontSize: 12, fontWeight: 700 }}>
                              <CheckCircle size={13} /> Mark correct
                            </button>
                            <button disabled={saving || reason.trim().length < 5 || (!getPassphrase() && !correctionPassphrase.trim())}
                              onClick={() => saveCorrection(qi, false)}
                              style={{ display: 'flex', alignItems: 'center', gap: 5, padding: '6px 12px', borderRadius: 8, border: 'none', background: (reason.trim().length < 5 || (!getPassphrase() && !correctionPassphrase.trim())) ? '#e5e7eb' : '#dc2626', color: (reason.trim().length < 5 || (!getPassphrase() && !correctionPassphrase.trim())) ? '#9ca3af' : '#fff', cursor: (reason.trim().length < 5 || (!getPassphrase() && !correctionPassphrase.trim())) ? 'not-allowed' : 'pointer', fontSize: 12, fontWeight: 700 }}>
                              <XCircle size={13} /> Mark wrong
                            </button>
                            <span style={{ fontSize: 11, color: '#9ca3af' }}>
                              {saving ? 'Saving…' : 'Recorded in the audit log with your name.'}
                            </span>
                          </div>
                          {q.overridden && q.override_by && (
                            <div style={{ fontSize: 11, color: '#6b21a8', marginTop: 8 }}>
                              Previously corrected by {q.override_by}
                              {q.override_at && ` on ${new Date(q.override_at).toLocaleDateString()}`}
                              {/* The grader's original verdict, so the change is legible. */}
                              {' '}· auto-graded {q.auto_is_correct ? 'correct' : 'wrong'}
                            </div>
                          )}
                        </div>
                      )}
                      {/* Options */}
                      <div style={{ padding: '10px 16px', display: 'flex', flexDirection: 'column', gap: 6 }}>
                        {q.options.map(opt => {
                          let bg = 'transparent', border = '1px solid #e5e7eb', color = '#374151', fw: React.CSSProperties['fontWeight'] = 400
                          if (opt.is_correct) { bg = '#f0fdf4'; border = '1.5px solid #86efac'; color = '#15803d'; fw = 700 }
                          if (opt.selected && !opt.is_correct) { bg = '#fef2f2'; border = '1.5px solid #fca5a5'; color = '#dc2626'; fw = 700 }
                          return (
                            <div key={opt.letter} style={{ display: 'flex', alignItems: 'flex-start', gap: 10, padding: '7px 10px', borderRadius: 7, background: bg, border, color }}>
                              <span style={{ fontWeight: 800, minWidth: 20, fontSize: 12 }}>{opt.letter}</span>
                              <span style={{ fontSize: 13, fontWeight: fw, flex: 1 }}>{opt.text}</span>
                              <div style={{ display: 'flex', gap: 6, fontSize: 11, fontWeight: 700 }}>
                                {opt.selected && <span style={{ color: opt.is_correct ? '#15803d' : '#dc2626' }}>← Selected</span>}
                                {opt.is_correct && <span style={{ color: '#15803d' }}>✓ Correct</span>}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  ))}
                </div>

                {/* Modal footer */}
                <div style={{ padding: '12px 24px', borderTop: '1px solid #f3f4f6', display: 'flex', justifyContent: 'flex-end' }}>
                  <button onClick={() => setReviewData(null)} style={{ padding: '8px 20px', background: '#7c3aed', color: '#fff', border: 'none', borderRadius: 8, cursor: 'pointer', fontWeight: 700, fontSize: 13 }}>
                    Close
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function Pager({ page, total, pageSize, onPage }: {
  page: number
  total: number
  pageSize: number
  onPage: (page: number) => void
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const start = total === 0 ? 0 : (page - 1) * pageSize + 1
  const end = Math.min(total, page * pageSize)
  return (
    <div style={s.pager}>
      <button style={s.btnOutline} disabled={page <= 1}
        onClick={() => onPage(Math.max(1, page - 1))}>
        Previous
      </button>
      <span style={{ fontSize: 11, color: '#6b7280' }}>{start}-{end} of {total}</span>
      <button style={s.btnOutline} disabled={page >= pages}
        onClick={() => onPage(Math.min(pages, page + 1))}>
        Next
      </button>
    </div>
  )
}

const s: Record<string, React.CSSProperties> = {
  card: { background: 'rgba(255,255,255,0.72)', backdropFilter: 'blur(16px)', WebkitBackdropFilter: 'blur(16px)', border: '1px solid rgba(255,255,255,0.7)', borderRadius: 16, padding: '20px 22px', display: 'flex', flexDirection: 'column', gap: 14, boxShadow: '0 4px 24px rgba(124,58,237,0.06), 0 1px 4px rgba(0,0,0,0.04)' },
  cardTitle: { fontSize: 13, fontWeight: 800, color: '#374151', paddingLeft: 10, borderLeft: '3px solid #7c3aed' },
  label: { fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 0.4 },
  select: { padding: '9px 12px', border: '1px solid #e5e7eb', borderRadius: 8, fontSize: 13, background: '#fff', color: '#374151', width: '100%', marginTop: 4 },
  input: { padding: '8px 10px', border: '1px solid #e5e7eb', borderRadius: 8, fontSize: 13, fontFamily: 'inherit', background: '#fff', width: '100%' },
  field: { display: 'flex', flexDirection: 'column', gap: 4 },
  btnOutline: { display: 'flex', alignItems: 'center', gap: 5, padding: '7px 12px', border: '1px solid #e5e7eb', borderRadius: 8, background: 'rgba(255,255,255,0.7)', cursor: 'pointer', fontSize: 12, fontWeight: 600, color: '#374151' },
  btnDanger: { display: 'flex', alignItems: 'center', gap: 5, padding: '7px 12px', background: '#fee2e2', color: '#dc2626', border: '1px solid #fca5a5', borderRadius: 8, cursor: 'pointer', fontSize: 12, fontWeight: 600 },
  statBox: { flex: 1, borderRadius: 10, padding: '12px 16px', textAlign: 'center' as const },
  emptyState: { padding: 30, border: '1px dashed #e5e7eb', borderRadius: 14, color: '#9ca3af', textAlign: 'center' as const, background: 'rgba(255,255,255,0.5)', fontSize: 13 },
  tableWrap: { background: 'rgba(255,255,255,0.6)', backdropFilter: 'blur(14px)', border: '1px solid rgba(255,255,255,0.65)', borderRadius: 14, overflow: 'auto', maxHeight: '60vh' },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: 13 },
  thead: { background: 'rgba(249,250,251,0.8)' },
  th: { padding: '10px 14px', textAlign: 'left', fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 0.4, borderBottom: '1px solid #f3f4f6', whiteSpace: 'nowrap' },
  tr: { borderBottom: '1px solid #f3f4f6' },
  td: { padding: '10px 14px', color: '#374151', verticalAlign: 'middle' },
  pager: { display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 8, marginTop: 10 },
}
