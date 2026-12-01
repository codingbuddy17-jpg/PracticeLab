import { useCallback, useEffect, useRef, useState } from 'react'
import { PoaSelect } from '../components/PoaSelect'
import { useParams } from 'react-router-dom'
import {
  AlertTriangle, Check, CheckCircle, ChevronRight, Circle, Copy, Download, Flag, Plus,
  Save, Send, Trash2, X,
} from 'lucide-react'
import {
  AuditChart, AuditResultRow, AuditSessionData, AuditSummary, ChartWork,
  Finding, SectionSpec, downloadAuditSessionReviewByToken, openAuditSession, saveAuditDraft, submitAuditSession,
} from '../api/auditorApi'
import { ISSUE_COLORS } from './practicelab/shared'
import { checkField, isBlocking } from '../codeFormat'
import { useCodeDescriptions } from '../hooks/useCodeDescriptions'
import { CodeInfo } from '../api/codesApi'
import { CodeSuggest } from '../components/CodeSuggest'
import { ChartListItem, FlagButton, PreSubmitRow, SavedExitCard, SessionProgress, SubmittedCard } from '../components/SessionShell'
import { REVIEW_STATUS, reviewScoreColor } from '../theme'
import { SubmissionReview, TypedNotes } from '../components/SubmissionReview'

/**
 * The auditor's working screen.
 *
 * Nothing here knows whether a chart carries introduced errors. Structure comes
 * from the specialty — served by the API rather than hardcoded — and content is
 * whatever claim the chart was assigned. A clean chart renders identically to one
 * carrying errors, which is the whole basis of measuring restraint: an empty state
 * drawn differently, or a section collapsed because nothing was mutated, would
 * tell the auditor the answer before they looked.
 */

const NO_CHANGES = 'no_changes'
const NEEDS_CHANGES = 'needs_changes'

type ChartState = {
  verdicts: Record<string, string>
  findings: Finding[]
  query_flag: boolean
  query_text: string
  notes: string
  flagged: boolean
}

const EMPTY_STATE = (): ChartState => ({
  verdicts: {}, findings: [], query_flag: false, query_text: '', notes: '', flagged: false,
})

function rowsFor(chart: AuditChart, section: string) {
  if (section === 'SDx') return chart.claim.sdx || []
  if (section === 'PCS') return chart.claim.pcs || []
  if (section === 'CPT') return chart.claim.cpt || []
  return []
}

/** A section is settled once the auditor has said something about it. */
function sectionSettled(state: ChartState, key: string) {
  return state.verdicts[key] === NO_CHANGES || state.verdicts[key] === NEEDS_CHANGES
}

/** A "needs changes" verdict with nothing behind it is not a finding — and a
 *  half-written one cannot be matched, so it would score as an over-call. */
function chartGaps(state: ChartState, sections: SectionSpec[], supportsQuery: boolean) {
  const gaps: string[] = []
  for (const spec of sections) {
    if (!sectionSettled(state, spec.key)) { gaps.push(`${spec.key} needs a verdict`); continue }
    if (state.verdicts[spec.key] !== NEEDS_CHANGES) continue
    const mine = state.findings.filter(f => f.section === spec.key)
    if (!mine.length) { gaps.push(`${spec.key} is marked as needing changes but says nothing`); continue }
    if (mine.some(f => f.action === 'Add' && !(f.correct_value || '').trim()))
      gaps.push(`${spec.key} has an empty code to add`)
    if (spec.fields.includes('poa') && mine.some(f => f.action === 'Add' && !(f.poa || '').trim()))
      gaps.push(`${spec.key} has a missing diagnosis without POA`)
    if (mine.some(f => f.action === 'Revise' && !(f.correct_value || '').trim()))
      gaps.push(`${spec.key} has a revision with no corrected value`)
    // Shape problems are shown at the box and never block — except units and
    // pointers, where there is no legitimate non-numeric value and letting one
    // through would be scored as a wrong answer rather than a typo.
    for (const f of mine) {
      for (const field of ['units', 'pointers']) {
        const v = String((f as any)[field] ?? '')
        if (!v) continue
        const c = checkField(spec.key, field, v)
        if (!c.ok && isBlocking(field)) gaps.push(`${spec.key}: ${c.hint}`)
      }
    }
  }
  if (supportsQuery && state.query_flag && !state.query_text.trim())
    gaps.push('the query has not been written')
  return gaps
}

function chartComplete(state: ChartState, sections: SectionSpec[], supportsQuery: boolean) {
  return chartGaps(state, sections, supportsQuery).length === 0
}

function chartTouched(state: ChartState) {
  return Object.keys(state.verdicts).length > 0 || state.findings.length > 0
}

export function AuditSession() {
  const { token } = useParams<{ token: string }>()
  const [session, setSession] = useState<AuditSessionData | null>(null)
  const [states, setStates] = useState<Record<number, ChartState>>({})
  const [activeId, setActiveId] = useState<number | null>(null)
  const [view, setView] = useState<'working' | 'review' | 'submitted'>('working')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [savedAt, setSavedAt] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [outcome, setOutcome] = useState<{ summary: AuditSummary; results: AuditResultRow[]; show: boolean; passLine: number } | null>(null)
  const [toast, setToast] = useState('')
  const [dirty, setDirty] = useState(false)
  const [exiting, setExiting] = useState(false)
  const toastTimer = useRef<ReturnType<typeof setTimeout>>()

  // Audit findings are granular and slow to re-enter, so losing them to a
  // closed tab costs more than it does on the coder form. Same guard the coder
  // session uses, plus a save whenever the auditor moves between charts.
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const flash = useCallback((msg: string) => {
    setToast(msg)
    clearTimeout(toastTimer.current)
    toastTimer.current = setTimeout(() => setToast(''), 3200)
  }, [])

  useEffect(() => {
    if (!token) return
    openAuditSession(token).then(data => {
      setSession(data)
      if (data.status === 'submitted') {
        setOutcome({ summary: data.summary || ({} as AuditSummary), results: data.results || [], show: data.show_results, passLine: data.pass_threshold ?? 90 })
        setView('submitted')
      } else {
        const initial: Record<number, ChartState> = {}
        for (const c of data.charts) {
          initial[c.chart_id] = c.draft
            ? {
              verdicts: c.draft.section_verdicts || {},
              findings: c.draft.findings || [],
              query_flag: !!c.draft.query_flag,
              query_text: c.draft.query_text || '',
              notes: c.draft.auditor_notes || '',
              flagged: !!c.draft.flagged,
            }
            : EMPTY_STATE()
        }
        setStates(initial)
        setActiveId(data.charts[0]?.chart_id ?? null)
      }
      setLoading(false)
    }).catch(e => {
      const err = e as { response?: { data?: { detail?: string } } }
      setError(err?.response?.data?.detail || 'Access code not recognised')
      setLoading(false)
    })
  }, [token])

  const sections = session?.form?.sections || []
  /**
   * The sections THIS chart is reviewed on.
   *
   * The form spec is served per specialty, but E/M is not uniform: a
   * preventive visit, or one levelled by time, is not graded on medical
   * decision making, so the server omits MDM from that chart's list. Charts
   * without a list (every specialty but E/M) get the full set.
   *
   * Completeness has to use this too, or a chart could never be finished:
   * a section that was never drawn cannot be given a verdict.
   */
  const sectionsFor = (chart: any): SectionSpec[] => {
    const allowed: string[] | undefined = chart?.sections
    if (!allowed) return sections
    return sections.filter((sp: SectionSpec) => allowed.includes(sp.key))
  }
  const supportsQuery = !!session?.supports_query
  const activeChart = session?.charts.find(c => c.chart_id === activeId) || null
  const activeState = activeId !== null ? (states[activeId] || EMPTY_STATE()) : null
  const doneCount = (session?.charts || []).filter(
    c => chartComplete(states[c.chart_id] || EMPTY_STATE(), sectionsFor(c), supportsQuery)).length
  const findingCount = Object.values(states).reduce((n, st) => n + st.findings.length, 0)

  function patch(chartId: number, changes: Partial<ChartState>) {
    setStates(prev => ({ ...prev, [chartId]: { ...(prev[chartId] || EMPTY_STATE()), ...changes } }))
    setDirty(true)
  }

  /** Moving between charts saves first, so a lost connection costs one chart
   *  at most rather than the whole sitting. */
  async function goToChart(id: number) {
    if (id === activeId) return
    if (dirty) await save()
    setActiveId(id)
  }

  function toWork(): ChartWork[] {
    return (session?.charts || []).map(c => {
      const st = states[c.chart_id] || EMPTY_STATE()
      return {
        chart_id: c.chart_id,
        section_verdicts: st.verdicts,
        // A section marked "no changes" cannot carry findings — the two would
        // contradict each other, and the verdict is the auditor's claim.
        findings: st.findings.filter(f => st.verdicts[f.section] === NEEDS_CHANGES),
        query_flag: st.query_flag,
        query_text: st.query_text,
        auditor_notes: st.notes,
        flagged: st.flagged,
      }
    })
  }

  async function save() {
    if (!session) return
    setSaving(true)
    try {
      await saveAuditDraft(session.session_id, toWork())
      setSavedAt(new Date().toLocaleTimeString())
      setDirty(false)
    } catch { flash('Could not save — check your connection') }
    setSaving(false)
  }

  // Autosave, as the coder session has: every three minutes while there is
  // unsaved work. Before this an auditor saved only by the button or by moving
  // chart, so twenty minutes on one chart and a lost tab lost all of it.
  const saveRef = useRef(save)
  saveRef.current = save
  useEffect(() => {
    if (!dirty || view !== 'working') return
    const t = setInterval(() => { saveRef.current() }, 3 * 60 * 1000)
    return () => clearInterval(t)
  }, [dirty, view])

  async function submit() {
    if (!session) return
    const blocked = session.charts.filter(
      c => !chartComplete(states[c.chart_id] || EMPTY_STATE(), sectionsFor(c), supportsQuery))
    if (blocked.length) {
      setActiveId(blocked[0].chart_id)
      setView('working')
      const why = chartGaps(states[blocked[0].chart_id] || EMPTY_STATE(), sectionsFor(blocked[0]), supportsQuery)[0]
      flash(`${blocked[0].chart_number}: ${why}`)
      return
    }
    setSubmitting(true)
    try {
      const res = await submitAuditSession(session.session_id, toWork())
      setOutcome({ summary: res.summary, results: res.results || [], show: res.show_results, passLine: res.pass_threshold ?? 90 })
      setDirty(false)
      setView('submitted')
    } catch (e) {
      const err = e as { response?: { data?: { detail?: unknown } } }
      const d = err?.response?.data?.detail
      flash(typeof d === 'string' ? d : (d as { message?: string })?.message || 'Submission failed')
    }
    setSubmitting(false)
  }

  if (loading) return <div style={s.center}><div style={s.spinner} /></div>
  if (error) return (
    <div style={s.center}>
      <div style={{ ...s.card, maxWidth: 420, textAlign: 'center', gap: 12 }}>
        <AlertTriangle size={32} color="#dc2626" />
        <div style={{ fontWeight: 700, fontSize: 16 }}>{error}</div>
        {/* Audit codes are entered on the same screen as practice codes, so
            that is where "back" goes. Without it this page is a dead end. */}
        <a href="/practice" style={{ fontSize: 13, color: '#4f46e5', textDecoration: 'none' }}>
          ← Try another access code
        </a>
      </div>
    </div>
  )
  if (!session) return null

  if (view === 'submitted') return <SubmittedView outcome={outcome} name={session.auditor_name} token={token || ''} />

  if (exiting) return <SavedExitCard token={token || ''} what="finding you recorded" accent="#9333ea" onBack={() => setExiting(false)} />

  if (view === 'review') {
    const incomplete = session.charts.filter(
      c => !chartComplete(states[c.chart_id] || EMPTY_STATE(), sectionsFor(c), supportsQuery))
    return (
      <div style={s.reviewPage}>
        <button onClick={() => setView('working')} style={s.backBtn}>← Back to auditing</button>
        <div style={s.reviewTitle}>Review Before Submit</div>
        <div style={s.reviewSub}>
          {session.charts.length} chart{session.charts.length !== 1 ? 's' : ''} ·{' '}
          {session.charts.reduce((n, c) => n + (states[c.chart_id]?.findings.length || 0), 0)} finding(s) recorded
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 24 }}>
          {session.charts.map(c => {
            const st = states[c.chart_id] || EMPTY_STATE()
            const done = chartComplete(st, sectionsFor(c), supportsQuery)
            return (
              <PreSubmitRow key={c.chart_id} state={done ? 'complete' : chartTouched(st) ? 'partial' : 'empty'}
                number={c.chart_number} accent="#9333ea"
                detail={`${st.findings.length} finding${st.findings.length !== 1 ? 's' : ''}${st.query_flag ? ' · query raised' : ''}`}
                badges={st.flagged ? <Flag size={13} color="#d97706" /> : null}
                problem={done ? null : chartGaps(st, sectionsFor(c), supportsQuery)[0]}
                onOpen={() => { setActiveId(c.chart_id); setView('working') }} />
            )
          })}
        </div>
        {incomplete.length > 0 && (
          <div style={s.blockBox}>
            <AlertTriangle size={16} color="#dc2626" style={{ flexShrink: 0, marginTop: 1 }} />
            <div style={{ fontSize: 13, color: '#b91c1c', lineHeight: 1.5 }}>
              <strong>{incomplete.length} chart{incomplete.length !== 1 ? 's are' : ' is'} incomplete.</strong>{' '}
              Every section needs a verdict — saying a section has no changes is itself a finding,
              and the audit cannot be scored without it.
            </div>
          </div>
        )}
        <button
          onClick={submit}
          disabled={submitting || incomplete.length > 0}
          style={{ ...s.submitBtn, opacity: submitting || incomplete.length ? 0.5 : 1, cursor: incomplete.length ? 'not-allowed' : 'pointer' }}
        >
          <Send size={15} /> {submitting ? 'Submitting…' : 'Submit Audit'}
        </button>
        <div style={{ fontSize: 12, color: '#9ca3af', textAlign: 'center', marginTop: 10 }}>
          Submissions cannot be edited afterwards.
        </div>
      </div>
    )
  }

  return (
    <div style={s.shell}>
      {toast && <div style={s.toast}>{toast}</div>}

      <aside style={s.sidebar}>
        <div style={s.brand}>PracticeLab — Auditor</div>
        <div style={s.who}>
          {session.auditor_name}{session.emp_id ? ` (${session.emp_id})` : ''} · {session.specialty}
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2, marginTop: 16, marginLeft: -14, marginRight: -14 }}>
          {session.charts.map(c => {
            const st = states[c.chart_id] || EMPTY_STATE()
            const done = chartComplete(st, sectionsFor(c), supportsQuery)
            return (
              <ChartListItem key={c.chart_id} number={c.chart_number} sub={c.category}
                state={done ? 'complete' : chartTouched(st) ? 'partial' : 'empty'}
                count={st.findings.length} flagged={st.flagged}
                active={c.chart_id === activeId} accent="#9333ea" onClick={() => goToChart(c.chart_id)} />
            )
          })}
        </div>
        <div style={{ marginTop: 'auto', display: 'flex', flexDirection: 'column', gap: 8 }}>
          {/* Progress against the whole sitting, so an auditor can see how far
              in they are without counting icons. */}
          <SessionProgress noun="reviewed" accent="#9333ea" done={doneCount} total={session.charts.length}
            extra={`${findingCount} finding${findingCount !== 1 ? 's' : ''}`} />
          <button onClick={save} disabled={saving} style={s.saveBtn}>
            <Save size={14} /> {saving ? 'Saving…' : dirty ? 'Save progress •' : 'Save progress'}
          </button>
          <button onClick={async () => { if (dirty) await save(); setExiting(true) }}
            style={s.saveBtn}>
            Save &amp; exit
          </button>
          <button onClick={() => setView('review')} style={s.reviewBtn}>
            Review &amp; submit <ChevronRight size={14} />
          </button>
          {savedAt && <div style={{ fontSize: 11, color: '#9ca3af', textAlign: 'center' }}>Saved {savedAt}</div>}
        </div>
      </aside>

      <main style={s.main}>
        {activeChart && activeState && (
          <ChartPanel
            key={activeChart.chart_id}
            chart={activeChart}
            state={activeState}
            sections={sectionsFor(activeChart)}
            supportsQuery={supportsQuery}
            onChange={changes => patch(activeChart.chart_id, changes)}
          />
        )}
      </main>
    </div>
  )
}

// ── one chart ────────────────────────────────────────────────────────────────

function ChartPanel({ chart, state, sections, supportsQuery, onChange }: {
  chart: AuditChart
  state: ChartState
  sections: SectionSpec[]
  supportsQuery: boolean
  onChange: (c: Partial<ChartState>) => void
}) {
  const [copied, setCopied] = useState(false)

  function setVerdict(section: string, verdict: string) {
    const verdicts = { ...state.verdicts, [section]: verdict }
    // Clearing a section back to "no changes" drops its findings — otherwise a
    // finding survives invisibly under a verdict that contradicts it.
    const findings = verdict === NO_CHANGES
      ? state.findings.filter(f => f.section !== section)
      : state.findings
    onChange({ verdicts, findings })
  }

  function upsert(match: (f: Finding) => boolean, next: Finding | null) {
    const rest = state.findings.filter(f => !match(f))
    onChange({ findings: next ? [...rest, next] : rest })
  }

  const queryMissing = supportsQuery && state.query_flag && !state.query_text.trim()

  return (
    <div style={{ maxWidth: 940, margin: '0 auto', padding: '28px 24px 80px' }}>
      <div style={s.chartHead}>
        <div>
          <div style={s.chartNum}>{chart.chart_number}</div>
          <div style={s.chartMeta}>{chart.category}</div>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <button
            onClick={() => { navigator.clipboard.writeText(chart.chart_number); setCopied(true); setTimeout(() => setCopied(false), 1500) }}
            style={s.copyBtn}
          >
            {copied ? <Check size={13} /> : <Copy size={13} />} {copied ? 'Copied' : 'Copy number'}
          </button>
          {/* Optional, never scored (the user, 2026-11-19). */}
          <FlagButton flagged={state.flagged} onToggle={() => onChange({ flagged: !state.flagged })} />
        </div>
      </div>

      <div style={s.intro}>
        This chart has already been coded. Review each section against the record and
        say whether it needs changes.
      </div>

      {sections.map(spec => (
        <SectionBlock
          key={spec.key}
          spec={spec}
          chart={chart}
          state={state}
          onVerdict={v => setVerdict(spec.key, v)}
          onUpsert={upsert}
        />
      ))}

      {supportsQuery && (
        <div style={{ ...s.section, borderLeft: `4px solid ${NEUTRAL.accent}` }}>
          <div style={{ ...s.sectionHead, background: NEUTRAL.tint,
                        borderBottomColor: NEUTRAL.line }}>
            <span style={{ ...s.sectionName, color: NEUTRAL.accent }}>Physician Query</span>
          </div>
          <div style={{ padding: '14px 16px' }}>
            <div style={{ fontSize: 12, color: '#6b7280', marginBottom: 10 }}>
              Does this chart need a physician query before it can be coded as documented?
            </div>
            <Segmented
              value={state.query_flag}
              onChange={v => onChange({ query_flag: v })}
              options={[
                { value: false, label: 'No', tone: '#059669' },
                { value: true, label: 'Yes — needs a query', tone: '#d97706' },
              ]}
            />

            {state.query_flag && (
              <>
                <div style={{ ...s.hintBox, background: queryMissing ? '#fef2f2' : '#fffbeb', borderColor: queryMissing ? '#fecaca' : '#fde68a' }}>
                  <AlertTriangle size={14} color={queryMissing ? '#dc2626' : '#d97706'} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span style={{ fontSize: 12, color: queryMissing ? '#b91c1c' : '#92400e', lineHeight: 1.5 }}>
                    {queryMissing
                      ? <><strong>Your query is required.</strong> Write the question you would put to the physician — this chart cannot be submitted until you do.</>
                      : 'Your query will be reviewed by your trainer.'}
                  </span>
                </div>
                <textarea
                  style={{ ...s.textarea, ...(queryMissing ? { borderColor: '#dc2626', background: '#fffafa' } : {}) }}
                  placeholder="What is unclear, and what do you need clarified?"
                  value={state.query_text}
                  onChange={e => onChange({ query_text: e.target.value })}
                />
              </>
            )}
          </div>
        </div>
      )}

      <div style={{ ...s.section, borderLeft: `4px solid ${NEUTRAL.accent}` }}>
        <div style={{ ...s.sectionHead, background: NEUTRAL.tint,
                      borderBottomColor: NEUTRAL.line }}>
          <span style={{ ...s.sectionName, color: NEUTRAL.accent }}>Notes (Optional)</span>
        </div>
        <div style={{ padding: '14px 16px' }}>
          <textarea
            style={s.textarea}
            placeholder="Anything you want your trainer to know about this chart…"
            value={state.notes}
            onChange={e => onChange({ notes: e.target.value })}
          />
        </div>
      </div>
    </div>
  )
}

// ── one section ──────────────────────────────────────────────────────────────

function SectionBlock({ spec, chart, state, onVerdict, onUpsert }: {
  spec: SectionSpec
  chart: AuditChart
  state: ChartState
  onVerdict: (v: string) => void
  onUpsert: (match: (f: Finding) => boolean, next: Finding | null) => void
}) {
  const key = spec.key
  const open = state.verdicts[key] === NEEDS_CHANGES
  const isPdx = key === 'PDx'
  // MDM is single-valued like PDx — one COPA, one Data Review, one Risk — so
  // it has no line list. Without this it would render "no codes in this
  // section", which is true and useless.
  const isMdm = key === 'MDM'
  const rows = (isPdx || isMdm) ? [] : rowsFor(chart, key)
  const mine = state.findings.filter(f => f.section === key)
  const adds = mine.filter(f => f.action === 'Add')

  const deletedLines = new Set(mine.filter(f => f.action === 'Delete').map(f => f.line))
  function revisionOf(line: number | null, field: string) {
    return mine.find(f => f.action === 'Revise'
      && (f.line ?? null) === line
      && (f.field || 'code') === field)
  }

  function setRevision(line: number | null, field: string, claimValue: string, value: string) {
    const match = (f: Finding) => f.section === key && f.action === 'Revise'
      && (f.line ?? null) === line && (f.field || 'code') === field
    const changed = value.trim() && value.trim().toUpperCase() !== (claimValue || '').trim().toUpperCase()
    onUpsert(match, changed
      ? {
          section: key,
          action: 'Revise',
          field,
          ...(line === null ? {} : { line }),
          claim_value: claimValue,
          correct_value: value.trim(),
        }
      : null)
  }

  function toggleDelete(line: number, code: string) {
    const match = (f: Finding) => f.section === key && f.action === 'Delete' && f.line === line
    onUpsert(match, deletedLines.has(line)
      ? null
      : { section: key, action: 'Delete', line, claim_value: code })
  }

  function setAddField(index: number, field: string, value: string) {
    const existing = adds[index]
    const match = (f: Finding) => f === existing
    const next = { ...(existing || { section: key, action: 'Add' }) } as Finding
    if (field === 'code') next.correct_value = value
    else (next as any)[field] = value
    onUpsert(match, next)
  }

  function newAdd() {
    onUpsert(() => false, { section: key, action: 'Add', correct_value: '' })
  }

  function removeAdd(index: number) {
    const existing = adds[index]
    onUpsert((f: Finding) => f === existing, null)
  }

  function addComplete(f: Finding) {
    if (!(f.correct_value || '').trim()) return false
    if (spec.fields.includes('poa') && !String((f as any).poa || '').trim()) return false
    return true
  }

  function confirmAddField(index: number, field: string) {
    const pos = spec.fields.indexOf(field)
    const next = spec.fields[pos + 1]
    if (next) {
      const el = document.querySelector<HTMLElement>(
        `[data-add-field="${key}-${index}-${next}"]`
      )
      el?.focus()
      return
    }
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
  }

  const t = themeOf(key)
  // One lookup for the whole section rather than one per line. What a code
  // says is the difference between an auditor matching strings and an auditor
  // reading a claim.
  const describe = useCodeDescriptions(
    [...(isPdx ? [chart.claim.pdx_code || ''] : rows.map((r: any) => String(r.code || ''))),
     ...mine.map(f => String(f.correct_value || ''))],
    key)
  const codeCount = isPdx ? (chart.claim.pdx_code ? 1 : 0) : rows.length
  const tally = [
    { action: 'Add' as const, n: adds.length },
    { action: 'Revise' as const, n: mine.filter(f => f.action === 'Revise').length },
    { action: 'Delete' as const, n: deletedLines.size },
  ].filter(x => x.n > 0)

  return (
    <div style={{ ...s.section, borderLeft: `4px solid ${t.accent}` }}>
      <div style={{ ...s.sectionHead, background: t.tint, borderBottomColor: t.line }}>
        <div style={{ minWidth: 0 }}>
          {t.kind && <div style={{ ...s.eyebrow, color: t.accent }}>{t.kind}</div>}
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span style={{ ...s.sectionName, color: t.accent }}>
              {SECTION_LABEL[key] || key}
            </span>
            <span style={{ ...s.countPill, color: t.accent, borderColor: t.line }}>
              {codeCount} {codeCount === 1 ? 'code' : 'codes'}
            </span>
            {tally.map(x => (
              <span key={x.action} style={{
                ...s.actionChip,
                color: ACTION_COLOR[x.action],
                borderColor: ACTION_COLOR[x.action] + '55',
                background: ACTION_COLOR[x.action] + '12',
              }}>
                {x.n} {x.action}
              </span>
            ))}
          </div>
        </div>
        <div style={{ marginLeft: 'auto' }}>
          <Segmented
            value={state.verdicts[key]}
            onChange={onVerdict}
            options={[
              { value: NO_CHANGES, label: 'No changes', tone: '#059669' },
              { value: NEEDS_CHANGES, label: 'Needs changes', tone: '#d97706' },
            ]}
          />
        </div>
      </div>

      <div style={{ padding: '12px 16px' }}>
        {isMdm ? (
          <MdmRow chart={chart} spec={spec} open={open}
            revisionOf={revisionOf} setRevision={setRevision} />
        ) : isPdx ? (
          <PdxRow chart={chart} spec={spec} open={open}
            revisionOf={revisionOf} setRevision={setRevision} describe={describe} />
        ) : (
          <>
            {rows.length === 0 && (
              <div style={s.emptyRow}>No codes on this claim in this section.</div>
            )}
            {rows.map((row, i) => (
              <LineRow
                key={i}
                index={i}
                row={row}
                fields={spec.fields}
                open={open}
                deleted={deletedLines.has(i)}
                canDelete={spec.actions.includes('Delete')}
                revisionOf={revisionOf}
                setRevision={setRevision}
                onToggleDelete={() => toggleDelete(i, row.code || '')}
                section={key}
                describe={describe}
              />
            ))}
            {open && spec.actions.includes('Add') && (
              <div style={{ marginTop: 10 }}>
                {adds.map((f, i) => (
                  <div key={i} style={{
                    ...s.addRow,
                    background: ACTION_COLOR.Add + '0e',
                    boxShadow: `inset 3px 0 0 ${ACTION_COLOR.Add}`,
                  }}>
                    <span style={{ ...s.tagChip, color: ACTION_COLOR.Add,
                                   background: ACTION_COLOR.Add + '18' }}>
                      <Plus size={11} /> Missing
                    </span>
                    {spec.fields.map(field => (
                      <AddField
                        key={field}
                        field={field}
                        finding={f}
                        onChange={v => setAddField(i, field, v)}
                        onEnter={() => confirmAddField(i, field)}
                        fieldId={`${key}-${i}-${field}`}
                        autoFocus={field === 'code' && !f.correct_value}
                        required={field === 'code' || field === 'poa'}
                        section={key}
                        poaExempt={field === 'poa' ? describe(String(f.correct_value || ''))?.poa_exempt : null}
                      />
                    ))}
                    {addComplete(f) && (
                      <span style={{ ...s.tagChip, color: '#059669', background: '#dcfce7' }}>
                        <Check size={11} /> Added
                      </span>
                    )}
                    <button onClick={() => removeAdd(i)} style={s.iconBtn}><X size={13} /></button>
                    <CodeCaption describe={describe} section={key}
                      code={f.correct_value || ''} />
                  </div>
                ))}
                <button onClick={newAdd} style={{ ...s.addBtn, color: ACTION_COLOR.Add,
                                                  borderColor: ACTION_COLOR.Add + '55' }}>
                  <Plus size={13} /> Add a missing code
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

/**
 * The reasoning behind an E/M level, at the granularity an audit can judge.
 *
 * Three levels — problems addressed, data reviewed, risk — each single-valued
 * and each chosen from a fixed list. Not the twenty-six element ticks the
 * coder works through: an auditor disagrees with a JUDGEMENT, and re-ticking
 * every element behind it is a different job.
 *
 * The values come from the served form spec rather than a list in here, so the
 * vocabulary cannot drift away from the one the scorer compares against.
 */
function MdmRow({ chart, spec, open, revisionOf, setRevision }: {
  chart: AuditChart
  spec: SectionSpec
  open: boolean
  revisionOf: (line: number | null, field: string) => Finding | undefined
  setRevision: (line: number | null, field: string, claimValue: string, value: string) => void
}) {
  const mdm: Record<string, string> = (chart.claim as any).mdm || {}
  const values: Record<string, string[]> = (spec as any).field_values || {}
  const labels: Record<string, string> = (spec as any).field_labels || {}
  return (
    <div style={s.line}>
      {spec.fields.map(field => (
        <Field
          key={field}
          label={labels[field] || FIELD_LABEL[field] || field}
          value={mdm[field] || ''}
          open={open}
          revision={revisionOf(null, field)}
          section="MDM"
          field={field}
          options={values[field]}
          onChange={v => setRevision(null, field, mdm[field] || '', v)}
        />
      ))}
      {!open && <span style={s.lockedNote}>Reviewed as documented</span>}
    </div>
  )
}

function PdxRow({ chart, spec, open, revisionOf, setRevision, describe }: {
  chart: AuditChart
  spec: SectionSpec
  open: boolean
  describe?: (code: string) => CodeInfo | null
  revisionOf: (line: number | null, field: string) => Finding | undefined
  setRevision: (line: number | null, field: string, claimValue: string, value: string) => void
}) {
  const values: Record<string, string> = {
    code: chart.claim.pdx_code || '',
    poa: chart.claim.pdx_poa || '',
  }
  return (
    <div style={s.line}>
      {spec.fields.map(field => (
        <Field
          key={field}
          label={FIELD_LABEL[field] || field}
          value={values[field] || ''}
          open={open}
          revision={revisionOf(0, field)}
          section="PDx"
          field={field}
          options={field === 'poa' ? POA_VALUES : undefined}
          describe={describe}
          poaExempt={field === 'poa' && describe
            ? describe(revisionOf(0, 'code')?.correct_value || values.code)?.poa_exempt : null}
          onChange={v => setRevision(0, field, values[field] || '', v)}
        />
      ))}
      {!open && <span style={s.lockedNote}>Reviewed as coded</span>}
      <CodeCaption describe={describe} section="PDx"
        code={revisionOf(0, 'code')?.correct_value ?? values.code} />
    </div>
  )
}

function LineRow({ index, row, fields, open, deleted, canDelete, revisionOf, setRevision, onToggleDelete, section, describe }: {
  index: number
  section: string
  describe?: (code: string) => CodeInfo | null
  row: Record<string, unknown>
  fields: string[]
  open: boolean
  deleted: boolean
  canDelete: boolean
  revisionOf: (line: number, field: string) => Finding | undefined
  setRevision: (line: number, field: string, claimValue: string, value: string) => void
  onToggleDelete: () => void
}) {
  const [hover, setHover] = useState(false)
  const del = ACTION_COLOR.Delete
  const revised = fields.some(f => revisionOf(index, f))

  return (
    <div
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      style={{
        ...s.line,
        background: deleted ? del + '0e' : hover && open ? '#fafafa' : 'transparent',
        boxShadow: deleted ? `inset 3px 0 0 ${del}`
          : revised ? `inset 3px 0 0 ${ACTION_COLOR.Revise}` : 'none',
      }}
    >
      <span style={s.lineNo}>{index + 1}</span>
      {fields.map(field => (
        <Field
          key={field}
          label={FIELD_LABEL[field] || field}
          value={String(row[field] ?? '')}
          open={open && !deleted}
          strike={deleted}
          revision={revisionOf(index, field)}
          section={section}
          field={field}
          options={field === 'poa' ? POA_VALUES : undefined}
          describe={describe}
          // The code the line will carry: the auditor's revision when there is
          // one, so revising to an exempt code locks its POA at once.
          poaExempt={field === 'poa' && describe
            ? describe(revisionOf(index, 'code')?.correct_value || String(row.code ?? ''))?.poa_exempt : null}
          onChange={v => setRevision(index, field, String(row[field] ?? ''), v)}
        />
      ))}
      {deleted && <span style={{ ...s.tagChip, color: del, background: del + '18' }}>
        <Trash2 size={11} /> Remove from claim
      </span>}
      {open && canDelete && (
        <button
          onClick={onToggleDelete}
          title={deleted ? 'Keep this code' : 'This code should not be on the claim'}
          style={{
            ...s.rowAction, marginLeft: 'auto',
            opacity: deleted || hover ? 1 : 0.35,
            color: deleted ? del : '#6b7280',
            borderColor: deleted ? del + '55' : '#e5e7eb',
            background: deleted ? del + '12' : '#fff',
          }}
        >
          {deleted ? <><X size={12} /> Undo</> : <><Trash2 size={12} /> Delete</>}
        </button>
      )}
      <CodeCaption describe={describe} section={section}
        code={revisionOf(index, 'code')?.correct_value ?? String(row.code ?? '')} />
    </div>
  )
}

function AddField({ field, finding, onChange, onEnter, fieldId, autoFocus, required,
                   section, poaExempt }: {
  field: string
  finding: Finding
  onChange: (v: string) => void
  onEnter: () => void
  fieldId: string
  autoFocus?: boolean
  required?: boolean
  section: string
  poaExempt?: boolean | null
}) {
  const value = field === 'code'
    ? finding.correct_value || ''
    : String((finding as any)[field] ?? '')
  const missing = required && !value.trim()
  // Shape only. A code that does not look like its kind is pointed at, never
  // refused — the auditor may be right and this file may be out of date.
  const check = checkField(section, field, value)
  const width = field === 'code' ? 150 : field === 'units' ? 72 : 88
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
      <span style={s.fieldLabel}>{FIELD_LABEL[field] || field}{required ? ' *' : ''}</span>
      {field === 'poa' ? (
        poaExempt ? (
          <PoaSelect value={value} onChange={onChange} exempt
            options={POA_VALUES.map(v => ({ value: v, label: v }))}
            style={{ ...s.input, width: Math.max(width, 120), boxSizing: 'border-box' }} />
        ) : (
        <select
          style={{ ...s.input, width, borderColor: missing ? '#dc2626' : value ? ACTION_COLOR.Add + '66' : '#e5e7eb' }}
          value={value}
          onChange={e => onChange(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); onEnter() } }}
          data-add-field={fieldId}
        >
          <option value="">POA</option>
          {POA_VALUES.map(v => <option key={v} value={v}>{v}</option>)}
        </select>
        )
      ) : (
        field === 'code' ? (
          <CodeSuggest
            style={{ ...s.input, width, boxSizing: 'border-box',
                     borderColor: missing || !check.ok ? '#dc2626'
                       : value ? ACTION_COLOR.Add + '66' : '#e5e7eb' }}
            placeholder={FIELD_PLACEHOLDER[field] || FIELD_LABEL[field] || field}
            section={section}
            value={value}
            onChange={onChange}
            onEnter={onEnter}
            autoFocus={autoFocus}
          />
        ) : (
        <input
          style={{ ...s.input, width,
                   borderColor: missing || !check.ok ? '#dc2626'
                     : value ? ACTION_COLOR.Add + '66' : '#e5e7eb' }}
          placeholder={FIELD_PLACEHOLDER[field] || FIELD_LABEL[field] || field}
          value={value}
          onChange={e => onChange(e.target.value.toUpperCase())}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); onEnter() } }}
          data-add-field={fieldId}
          autoFocus={autoFocus}
        />
        )
      )}
      {!check.ok && <span style={s.formatHint}>{check.hint}</span>}
    </div>
  )
}

function Field({ label, value, open, revision, strike, onChange, section, field,
                describe, options, poaExempt }: {
  label: string
  value: string
  open: boolean
  revision?: Finding
  strike?: boolean
  section?: string
  field?: string
  onChange: (v: string) => void
  describe?: (code: string) => CodeInfo | null
  /** A fixed vocabulary. Present means a select, absent means a text box. */
  options?: string[]
  /** The line's code is on the CMS POA exempt list (POA field only). */
  poaExempt?: boolean | null
}) {
  // An exempt code's POA is E and nothing to audit — locked, so no auditor
  // spends a finding on it. Locked only while the claim already says E (or
  // nothing): a claim generated before this rule may carry a planted POA
  // error on an exempt code, and locking that would stop the auditor fixing
  // an error they are scored on. That case stays editable, with the reason.
  const shown = String(revision?.correct_value ?? value ?? '').toUpperCase()
  if (field === 'poa' && poaExempt && open && (shown === 'E' || shown === '')) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
        <span style={s.fieldLabel}>{label}</span>
        <div title="This code is on the CMS POA exempt list — POA is reported as exempt (E)."
          style={{ ...s.input, width: 150, boxSizing: 'border-box', background: '#f3f4f6',
                   color: '#6b7280', cursor: 'not-allowed', display: 'flex', alignItems: 'center', gap: 6 }}>
          <b style={{ color: '#374151' }}>E</b><span style={{ fontSize: 11 }}>POA exempt</span>
        </div>
      </div>
    )
  }
  const exemptHint = field === 'poa' && poaExempt && open
    ? <span style={{ fontSize: 10.5, color: '#b45309' }}>POA exempt — should be E</span> : null
  const changed = !!revision
  // Checked only once the auditor has typed a correction — the claim's own
  // value is whatever it is, and flagging the chart's existing codes would be
  // telling them where to look.
  const check = changed
    ? checkField(section || '', field || 'code', revision?.correct_value || '')
    : { ok: true } as ReturnType<typeof checkField>
  const boxStyle = {
    ...s.input,
    borderColor: !check.ok ? '#dc2626'
      : changed ? ACTION_COLOR.Revise : '#e5e7eb',
    background: changed ? ACTION_COLOR.Revise + '0e' : '#fff',
    boxShadow: changed ? `0 0 0 3px ${ACTION_COLOR.Revise}1f` : 'none',
    fontWeight: changed ? 700 : 400,
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
      <span style={s.fieldLabel}>{label}</span>
      {open ? (
        options && options.length ? (
          // Fixed vocabulary: chosen, never typed. A free-text box would
          // collect "Mod", "moderate" and "MODERATE" as three answers, and
          // none of them would match the key.
          <select
            style={{ ...boxStyle, width: 150, boxSizing: 'border-box',
                     textTransform: 'none', cursor: 'pointer' }}
            value={revision?.correct_value ?? value ?? ''}
            onChange={e => onChange(e.target.value)}
          >
            {/* The claim's own value is always selectable, so an auditor can
                undo a change without reloading. */}
            {!options.includes(value) && <option value={value}>{value || '—'}</option>}
            {options.map(o => <option key={o} value={o}>{o}</option>)}
          </select>
        ) : field === 'code' ? (
          <CodeSuggest
            style={{ ...boxStyle, width: 130, boxSizing: 'border-box' }}
            section={section}
            value={revision?.correct_value ?? value}
            onChange={onChange}
            placeholder={value || '—'}
          />
        ) : (
        <input
          style={{ ...boxStyle, width: label === 'Code' ? 130 : 82 }}
          value={revision?.correct_value ?? value}
          onChange={e => onChange(e.target.value.toUpperCase())}
          onKeyDown={e => {
            if (e.key === 'Enter') {
              e.preventDefault()
              if (e.currentTarget instanceof HTMLElement) e.currentTarget.blur()
            }
          }}
          placeholder={value || '—'}
        />
        )
      ) : (
        <code style={{ ...s.codeChip, textDecoration: strike ? 'line-through' : 'none',
                       color: strike ? '#9ca3af' : '#111' }}>
          {value || '—'}
        </code>
      )}
      {changed && <span style={s.wasNote}>was {value || '—'}</span>}
      {!check.ok && <span style={s.formatHint}>{check.hint}</span>}
      {exemptHint}
    </div>
  )
}

/**
 * What the code above actually says.
 *
 * Quiet on purpose — an auditor reads the claim, not this. It sits under the
 * box in small grey type and is absent when nothing is known, so a code the
 * app has never heard of simply has no caption rather than an apology. Only
 * the code field gets one; POA and units describe themselves.
 *
 * CPT lines stay bare: those descriptions are AMA-licensed and this app does
 * not carry them.
 */
function CodeCaption({ code, describe, section }: {
  code: string
  section?: string
  describe?: any
}) {
  if (!describe) return null
  const info = describe(code || '')
  // A seven-character PCS string that is not one of the combinations the CMS
  // tables define. Said only when the tables were actually loaded — otherwise
  // an absent description means nobody ran the ingest, not that the code is
  // wrong. Never blocks: the loaded edition may be older than the claim.
  if (!info && String(section || '').toUpperCase() === 'PCS'
      && describe.knownAbsent?.(code, 'ICD10PCS')) {
    return (
      <div style={s.notACode}>
        {code} is not a valid PCS combination
      </div>
    )
  }
  if (!info) return null
  // The long description, not the short one. The short form is an abbreviated
  // abbreviated field built for narrow print columns ("Ketorolac tromethamine inj") and
  // there is a whole row of space here.
  return <div style={s.codeCaption}>{info.description}</div>
}

/**
 * One control with two states rather than two independent pills.
 *
 * A verdict is a single choice, and two separate buttons let it look as though
 * neither has been given — which is exactly the state the submit gate cares
 * about. A segmented control shows the unanswered case as one empty track.
 */
function Segmented<T extends string | boolean>({ value, onChange, options }: {
  value: T | undefined
  onChange: (v: T) => void
  options: { value: T; label: string; tone: string }[]
}) {
  return (
    <div style={s.segment}>
      {options.map(o => {
        const on = value === o.value
        return (
          <button key={String(o.value)} onClick={() => onChange(o.value)}
            style={{
              ...s.segmentBtn,
              color: on ? '#fff' : '#6b7280',
              background: on ? o.tone : 'transparent',
              boxShadow: on ? '0 1px 3px rgba(0,0,0,0.16)' : 'none',
            }}>
            {on && <Check size={12} />}
            {o.label}
          </button>
        )
      })}
    </div>
  )
}

// ── after submission ─────────────────────────────────────────────────────────

function SubmittedView({ outcome, name, token }: {
  outcome: { summary: AuditSummary; results: AuditResultRow[]; show: boolean; passLine: number } | null
  name: string; token: string
}) {
  const summary = outcome?.summary
  const show = !!outcome?.show && (outcome.results.length > 0 || !!summary?.charts)
  const passLine = outcome?.passLine ?? 90
  return (
    <SubmittedCard title="Audit submitted" name={name} withheld={!show} maxWidth={760}>
      {summary?.charts ? (
        <div style={s.scoreRow}>
          {/* Analytics says "Score", never "Accuracy" (CLAUDE.md). The headline is
              the Audit Score the verdict is decided on; the three beside it are
              detection rates, each with its found/introduced basis. */}
          <Stat label="Audit Score" value={pct(summary.audit_score ?? summary.audit_accuracy)} big
            color={reviewScoreColor(summary.audit_score ?? summary.audit_accuracy, passLine)}
            sub={`pass mark ${passLine}%`} />
          {/* Only when the batch shows DPO to auditors; absent, not "NA". */}
          {'review_score' in summary && (
            <Stat label="Accuracy (DPO)" value={pct(summary.review_score)} sub="codes and POA judged correctly" />
          )}
          <Stat label="Add detection" value={pct(summary.add_accuracy)} sub={`${summary.add_found}/${summary.add_planted}`} />
          <Stat label="Revise detection" value={pct(summary.revise_accuracy)} sub={`${summary.revise_found}/${summary.revise_planted}`} />
          <Stat label="Delete detection" value={pct(summary.delete_accuracy)} sub={`${summary.delete_found}/${summary.delete_planted}`} />
        </div>
      ) : null}
      {summary?.verdict_withheld_reason && <div style={s.noteBox}>{summary.verdict_withheld_reason}</div>}
      {(outcome?.results.length || 0) > 0 && token && (
        <button onClick={() => downloadAuditSessionReviewByToken(token, name).catch(() => {})}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '7px 14px', background: '#fff',
                   color: '#9333ea', border: '1.5px solid #c084fc', borderRadius: 8, cursor: 'pointer', fontWeight: 700, fontSize: 13 }}>
          <Download size={14} /> Export to Excel
        </button>
      )}
      {(outcome?.results.length || 0) > 0 && (
        <div style={{ width: '100%', display: 'flex', flexDirection: 'column', gap: 8 }}>
          {outcome!.results.map(r => <AuditResultCard key={r.chart_id} r={r} passLine={passLine} />)}
        </div>
      )}
    </SubmittedCard>
  )
}

/**
 * One chart of the auditor's own results: the score, then each line that cost
 * them, with the right answer. Lines they got right are not listed — counting
 * them would print how many errors the chart carried (see _auditor_lines).
 */
function AuditResultCard({ r, passLine }: { r: AuditResultRow; passLine: number }) {
  const lines = r.lines || []
  const LABEL = {
    missed: { ...REVIEW_STATUS.missed, label: '✗ Missed' },
    detected_not_corrected: { ...REVIEW_STATUS.different, label: '≠ Corrected wrongly' },
    over_call: { ...REVIEW_STATUS.extra, label: '+ Not needed' },
  } as const
  return (
    <div style={{ border: '1px solid #e5e7eb', borderRadius: 10, overflow: 'hidden' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '9px 14px', background: '#f9fafb' }}>
        <span style={{ fontWeight: 700, fontSize: 14 }}>{r.chart_number}</span>
        <span style={{ fontWeight: 800, fontSize: 14, color: reviewScoreColor(r.audit_score ?? r.audit_accuracy, passLine) }}>{pct(r.audit_score ?? r.audit_accuracy)}</span>
        <span style={{ fontSize: 11, color: '#6b7280' }}>Audit Score</span>
        {r.review_score != null && (
          <span style={{ fontSize: 12, color: '#6b7280', marginLeft: 8 }}>
            Accuracy (DPO) <strong style={{ color: '#374151' }}>{r.review_score}%</strong>
            <span style={{ color: '#9ca3af' }}> ({r.review_correct}/{r.review_total})</span>
          </span>
        )}
        {r.query_correct === false && (
          <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 6, color: REVIEW_STATUS.missed.color, background: REVIEW_STATUS.missed.bg }}>Query decision wrong</span>
        )}
        {!r.review && !lines.length && r.query_correct !== false && (
          <span style={{ fontSize: 12, color: '#6b7280', marginLeft: 'auto' }}>Nothing to correct</span>
        )}
      </div>
      {/* The coder's review, line for line (2026-12): every claim line,
          errors open, correct lines folded, code descriptions — built
          server-side by services/audit_review.py. The older error-only list
          stays as a fallback for a result with no review. */}
      {r.review ? (
        <div style={{ padding: '4px 14px 12px' }}>
          <TypedNotes query={(r as any).query_flag ? (r as any).query_text : ''} notes={(r as any).auditor_notes} />
          <SubmissionReview review={r.review as any} columns={{ key: 'Should read', coded: 'You left it as' }} />
        </div>
      ) : lines.map((l, i) => {
        const st = LABEL[l.outcome]
        const where = `${l.section || ''}${l.field && l.field !== 'code' ? ` ${l.field}` : ''}${typeof l.line === 'number' && l.action !== 'Add' ? ` line ${l.line + 1}` : ''}`
        const what = l.outcome === 'over_call'
          ? (l.claim_value
              ? <>you changed <code>{l.claim_value}</code>{l.correct_value ? <> to <code>{l.correct_value}</code></> : null}; it was right as coded</>
              : <>you changed it{l.correct_value ? <> to <code>{l.correct_value}</code></> : null}; it was right as coded</>)
          : l.action === 'Add' ? <>should have added <code>{l.correct_value}</code></>
          : l.action === 'Delete' ? <>should have deleted <code>{l.claim_value}</code></>
          : <><code>{l.claim_value}</code> should be <code>{l.correct_value}</code>{l.pcs_character ? ` (${l.pcs_character})` : ''}</>
        return (
          <div key={i} style={{ display: 'flex', gap: 10, alignItems: 'baseline', padding: '7px 14px', borderTop: '1px solid #f3f4f6', fontSize: 12.5 }}>
            <span style={{ fontSize: 11, fontWeight: 700, borderRadius: 6, padding: '2px 8px', color: st.color, background: st.bg, whiteSpace: 'nowrap' }}>{st.label}</span>
            <span style={{ fontWeight: 600, color: '#374151', whiteSpace: 'nowrap' }}>{where}</span>
            <span style={{ color: '#374151' }}>
              {what}
              {l.outcome === 'detected_not_corrected' && l.auditor_value ? <> — you entered <code>{l.auditor_value}</code></> : null}
            </span>
          </div>
        )
      })}
    </div>
  )
}

function pct(v: number | null | undefined) {
  return v === null || v === undefined ? 'NA' : `${v}%`
}

function Stat({ label, value, sub, big, color }: { label: string; value: string; sub?: string; big?: boolean; color?: string }) {
  return (
    <div style={{ textAlign: 'center', minWidth: 92 }}>
      <div style={{ fontSize: big ? 30 : 20, fontWeight: 800, color: value === 'NA' ? '#9ca3af' : (color || '#111') }}>{value}</div>
      <div style={{ fontSize: 11, color: '#6b7280', fontWeight: 600 }}>{label}</div>
      {sub && <div style={{ fontSize: 10, color: '#9ca3af' }}>{sub}</div>}
    </div>
  )
}

const SECTION_LABEL: Record<string, string> = {
  PDx: 'Principal Diagnosis',
  SDx: 'Secondary Diagnoses',
  PCS: 'Procedures (ICD-10-PCS)',
  CPT: 'Procedures (CPT)',
}

/**
 * Colour carries the code CATEGORY, not the chart's condition.
 *
 * Diagnoses are indigo, procedures teal, so the two procedure sections read as
 * siblings and a coder scanning the page can tell what kind of code they are
 * looking at before reading the heading. This is safe against the blind-chart
 * rule that governs this screen: the hue is fixed per section, so a clean chart
 * and one carrying errors are still drawn identically.
 *
 * Action colour is separate and comes from ISSUE_COLORS, the same palette the
 * trainer screens use — Add red, Revise purple, Delete amber — so a finding
 * means the same thing wherever it is seen.
 */
type Theme = { accent: string; tint: string; line: string; kind: string }

const NEUTRAL: Theme = { accent: '#4b5563', tint: '#fafafa', line: '#e5e7eb', kind: '' }

const SECTION_THEME: Record<string, Theme> = {
  PDx: { accent: '#4338ca', tint: '#eef2ff', line: '#c7d2fe', kind: 'Diagnosis' },
  SDx: { accent: '#5b21b6', tint: '#f5f3ff', line: '#ddd6fe', kind: 'Diagnosis' },
  PCS: { accent: '#0f766e', tint: '#f0fdfa', line: '#99f6e4', kind: 'Procedure' },
  CPT: { accent: '#0e7490', tint: '#ecfeff', line: '#a5f3fc', kind: 'Procedure' },
}

const themeOf = (key: string): Theme => SECTION_THEME[key] || NEUTRAL

const ACTION_COLOR = {
  Add: ISSUE_COLORS.Missed,
  Revise: ISSUE_COLORS.Wrong_Code,
  Delete: ISSUE_COLORS.Over_coded,
} as const

const FIELD_LABEL: Record<string, string> = {
  code: 'Code', poa: 'POA', ccmcc: 'CC/MCC', modifier: 'Modifier', units: 'Units',
  copa: 'COPA', dr: 'Data reviewed', risk: 'Risk',
}

const FIELD_PLACEHOLDER: Record<string, string> = {
  code: 'Missing code',
  modifier: 'Modifier',
  units: 'Units',
}

const POA_VALUES = ['Y', 'N', 'U', 'W', 'E']

const s: Record<string, React.CSSProperties> = {
  shell: { fontFamily: 'system-ui, sans-serif', display: 'flex', minHeight: '100vh', background: '#f9fafb' },
  // Pinned to the window, as the coder's chart list is: on a long chart the
  // progress and the Save / Review buttons otherwise scroll far out of sight.
  sidebar: { width: 236, flexShrink: 0, borderRight: '1px solid #e5e7eb', background: '#f3f4f6', padding: '20px 14px', display: 'flex', flexDirection: 'column', position: 'sticky', top: 0, height: '100vh', overflowY: 'auto', boxSizing: 'border-box' },
  brand: { fontSize: 13, fontWeight: 800, color: '#9333ea' },
  who: { fontSize: 11, color: '#6b7280', marginTop: 2 },
  chartTab: { display: 'flex', alignItems: 'center', gap: 8, padding: '9px 11px', border: 'none', borderRadius: 8, cursor: 'pointer', textAlign: 'left', width: '100%' },
  main: { flex: 1, overflowY: 'auto' },
  chartHead: { display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: 6 },
  chartNum: { fontSize: 22, fontWeight: 800 },
  chartMeta: { fontSize: 13, color: '#6b7280' },
  copyBtn: { display: 'flex', alignItems: 'center', gap: 6, padding: '6px 12px', fontSize: 12, fontWeight: 600, border: '1px solid #e5e7eb', borderRadius: 8, background: '#fff', cursor: 'pointer', color: '#4b5563' },
  intro: { fontSize: 13, color: '#6b7280', marginBottom: 20, lineHeight: 1.6 },
  section: { border: '1px solid #e5e7eb', borderRadius: 14, background: '#fff', marginBottom: 16, overflow: 'hidden', boxShadow: '0 1px 2px rgba(16,24,40,0.04), 0 1px 3px rgba(16,24,40,0.06)' },
  sectionHead: { display: 'flex', alignItems: 'center', gap: 12, padding: '11px 16px', borderBottom: '1px solid', flexWrap: 'wrap' },
  sectionName: { fontSize: 14.5, fontWeight: 750, letterSpacing: -0.2 },
  // TOP-aligned, not bottom. Every column starts with a label of the same
  // height, so the inputs line up — and anything a column grows underneath
  // it (the "was …" note on a revision, a format hint) hangs below without
  // dragging its neighbours down. Bottom alignment made a revised code push
  // its own POA box out of line.
  line: { display: 'flex', alignItems: 'flex-start', gap: 12, padding: '9px 10px', borderBottom: '1px solid #f3f4f6', flexWrap: 'wrap', borderRadius: 8, transition: 'background 120ms ease' },
  // Sits level with the inputs rather than the labels.
  lineNo: { fontSize: 11, color: '#9ca3af', width: 16, paddingTop: 20 },
  fieldLabel: { fontSize: 10, color: '#9ca3af', fontWeight: 700, letterSpacing: 0.3, textTransform: 'uppercase' },
  codeChip: { fontFamily: 'ui-monospace, monospace', fontSize: 13, padding: '6px 10px', background: '#f9fafb', borderRadius: 6, display: 'inline-block', minWidth: 60 },
  input: { fontFamily: 'ui-monospace, monospace', fontSize: 13, padding: '6px 9px', border: '1px solid #e5e7eb', borderRadius: 6, outline: 'none', textTransform: 'uppercase' },
  formatHint: { fontSize: 10, color: '#dc2626', fontWeight: 600, maxWidth: 190, lineHeight: 1.3 },
  wasNote: { fontSize: 10, color: '#7c3aed', fontWeight: 600 },
  // Narrow enough that a long description wraps rather than widening the row,
  // and light enough that the code stays the thing being read.
  // Its own line, and given an edge so it reads as one object rather than
  // text that drifted loose under the row. Slate on a tinted ground: enough
  // contrast to be read at a glance, not enough to compete with the codes,
  // which are what the auditor is actually working on.
  notACode: {
    flexBasis: '100%', fontSize: 11, lineHeight: 1.4, color: '#b45309',
    marginTop: 6, marginLeft: 16, padding: '4px 9px',
    background: '#fffbeb', border: '1px solid #fde68a',
    borderLeft: '3px solid #f59e0b', borderRadius: 6,
  } as const,
  codeCaption: {
    flexBasis: '100%', fontSize: 11, lineHeight: 1.4, color: '#334155',
    marginTop: 6, marginLeft: 16, padding: '4px 9px',
    background: '#f8fafc', border: '1px solid #e2e8f0',
    borderLeft: '3px solid #cbd5e1', borderRadius: 6,
    whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
  } as const,
  eyebrow: { fontSize: 9.5, fontWeight: 800, letterSpacing: 0.9, textTransform: 'uppercase', marginBottom: 3, opacity: 0.75 },
  countPill: { fontSize: 10.5, fontWeight: 700, padding: '2px 8px', borderRadius: 999, border: '1px solid', background: '#fff' },
  actionChip: { display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 10.5, fontWeight: 800, padding: '2px 8px', borderRadius: 999, border: '1px solid' },
  tagChip: { display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 10, fontWeight: 800, padding: '3px 8px', borderRadius: 999, marginTop: 17 },
  rowAction: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, fontWeight: 700, padding: '5px 10px', borderRadius: 8, border: '1px solid', cursor: 'pointer', transition: 'opacity 120ms ease', marginTop: 15 },
  segment: { display: 'inline-flex', gap: 3, padding: 3, background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10 },
  segmentBtn: { display: 'inline-flex', alignItems: 'center', gap: 5, padding: '6px 12px', fontSize: 12, fontWeight: 700, border: 'none', borderRadius: 8, cursor: 'pointer', transition: 'all 130ms ease' },
  lockedNote: { fontSize: 12, color: '#9ca3af', marginLeft: 'auto', marginTop: 18 },
  emptyRow: { fontSize: 12.5, color: '#9ca3af', padding: '6px 0' },
  addRow: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6, padding: '8px 10px', borderRadius: 8 },
  addBtn: { display: 'flex', alignItems: 'center', gap: 6, padding: '7px 13px', fontSize: 12, fontWeight: 700, border: '1px dashed', borderRadius: 9, background: '#fff', cursor: 'pointer' },
  iconBtn: { border: 'none', background: 'none', cursor: 'pointer', color: '#9ca3af', padding: 4, display: 'flex' },
  textarea: { width: '100%', boxSizing: 'border-box', height: 74, resize: 'vertical', fontFamily: 'system-ui, sans-serif', fontSize: 13, padding: '9px 11px', border: '1px solid #e5e7eb', borderRadius: 8, marginTop: 10 },
  hintBox: { display: 'flex', gap: 8, alignItems: 'flex-start', marginTop: 10, padding: '10px 12px', borderRadius: 8, border: '1px solid' },
  saveBtn: { display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 7, padding: '9px 14px', border: '1px solid #e5e7eb', borderRadius: 8, background: '#fff', cursor: 'pointer', fontSize: 13, fontWeight: 600, color: '#374151' },
  reviewBtn: { display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6, padding: '10px 14px', border: 'none', borderRadius: 8, background: 'linear-gradient(135deg, #be185d, #9333ea)', color: '#fff', cursor: 'pointer', fontSize: 13, fontWeight: 700 },
  center: { minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#f9fafb', fontFamily: 'system-ui, sans-serif', padding: 20 },
  card: { background: '#fff', borderRadius: 16, padding: '32px 30px', display: 'flex', flexDirection: 'column', alignItems: 'center', boxShadow: '0 8px 32px rgba(0,0,0,0.08)', width: '100%' },
  spinner: { width: 30, height: 30, border: '3px solid #e5e7eb', borderTopColor: '#9333ea', borderRadius: '50%', animation: 'spin 0.8s linear infinite' },
  toast: { position: 'fixed', top: 18, left: '50%', transform: 'translateX(-50%)', background: '#111', color: '#fff', padding: '10px 18px', borderRadius: 10, fontSize: 13, fontWeight: 600, zIndex: 50 },
  reviewPage: { fontFamily: 'system-ui, sans-serif', maxWidth: 720, margin: '0 auto', padding: '32px 20px' },
  reviewTitle: { fontSize: 22, fontWeight: 800, marginTop: 20 },
  reviewSub: { fontSize: 14, color: '#6b7280', marginBottom: 20 },
  reviewRow: { display: 'flex', alignItems: 'center', gap: 12, padding: '12px 16px', border: '1px solid', borderRadius: 10 },
  backBtn: { border: 'none', background: 'none', color: '#6b7280', fontSize: 13, cursor: 'pointer', padding: 0 },
  linkBtn: { fontSize: 12, color: '#9333ea', background: 'none', border: 'none', cursor: 'pointer', fontWeight: 600 },
  blockBox: { display: 'flex', gap: 8, alignItems: 'flex-start', marginBottom: 12, padding: '12px 14px', borderRadius: 10, background: '#fef2f2', border: '1px solid #fecaca' },
  submitBtn: { display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8, width: '100%', padding: '13px', border: 'none', borderRadius: 10, background: 'linear-gradient(135deg, #be185d, #9333ea)', color: '#fff', fontSize: 15, fontWeight: 700, cursor: 'pointer' },
  scoreRow: { display: 'flex', gap: 22, alignItems: 'flex-end', flexWrap: 'wrap', justifyContent: 'center' },
  noteBox: { fontSize: 12, color: '#92400e', background: '#fffbeb', border: '1px solid #fde68a', borderRadius: 8, padding: '8px 12px', textAlign: 'center' },
  resultRow: { display: 'flex', alignItems: 'center', gap: 12, padding: '10px 14px', border: '1px solid #e5e7eb', borderRadius: 8 },
}
