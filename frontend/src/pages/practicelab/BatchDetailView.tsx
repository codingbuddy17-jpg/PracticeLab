import { useState, useEffect, useCallback } from 'react'
import { GradingFeedback } from '../../components/GradingFeedback'
import { DpoStrip, SubmissionReview, ReviewExportButton, ReviewHeader, describeFromReview } from '../../components/SubmissionReview'
import { Loader, Download, BarChart2, Search, CheckSquare, Square, CheckCircle, Circle, AlertCircle, ChevronDown, ChevronRight, Key, Copy, Eye, Unlock, RefreshCw } from 'lucide-react'
import toast from 'react-hot-toast'
import RandomisationStatsCard from '../../components/RandomisationStatsCard'
import { CoderPicker } from '../../components/CoderPicker'
import {
  getBatch, closeBatch, reopenBatch, addBatchNote,
  downloadBatchResultsExcel,
  getBatchInsights, runAllocation, searchChartsForBatch, getCategories,
  addCodersToBatch, gradeEDChart, getEDGrades, EDRubricPayload,
  downloadSessionCoderReportPdf,
} from '../../api'
import api from '../../api/client'
import { SPECIALTY_COLORS } from '../../theme'
import { trainerName } from './shared'
import { SessionActivity } from '../../components/SessionActivity'
import { JoinPanel } from '../../components/JoinPanel'
import { ReleaseResults, type ReleaseState } from '../../components/ReleaseResults'
import { InsightsPanel } from './InsightsPanel'
import styles from './styles'
import { vocab } from './directVocab'

const IS_ED = (specialty: string) => specialty === 'Edits' || specialty === 'Denials'

const RATIONALE_LABELS: Record<string, string> = {
  acceptable: 'Acceptable (5%)',
  needs_improvement: 'Needs Improvement (2.5%)',
  not_acceptable: 'Not Acceptable (0%)',
}

function EDGradingPanel({ batch, onGraded }: { batch: any; onGraded: () => void }) {
  const assignments: Array<{ coder_name: string; chart_id: number; chart_number: string }> =
    (batch.allocation_cycles || []).flatMap((c: any) =>
      (c.assignments || []).map((a: any) => ({
        coder_name: a.coder_name,
        chart_id: a.chart_id,
        chart_number: a.chart_number,
      }))
    )

  const coders: string[] = Array.from(new Set(assignments.map(a => a.coder_name)))
  const [selectedCoder, setSelectedCoder] = useState(coders[0] || '')
  const [existingGrades, setExistingGrades] = useState<Record<string, any>>({})
  const [forms, setForms] = useState<Record<string, any>>({})
  const [submitting, setSubmitting] = useState<string | null>(null)
  const [expandedNote, setExpandedNote] = useState<string | null>(null)

  const coderAssignments = assignments.filter(a => a.coder_name === selectedCoder)

  useEffect(() => {
    getEDGrades(batch.id).then(grades => {
      const map: Record<string, any> = {}
      grades.forEach(g => { map[`${g.coder_name}__${g.chart_id}`] = g })
      setExistingGrades(map)
    }).catch(() => {})
  }, [batch.id])

  function getForm(chartId: number) {
    const key = `${selectedCoder}__${chartId}`
    if (forms[key]) return forms[key]
    const existing = existingGrades[key]?.rubric
    return {
      review_pass: existing?.review_pass ?? false,
      research_coding_pass: existing?.research_coding_pass ?? false,
      research_payer_pass: existing?.research_payer_pass ?? false,
      research_nuances_pass: existing?.research_nuances_pass ?? false,
      resolution_pass: existing?.resolution_pass ?? false,
      rationale_tier: existing?.rationale_tier ?? 'not_acceptable',
      trainer_note: existing?.trainer_note ?? '',
    }
  }

  function setForm(chartId: number, patch: any) {
    const key = `${selectedCoder}__${chartId}`
    setForms(prev => ({ ...prev, [key]: { ...getForm(chartId), ...patch } }))
  }

  async function handleSubmit(chartId: number, regrade = false) {
    const key = `${selectedCoder}__${chartId}`
    const form = getForm(chartId)
    setSubmitting(key)
    try {
      const payload: EDRubricPayload = {
        coder_name: selectedCoder,
        chart_id: chartId,
        ...form,
        graded_by: trainerName(),
        regrade,
      }
      const res = await gradeEDChart(batch.id, payload)
      if (res.needs_confirmation) {
        if (window.confirm(`This chart already has a score of ${res.existing_score}. Re-grade and overwrite?`)) {
          await handleSubmit(chartId, true)
        }
        return
      }
      toast.success(`Graded: ${res.total_score}% — ${res.pass_fail}`)
      const updated = await getEDGrades(batch.id)
      const map: Record<string, any> = {}
      updated.forEach(g => { map[`${g.coder_name}__${g.chart_id}`] = g })
      setExistingGrades(map)
      setForms(prev => { const n = { ...prev }; delete n[key]; return n })
      onGraded()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to save grade')
    } finally {
      setSubmitting(null)
    }
  }

  if (assignments.length === 0) {
    return (
      <div style={{ fontSize: 13, color: '#6b7280', padding: '14px 16px', background: '#f8fafc', borderRadius: 8, border: '1px dashed #e5e7eb' }}>
        No charts assigned yet — run an allocation cycle first.
      </div>
    )
  }

  return (
    <div>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' as const, marginBottom: 14 }}>
        {coders.map(c => (
          <button key={c} onClick={() => setSelectedCoder(c)}
            style={{ padding: '5px 14px', borderRadius: 20, fontSize: 13, fontWeight: 600, cursor: 'pointer', border: '1.5px solid',
              background: selectedCoder === c ? '#eff6ff' : '#f9fafb',
              color: selectedCoder === c ? '#1d4ed8' : '#374151',
              borderColor: selectedCoder === c ? '#93c5fd' : '#e5e7eb' }}>
            {c}
          </button>
        ))}
      </div>

      <div style={{ display: 'flex', flexDirection: 'column' as const, gap: 12 }}>
        {coderAssignments.map(({ chart_id, chart_number }) => {
          const key = `${selectedCoder}__${chart_id}`
          const form = getForm(chart_id)
          const existing = existingGrades[key]
          const isGraded = !!existing
          const isBusy = submitting === key
          const noteKey = `${key}__note`

          return (
            <div key={chart_id} style={{ border: `1.5px solid ${isGraded ? '#bbf7d0' : '#e5e7eb'}`, borderRadius: 10, padding: 14, background: isGraded ? '#f0fdf4' : '#fff' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
                <span style={{ fontWeight: 700, fontSize: 14 }}>Chart {chart_number}</span>
                {isGraded && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ fontSize: 12, fontWeight: 700, color: existing.pass_fail === 'PASS' ? '#16a34a' : '#dc2626' }}>
                      {existing.total_score}% — {existing.pass_fail}
                    </span>
                    {existing.rubric?.trainer_note && (
                      <button onClick={() => setExpandedNote(expandedNote === noteKey ? null : noteKey)}
                        style={{ fontSize: 11, padding: '2px 8px', borderRadius: 12, border: '1px solid #93c5fd', background: '#eff6ff', color: '#1d4ed8', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 3 }}>
                        {expandedNote === noteKey ? <ChevronDown size={11} /> : <ChevronRight size={11} />} Trainer Note
                      </button>
                    )}
                  </div>
                )}
              </div>

              {isGraded && expandedNote === noteKey && existing.rubric?.trainer_note && (
                <div style={{ background: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: 6, padding: '8px 12px', fontSize: 12, color: '#1e40af', marginBottom: 10 }}>
                  {existing.rubric.trainer_note}
                </div>
              )}

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px 20px', marginBottom: 10 }}>
                {[
                  ['review_pass', 'Review (30%) — EOB, letters, records reviewed'],
                  ['research_coding_pass', 'Research: Coding Accuracy (10%)'],
                  ['research_payer_pass', 'Research: Payer Policies (10%)'],
                  ['research_nuances_pass', 'Research: Client/Claim Nuances (10%)'],
                  ['resolution_pass', 'Resolution (35%)'],
                ].map(([field, label]) => (
                  <label key={field} style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12, cursor: 'pointer', userSelect: 'none' as const }}>
                    <input type="checkbox" checked={!!(form as any)[field]}
                      onChange={e => setForm(chart_id, { [field]: e.target.checked })} />
                    {label}
                  </label>
                ))}
                <div style={{ display: 'flex', flexDirection: 'column' as const, gap: 4 }}>
                  <span style={{ fontSize: 12, fontWeight: 600, color: '#374151' }}>Rationale Writing (5%)</span>
                  <select value={form.rationale_tier} onChange={e => setForm(chart_id, { rationale_tier: e.target.value })}
                    style={{ ...styles.select, fontSize: 12, padding: '4px 8px' }}>
                    {Object.entries(RATIONALE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                </div>
              </div>

              <div style={{ marginBottom: 10 }}>
                <label style={{ fontSize: 12, fontWeight: 600, color: '#374151', display: 'block', marginBottom: 4 }}>
                  Trainer Note <span style={{ fontWeight: 400, color: '#9ca3af' }}>(optional — visible to coder)</span>
                </label>
                <textarea value={form.trainer_note} onChange={e => setForm(chart_id, { trainer_note: e.target.value })}
                  rows={2} placeholder="Feedback for the coder on this case..."
                  style={{ ...styles.input, width: '100%', resize: 'vertical' as const, fontSize: 12, margin: 0 }} />
              </div>

              <button disabled={isBusy} onClick={() => handleSubmit(chart_id)}
                style={{ ...(isBusy ? { ...styles.primaryBtn, opacity: 0.6 } : styles.primaryBtn), fontSize: 12, padding: '6px 14px' }}>
                {isBusy ? <><Loader size={12} /> Saving…</> : isGraded ? 'Update Grade' : 'Save Grade'}
              </button>
            </div>
          )
        })}
      </div>
    </div>
  )
}

function AllocationPanel({ batch, onDone }: { batch: any; onDone: () => void }) {
  const isDirect = !!batch.is_direct_assignment
  const V = vocab(isDirect)
  const allCoderNames: string[] = (batch.coders || []).map((c: any) => c.coder_name)
  const [form, setForm] = useState({
    charts_per_coder: batch.charts_per_coder,
    notes: '',
    assignMode: (isDirect ? 'manual' : 'random') as 'random' | 'manual',
    // On by default: a cycle with charts and no codes is inert, and issuing
    // them was a separate trip to a separate panel. Off is still available for
    // a trainer preparing a cycle now and releasing it later.
    generate_codes: true,
    show_results: false,
  })
  const [includedCoders, setIncludedCoders] = useState<Set<string>>(new Set(allCoderNames))

  const toggleCoder = (name: string) =>
    setIncludedCoders(prev => { const n = new Set(prev); n.has(name) ? n.delete(name) : n.add(name); return n })
  const [chartSearch, setChartSearch] = useState('')
  const [chartCatFilter, setChartCatFilter] = useState('')
  const [knownCategories, setKnownCategories] = useState<string[]>([])

  useEffect(() => { getCategories(batch.specialty).then(setKnownCategories).catch(() => {}) }, [])
  const [chartDiffFilter, setChartDiffFilter] = useState('')
  const [chartSearchResults, setChartSearchResults] = useState<any[]>([])
  const [selectedChartIds, setSelectedChartIds] = useState<Set<number>>(new Set())
  const [searchingCharts, setSearchingCharts] = useState(false)
  const [running, setRunning] = useState(false)

  const runChartSearch = async () => {
    setSearchingCharts(true)
    try {
      const res = await searchChartsForBatch(batch.specialty, chartSearch || undefined, chartCatFilter || undefined, chartDiffFilter || undefined)
      setChartSearchResults(res)
    } catch { toast.error('Chart search failed') }
    finally { setSearchingCharts(false) }
  }

  // Direct mode opens on the picker, so the charts have to already be there.
  // Without this the trainer meets an empty list and has to work out that a
  // search is what fills it — a control sitting inside the region its own
  // value would populate.
  useEffect(() => { if (isDirect) runChartSearch() }, [])

  const toggleChart = (id: number) => {
    setSelectedChartIds(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }

  const handleRun = async () => {
    if (form.assignMode === 'manual' && selectedChartIds.size === 0) return toast.error('Select at least one chart')
    setRunning(true)
    const tid = toast.loading('Running allocation…')
    try {
      const excludedCoders = allCoderNames.filter(n => !includedCoders.has(n))
      const res = await runAllocation(batch.id, {
        charts_per_coder: form.charts_per_coder,
        manual_chart_ids: form.assignMode === 'manual' ? Array.from(selectedChartIds) : [],
        run_by: trainerName(),
        notes: form.notes || undefined,
        exclude_coders: excludedCoders,
      })
      toast.dismiss(tid)
      const assignedCount = Object.values(res.assigned).reduce((a: number, b: any) => a + b, 0)

      // Assigning charts without issuing codes leaves a cycle nobody can act
      // on, so the two are one act by default. Kept as a separate call rather
      // than folded into the allocation endpoint: if this half fails, the
      // allocation still stands and the codes panel can finish the job.
      let codeNote = ''
      if (form.generate_codes) {
        try {
          const gen = await api.post('/practicelab/practice-sessions/generate-tokens', {
            batch_id: batch.id,
            cycle_id: res.cycle_id,
            show_results_to_coder: form.show_results,
          })
          codeNote = ` · ${gen.data.tokens.length} access code${gen.data.tokens.length !== 1 ? 's' : ''} issued`
        } catch (err: any) {
          toast(`Charts assigned, but access codes were not issued: ${err?.response?.data?.detail || 'unknown error'}. Use Create Access Codes below.`,
            { icon: '⚠️', duration: 9000 })
        }
      }
      toast.success(`Cycle ${res.cycle_number} complete — ${assignedCount} charts assigned${codeNote}`)
      if (res.warnings.length) res.warnings.forEach((w: string) => toast(w, { icon: '⚠️', duration: 6000 }))
      onDone()
    } catch (err: any) {
      toast.dismiss(tid)
      toast.error(err?.response?.data?.detail || 'Allocation failed')
    } finally { setRunning(false) }
  }

  const nextCycle = (batch.allocation_cycles?.length || 0) + 1

  return (
    <div style={styles.allocationPanel}>
      <div style={{ fontWeight: 700, fontSize: 14, color: '#0f766e', marginBottom: 12 }}>
        Run Allocation — Cycle {nextCycle}
      </div>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' as const, alignItems: 'flex-end', marginBottom: 12 }}>
        {form.assignMode === 'random' && (
          <div style={styles.formGroup}>
            <label style={styles.label}>Charts per Coder</label>
            <input type="number" min={1} max={20} style={{ ...styles.input, width: 80 }}
              value={form.charts_per_coder}
              onChange={e => setForm(f => ({ ...f, charts_per_coder: parseInt(e.target.value) || 1 }))} />
          </div>
        )}
        {form.assignMode === 'manual' && (
          <div style={styles.formGroup}>
            <label style={styles.label}>Max Charts per Coder</label>
            <input type="number" min={1} max={50} style={{ ...styles.input, width: 80 }}
              value={form.charts_per_coder}
              onChange={e => setForm(f => ({ ...f, charts_per_coder: parseInt(e.target.value) || 1 }))} />
          </div>
        )}
        <div style={styles.formGroup}>
          <label style={styles.label}>Assignment</label>
          <div style={styles.modeToggle}>
            {isDirect ? <>
              <button style={form.assignMode === 'manual' ? styles.modeTabActive : styles.modeTab} onClick={() => { setForm(f => ({ ...f, assignMode: 'manual' })); runChartSearch() }}>Pick charts</button>
              <button style={form.assignMode === 'random' ? styles.modeTabActive : styles.modeTab} onClick={() => setForm(f => ({ ...f, assignMode: 'random' }))}>Random from pool</button>
            </> : <>
              <button style={form.assignMode === 'random' ? styles.modeTabActive : styles.modeTab} onClick={() => setForm(f => ({ ...f, assignMode: 'random' }))}>Random</button>
              <button style={form.assignMode === 'manual' ? styles.modeTabActive : styles.modeTab} onClick={() => { setForm(f => ({ ...f, assignMode: 'manual' })); runChartSearch() }}>Manual</button>
            </>}
          </div>
        </div>
        <div style={{ ...styles.formGroup, flex: 1 }}>
          <label style={styles.label}>Notes <span style={styles.hint}>(optional)</span></label>
          <input style={styles.input} value={form.notes} placeholder="e.g. Week 2 push"
            onChange={e => setForm(f => ({ ...f, notes: e.target.value }))} />
        </div>
      </div>
      {form.assignMode === 'manual' && (
        <div style={{ marginBottom: 12 }}>
          <div style={styles.chartSearchRow}>
            <input style={{ ...styles.input, flex: 1 }} placeholder="Chart number" value={chartSearch}
              onChange={e => setChartSearch(e.target.value)} onKeyDown={e => e.key === 'Enter' && runChartSearch()} />
            <input list="cat-suggestions" style={{ ...styles.input, flex: 1 }} placeholder="Category" value={chartCatFilter}
              onChange={e => setChartCatFilter(e.target.value)} onKeyDown={e => e.key === 'Enter' && runChartSearch()} />
            <datalist id="cat-suggestions">{knownCategories.map(c => <option key={c} value={c} />)}</datalist>
            <select style={styles.select} value={chartDiffFilter} onChange={e => setChartDiffFilter(e.target.value)}>
              <option value="">All difficulties</option>
              {['Beginner', 'Intermediate', 'Advanced'].map(d => <option key={d}>{d}</option>)}
            </select>
            <button style={styles.outlineBtn} onClick={runChartSearch} disabled={searchingCharts}>
              {searchingCharts ? <Loader size={13} /> : <Search size={13} />} Search
            </button>
          </div>
          {selectedChartIds.size > 0 && (
            <div style={{ fontSize: 12, color: '#4f46e5', fontWeight: 700, marginBottom: 6 }}>
              {selectedChartIds.size} chart{selectedChartIds.size !== 1 ? 's' : ''} selected — assigned to every included coder below (up to Max Charts per Coder, skipping any already assigned to them)
              <button style={{ ...styles.clearSmallBtn, marginLeft: 10 }} onClick={() => setSelectedChartIds(new Set())}>Clear</button>
            </div>
          )}
          {chartSearchResults.length > 0 && (
            <div style={styles.chartPickerList}>
              <div style={styles.chartPickerListHeader}><span>Chart</span><span>Category</span><span>Difficulty</span><span></span></div>
              {chartSearchResults.map(c => {
                const selected = selectedChartIds.has(c.id)
                return (
                  <div key={c.id} style={{ ...styles.chartPickerRow, background: selected ? '#eef2ff' : '#fff' }} onClick={() => toggleChart(c.id)}>
                    <span style={styles.chartPickerNum}>{c.chart_number}</span>
                    <span style={styles.chartPickerCat}>{c.category}</span>
                    <span style={styles.chartPickerDiff}>{c.difficulty}</span>
                    <span>{selected ? <CheckSquare size={16} color="#4f46e5" /> : <Square size={16} color="#d1d5db" />}</span>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}
      {allCoderNames.length > 0 && (
        <div style={{ marginBottom: 14 }}>
          <div style={{ fontSize: 12, fontWeight: 700, color: '#374151', marginBottom: 6 }}>
            Include Coders <span style={{ fontWeight: 400, color: '#9ca3af' }}>(uncheck absent coders)</span>
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap' as const, gap: 8 }}>
            {allCoderNames.map(name => {
              const checked = includedCoders.has(name)
              return (
                <div key={name} onClick={() => toggleCoder(name)} style={{
                  display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer',
                  padding: '4px 10px', borderRadius: 6, fontSize: 12, fontWeight: 600,
                  background: checked ? '#ecfdf5' : '#f9fafb',
                  border: `1px solid ${checked ? '#6ee7b7' : '#e5e7eb'}`,
                  color: checked ? '#065f46' : '#9ca3af',
                  userSelect: 'none' as const,
                }}>
                  {checked ? <CheckSquare size={13} color="#059669" /> : <Square size={13} color="#d1d5db" />}
                  {name}
                </div>
              )
            })}
          </div>
          {includedCoders.size === 0 && (
            <div style={{ fontSize: 11, color: '#dc2626', marginTop: 4 }}>Select at least one coder to run the cycle.</div>
          )}
        </div>
      )}
      {/* Assigning charts and issuing codes are one act, not two: a cycle with
          charts and no codes is inert, and nobody can start. Unticking keeps
          the old two-step behaviour for a trainer staging a cycle in advance. */}
      <div style={{ display: 'flex', gap: 18, alignItems: 'center', flexWrap: 'wrap' as const, marginBottom: 12 }}>
        <label style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12, fontWeight: 600, color: '#374151', cursor: 'pointer' }}>
          <input type="checkbox" checked={form.generate_codes}
            onChange={e => setForm(f => ({ ...f, generate_codes: e.target.checked }))} />
          Issue access codes now
          <span style={{ fontWeight: 400, color: '#6b7280' }}>
            — {isDirect ? 'the coder' : 'coders'} cannot start without them
          </span>
        </label>
        {form.generate_codes && (
          <label style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12, color: '#6b7280', cursor: 'pointer' }}>
            <input type="checkbox" checked={form.show_results}
              onChange={e => setForm(f => ({ ...f, show_results: e.target.checked }))} />
            Show results to coder
          </label>
        )}
      </div>

      <div style={{ display: 'flex', gap: 10 }}>
        <button style={(running || includedCoders.size === 0) ? { ...styles.primaryBtn, opacity: 0.6 } : styles.primaryBtn}
          disabled={running || includedCoders.size === 0} onClick={handleRun}>
          {running
            ? <><Loader size={14} /> Running…</>
            : isDirect
              ? `▶ ${V.assign}${form.generate_codes ? ' & issue codes' : ''}`
              : `▶ Run Cycle ${nextCycle}${form.generate_codes ? ' & issue codes' : ''}`}
        </button>
      </div>
    </div>
  )
}

export function BatchDetailView({ batchId, onDRGReview, onResults }: any) {
  const [batch, setBatch] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  // Open on a batch with no cycles yet: there is exactly one thing to do next,
  // so hiding it behind a reveal click buys the trainer nothing. Once a cycle
  // exists, running another is a deliberate act and stays behind the button.
  //
  // Starts closed and is opened by the effect below once the batch has actually
  // loaded. `batch` is null on the first render — reading it in the initialiser
  // crashed the screen before the fetch had a chance to run.
  const [showAllocationPanel, setShowAllocationPanel] = useState(false)
  // A deliberate open or close pins the panel, so a background refresh cannot
  // spring it open again while the trainer is working.
  const [panelPinned, setPanelPinned] = useState(false)
  useEffect(() => {
    if (panelPinned || !batch) return
    setShowAllocationPanel((batch.allocation_cycles?.length || 0) === 0 && batch.status === 'Open')
  }, [batch?.id, batch?.allocation_cycles?.length, batch?.status, panelPinned])
  const [closing, setClosing] = useState(false)
  const [confirmingClose, setConfirmingClose] = useState(false)
  // Reopening restores a closed batch. The endpoint has existed since
  // force-close, but nothing called it, so closing behaved as permanent.
  const [reopening, setReopening] = useState(false)
  const [reopenPass, setReopenPass] = useState('')
  const [showReopen, setShowReopen] = useState(false)
  const [showNoteBox, setShowNoteBox] = useState(false)
  const [showAddCoder, setShowAddCoder] = useState(false)
  const [newCoders, setNewCoders] = useState([{ name: '', emp_id: '' }])
  const [addingCoders, setAddingCoders] = useState(false)
  const [noteText, setNoteText] = useState('')
  const [insights, setInsights] = useState<any>(null)
  const [showInsights, setShowInsights] = useState(false)

  useEffect(() => { loadBatch() }, [batchId])

  async function loadBatch() {
    setLoading(true)
    try { setBatch(await getBatch(batchId)) } catch { toast.error('Failed to load batch') } finally { setLoading(false) }
  }

  async function handleClose() {
    setClosing(true)
    try {
      await closeBatch(batchId, trainerName())
      toast.success('Batch closed')
      setConfirmingClose(false)
      loadBatch()
    } catch (err: any) {
      const detail = err?.response?.data?.detail
      const msg = typeof detail === 'object' ? detail.reason : (detail || 'Failed to close batch')
      toast.error(msg)
      loadBatch()
    } finally { setClosing(false) }
  }

  async function handleReopen() {
    if (!reopenPass.trim()) { toast.error('Passphrase required to reopen'); return }
    setReopening(true)
    try {
      await reopenBatch(batchId, trainerName(), reopenPass)
      toast.success('Batch reopened')
      setShowReopen(false); setReopenPass('')
      loadBatch()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Could not reopen this batch')
    } finally { setReopening(false) }
  }

  async function handleAddNote() {
    if (!noteText.trim()) return
    try {
      await addBatchNote(batchId, noteText.trim(), trainerName())
      toast.success('Note added')
      setNoteText('')
      setShowNoteBox(false)
      loadBatch()
    } catch { toast.error('Failed to add note') }
  }

  if (loading) return <div style={styles.center}><Loader size={24} /></div>
  if (!batch) return <div style={styles.center}>Batch not found</div>

  const sc = SPECIALTY_COLORS[batch.specialty as keyof typeof SPECIALTY_COLORS]
  const isOpen = batch.status === 'Open'
  const isIP = batch.specialty === 'IP-DRG'
  const isED = IS_ED(batch.specialty)
  const totalCoders = batch.coders?.length || 0
  const totalAssigned = batch.coders?.reduce((sum: number, c: any) => sum + c.charts.length, 0) || 0
  const totalSubmitted = batch.coders?.reduce((sum: number, c: any) => sum + c.charts.filter((ch: any) => ch.submission_status === 'Submitted').length, 0) || 0
  const hasCycles = (batch.allocation_cycles?.length || 0) > 0
  const isDirectAssignment = !!batch.is_direct_assignment
  const V = vocab(isDirectAssignment)
  const hasResults = isDirectAssignment
    ? (batch.direct_graded_count || 0) > 0
    : totalSubmitted > 0
  const pendingDRG = isIP && (batch.pending_drg_review ?? 0) > 0
  // Only charts a coder marked for query are counted, so this is zero on a
  // batch where nobody raised one. It is deliberately NOT a close blocker —
  // the verdict is coaching, and it does not move any score.
  const pendingQueryCount = isIP ? (batch.pending_query_review ?? 0) : 0
  const pendingSubs = batch.pending_submissions ?? 0
  const closeBlockers: string[] = []
  if (!isDirectAssignment) {
    if (pendingSubs > 0) closeBlockers.push(`${pendingSubs} chart(s) still pending submission`)
    if ((batch.pending_drg_review ?? 0) > 0) closeBlockers.push(`${batch.pending_drg_review} DRG review(s) unresolved`)
  }
  const canClose = isOpen && closeBlockers.length === 0 && (hasResults || isDirectAssignment)

  // A direct assignment may be closed with nothing submitted — that is how a
  // trainer cancels one sent to the wrong coder, so it must stay possible.
  // What it must not be is silent: closing discards assigned work, and the
  // generic "Mark this assignment as complete?" read as a routine tidy-up.
  const closingDiscardsWork = isDirectAssignment && !hasResults && totalAssigned > 0
  const closePrompt = closingDiscardsWork
    ? `${totalAssigned} chart${totalAssigned === 1 ? '' : 's'} assigned, nothing submitted. Close anyway?`
    : isDirectAssignment
      ? 'Mark this assignment as complete? Results are locked; you can reopen it with the passphrase.'
      : 'Lock all results? Nothing more can be graded until it is reopened, which needs the passphrase.'

  // Progression steps. Same underlying states either way — the direct flow just
  // has fewer of them to show: no DRG review gate, no ED grading branch, and
  // the two middle steps named for what a trainer is actually doing.
  const steps = isDirectAssignment
    ? [
        { label: V.assign, done: hasCycles, active: !hasCycles },
        { label: V.makeCodes, done: totalSubmitted > 0, active: hasCycles && totalSubmitted === 0 },
        { label: 'Review Results', done: false, active: hasResults },
        { label: V.close, done: !isOpen, active: canClose },
      ]
    : [
        { label: V.assign, done: hasCycles, active: !hasCycles },
        ...(!isED
          ? [{ label: 'Generate Sessions', done: totalSubmitted > 0, active: hasCycles && totalSubmitted === 0 },
             ...(isIP ? [{ label: 'DRG Review', done: !pendingDRG && hasResults, active: pendingDRG }] : [])]
          : [{ label: 'Grade Cases', done: totalSubmitted > 0, active: hasCycles && totalSubmitted === 0 }]
        ),
        { label: 'View Results', done: false, active: hasResults && !pendingDRG },
        { label: V.close, done: !isOpen, active: canClose },
      ]

  return (
    <div style={styles.section}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 8, flexWrap: 'wrap' as const }}>
        <span style={{ ...styles.badge, background: sc?.light || '#f3f4f6', color: sc?.bg || '#374151', fontSize: 13 }}>{batch.specialty}</span>
        <span style={styles.sectionTitle}>{batch.name}</span>
        <span style={{ fontSize: 12, fontWeight: 700, padding: '3px 12px', borderRadius: 20, border: '1.5px solid',
          color: isOpen ? '#2563eb' : '#16a34a', borderColor: isOpen ? '#2563eb' : '#16a34a' }}>{batch.status}</span>
        {isOpen && batch.days_open != null && (
          <span style={{ fontSize: 12, color: batch.days_open > 14 ? '#d97706' : '#6b7280' }}>
            {batch.days_open} day{batch.days_open !== 1 ? 's' : ''} open
          </span>
        )}
        {batch.force_closed && (
          <span style={{ fontSize: 11, background: '#fee2e2', color: '#dc2626', padding: '2px 10px', borderRadius: 20, fontWeight: 700 }}>Force-closed</span>
        )}
        <span style={{ fontSize: 12, color: '#9ca3af' }}>by {batch.created_by} · {new Date(batch.created_at).toLocaleDateString()}</span>
      </div>

      {/* Progression tracker */}
      {isOpen && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 4, background: '#f8fafc', border: '1px solid #e5e7eb', borderRadius: 10, padding: '10px 16px', marginBottom: 14, flexWrap: 'wrap' as const }}>
          {steps.map((step, i) => (
            <div key={step.label} style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
              {i > 0 && <span style={{ color: '#d1d5db', fontSize: 14, margin: '0 4px' }}>→</span>}
              <div style={{ display: 'flex', alignItems: 'center', gap: 5,
                padding: '3px 10px', borderRadius: 20, fontSize: 12, fontWeight: 600,
                background: step.done ? '#dcfce7' : step.active ? '#eff6ff' : '#f3f4f6',
                color: step.done ? '#166534' : step.active ? '#1d4ed8' : '#9ca3af',
                border: `1px solid ${step.done ? '#bbf7d0' : step.active ? '#bfdbfe' : '#e5e7eb'}`,
              }}>
                {step.done
                  ? <CheckCircle size={12} />
                  : step.active
                    ? <Circle size={12} style={{ opacity: 0.7 }} />
                    : <Circle size={12} style={{ opacity: 0.3 }} />
                }
                {step.label}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Live status counts */}
      {isOpen && hasCycles && (
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' as const, marginBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, background: '#fff', border: '1px solid #e5e7eb', borderRadius: 8, padding: '6px 14px', fontSize: 13 }}>
            <span style={{ fontWeight: 700, color: '#111' }}>{totalSubmitted}</span>
            <span style={{ color: '#6b7280' }}>of</span>
            <span style={{ fontWeight: 700, color: '#111' }}>{totalAssigned}</span>
            <span style={{ color: '#6b7280' }}>charts submitted</span>
            {totalAssigned > 0 && (
              <span style={{ fontWeight: 700, color: totalSubmitted === totalAssigned ? '#16a34a' : '#d97706', marginLeft: 4 }}>
                ({Math.round(totalSubmitted / totalAssigned * 100)}%)
              </span>
            )}
          </div>
          {pendingDRG && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, background: '#fff7ed', border: '1px solid #fed7aa', borderRadius: 8, padding: '6px 14px', fontSize: 13 }}>
              <AlertCircle size={14} color="#d97706" />
              <span style={{ fontWeight: 700, color: '#92400e' }}>{batch.pending_drg_review} DRG review{batch.pending_drg_review !== 1 ? 's' : ''} pending</span>
            </div>
          )}
          {pendingQueryCount > 0 && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, background: '#fffbeb', border: '1px solid #fde68a', borderRadius: 8, padding: '6px 14px', fontSize: 13 }}>
              <AlertCircle size={14} color="#d97706" />
              <span style={{ fontWeight: 700, color: '#92400e' }}>{pendingQueryCount} physician quer{pendingQueryCount !== 1 ? 'ies' : 'y'} pending review</span>
            </div>
          )}
          {canClose && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, background: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: 8, padding: '6px 14px', fontSize: 13 }}>
              <CheckCircle size={14} color="#16a34a" />
              <span style={{ fontWeight: 700, color: '#166534' }}>Ready to close</span>
            </div>
          )}
          {isOpen && closeBlockers.length > 0 && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, background: '#fef2f2', border: '1px solid #fecaca', borderRadius: 8, padding: '6px 14px', fontSize: 13 }}>
              <AlertCircle size={14} color="#dc2626" />
              <span style={{ color: '#991b1b', fontWeight: 600 }}>{closeBlockers.join(' · ')}</span>
            </div>
          )}
        </div>
      )}

      {batch.force_close_reason && <div style={styles.warnBox}>Force-close reason: {batch.force_close_reason}</div>}

      <div style={styles.cycleSection}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
          <span style={{ fontWeight: 700, fontSize: 14, color: '#374151' }}>{V.assignments} ({batch.allocation_cycles?.length || 0})</span>
          {isOpen && (
            <button style={{ ...styles.primaryBtn, background: '#4f46e5' }}
              onClick={() => { setPanelPinned(true); setShowAllocationPanel(p => !p) }}>
              {showAllocationPanel ? '✕ Cancel' : `▶ ${V.assignAgain}`}
            </button>
          )}
        </div>
        {showAllocationPanel && isOpen && <AllocationPanel batch={batch} onDone={() => { setPanelPinned(true); setShowAllocationPanel(false); loadBatch() }} />}
        {(batch.allocation_cycles || []).length === 0 && !showAllocationPanel && (
          <div style={{ fontSize: 13, color: '#6b7280', padding: '14px 16px', background: '#f8fafc', borderRadius: 8, border: '1px dashed #e5e7eb' }}>
            {/* On a closed batch the button this points at is gone, so the
                instruction was telling a trainer to click something that is not
                there. Closed says what the state is instead. */}
            {!isOpen
              ? <>Nothing was assigned before this {isDirectAssignment ? 'assignment' : 'batch'} was closed. Reopen it to assign charts.</>
              : isDirectAssignment
              ? <>No charts assigned yet. Click <strong>{V.assignAgain}</strong> above to pick the charts for this coder.</>
              : <>No cycles yet. Click <strong>{V.assignAgain}</strong> above to assign charts to coders{isED ? ' — then grade each case using the rubric below.' : ' — coders complete charts in their practice sessions.'}</>}
          </div>
        )}
        {(batch.allocation_cycles || []).map((c: any) => (
          <div key={c.id} style={{ ...styles.cycleRow, flexDirection: 'column', alignItems: 'stretch', gap: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <div style={styles.cycleBadge}>{c.cycle_number === 0 ? 'Legacy' : `Cycle ${c.cycle_number}`}</div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 13, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span>{c.assigned_count} assignment{c.assigned_count !== 1 ? 's' : ''}{c.assigned_count > 0 ? ` · ${c.charts_per_coder} target charts/coder` : ' — pool exhausted'}</span>
                  {/* A short allocation used to be visible only as a toast, so a
                      cycle that shorted three coders looked identical to a clean
                      one the next time anyone opened the batch. */}
                  {(c.warnings || []).length > 0 && (
                    <span style={{ fontSize: 11, fontWeight: 700, background: '#fef3c7', color: '#92400e', border: '1px solid #fcd34d', borderRadius: 20, padding: '1px 9px' }}>
                      ⚠️ {c.warnings.length} pool note{c.warnings.length !== 1 ? 's' : ''}
                    </span>
                  )}
                </div>
                <div style={{ fontSize: 11, color: '#9ca3af' }}>by {c.run_by} on {new Date(c.run_at).toLocaleDateString()}{c.notes && <span style={{ marginLeft: 8, color: '#6b7280' }}>— {c.notes}</span>}</div>
                {(c.warnings || []).length > 0 && (
                  <ul style={{ margin: '6px 0 0', paddingLeft: 18, fontSize: 11, color: '#92400e' }}>
                    {c.warnings.map((w: string, i: number) => <li key={i}>{w}</li>)}
                  </ul>
                )}
              </div>
            </div>
            {c.randomisation_stats && (
              <RandomisationStatsCard stats={c.randomisation_stats} itemLabel="charts" tokens={c.coder_tokens} poolNotes={c.coder_pool_notes} />
            )}
          </div>
        ))}
      </div>

      {isED && hasCycles && (
        <div style={{ marginBottom: 14 }}>
          <div style={{ fontWeight: 700, fontSize: 14, color: '#374151', marginBottom: 10 }}>Manual Grading — Rubric</div>
          <EDGradingPanel batch={batch} onGraded={loadBatch} />
        </div>
      )}

      <div style={styles.actionRow}>
        {/* Outside the hasResults gate deliberately. The banner above announces
            pending DRG reviews from batch.pending_drg_review while this button
            was gated on the submitted count — when those two disagreed the page
            advertised work and hid the only way to reach it. */}
        {pendingDRG && (
          <button style={styles.warningBtn} onClick={onDRGReview}>DRG Review Required</button>
        )}
        {hasResults && (
          <>
            <button style={styles.outlineBtn} onClick={onResults}><BarChart2 size={15} /> View Results</button>
            <button style={{ ...styles.outlineBtn, color: '#4f46e5', borderColor: '#a5b4fc' }}
              onClick={() => {
                if (insights) { setShowInsights(s => !s) }
                else { getBatchInsights(batchId).then(ins => { setInsights(ins); setShowInsights(true) }).catch(() => toast.error('Failed to load insights')) }
              }}>
              ✦ {showInsights ? 'Hide Insights' : 'View Insights'}
            </button>
            {!isED && (
              <button style={styles.outlineBtn} title="Download per-coder scores, pass/fail, and feedback detail as Excel (.xlsx)"
                onClick={() => downloadBatchResultsExcel(batchId)}><Download size={15} /> Export to Excel</button>
            )}
          </>
        )}
        {!isOpen && !showReopen && (
          <button style={{ ...styles.outlineBtn, marginLeft: 'auto' }}
            onClick={() => setShowReopen(true)}>Reopen</button>
        )}
        {!isOpen && showReopen && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginLeft: 'auto',
                        background: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: 8, padding: '6px 12px' }}>
            <span style={{ fontSize: 12, color: '#1e40af', fontWeight: 600 }}>
              Reopening makes graded results editable again.
            </span>
            <input style={{ ...styles.input, width: 150, marginBottom: 0, padding: '5px 8px', fontSize: 12 }}
              type="password" placeholder="Passphrase" value={reopenPass}
              onChange={e => setReopenPass(e.target.value)} />
            <button style={{ ...styles.primaryBtn, padding: '5px 12px', fontSize: 12 }}
              disabled={reopening} onClick={handleReopen}>
              {reopening ? 'Reopening…' : 'Reopen'}
            </button>
            <button style={{ ...styles.outlineBtn, padding: '5px 12px', fontSize: 12 }}
              onClick={() => { setShowReopen(false); setReopenPass('') }}>Cancel</button>
          </div>
        )}
        {isOpen && closeBlockers.length === 0 && !confirmingClose && (
          <button style={{ ...styles.destructiveOutlineBtn, marginLeft: 'auto' }} onClick={() => setConfirmingClose(true)}>✕ {isDirectAssignment ? 'Close Assignment' : 'Close Batch'}</button>
        )}
        {isOpen && closeBlockers.length === 0 && confirmingClose && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginLeft: 'auto', background: '#fff7ed', border: '1px solid #fed7aa', borderRadius: 8, padding: '6px 12px' }}>
            <span style={{ fontSize: 12, color: '#92400e', fontWeight: 600 }}>{closePrompt}</span>
            <button style={{ ...styles.destructiveBtn, padding: '5px 12px', fontSize: 12 }} disabled={closing} onClick={handleClose}>
              {closing ? 'Closing…' : closingDiscardsWork ? 'Yes, Close Unworked' : 'Yes, Close'}
            </button>
            <button style={{ ...styles.outlineBtn, padding: '5px 12px', fontSize: 12 }} onClick={() => setConfirmingClose(false)}>Cancel</button>
          </div>
        )}
      </div>

      {showInsights && insights?.has_data && <InsightsPanel insights={insights} batchId={batchId} onClose={() => setShowInsights(false)} />}

      <div style={styles.sectionHeader}>
        <span style={{ fontSize: 14, fontWeight: 700, color: '#374151' }}>Coders ({batch.coders?.length || 0})</span>
        {batch.status === 'Open' && (
          <button style={{ ...styles.outlineBtn, fontSize: 12, padding: '4px 10px' }} onClick={() => { setShowAddCoder(p => !p); setNewCoders([{ name: '', emp_id: '' }]) }}>
            {showAddCoder ? 'Cancel' : '+ Add Coder'}
          </button>
        )}
      </div>

      {showAddCoder && (
        <div style={{ background: '#f9fafb', border: '1px solid #e5e7eb', borderRadius: 10, padding: 16, marginBottom: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: '#374151', marginBottom: 10 }}>Add coder(s) to this batch</div>
          {newCoders.map((row, i) => (
            <div key={i} style={{ display: 'flex', gap: 8, marginBottom: 8, alignItems: 'center' }}>
              {/* Selecting an existing coder brings their Emp ID with them, so a
                  variant spelling does not split their record. */}
              <div style={{ flex: 2 }}>
                <CoderPicker
                  value={row.name}
                  width="100%"
                  allowFreeText
                  placeholder="Coder name — search or type a new one"
                  onSelect={(name, empId) => setNewCoders(prev => prev.map((r, j) =>
                    j === i ? { ...r, name, emp_id: empId || r.emp_id } : r))}
                />
              </div>
              <input
                style={{ ...styles.input, flex: 1, margin: 0, fontSize: 13 }}
                placeholder="Emp ID (optional)"
                value={row.emp_id}
                onChange={e => setNewCoders(prev => prev.map((r, j) => j === i ? { ...r, emp_id: e.target.value } : r))}
              />
              {newCoders.length > 1 && (
                <button style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#9ca3af', fontSize: 18, lineHeight: 1, padding: '0 4px' }}
                  onClick={() => setNewCoders(prev => prev.filter((_, j) => j !== i))}>×</button>
              )}
            </div>
          ))}
          <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
            <button style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 10px' }} onClick={() => setNewCoders(prev => [...prev, { name: '', emp_id: '' }])}>+ Add row</button>
            <button
              style={addingCoders ? { ...styles.primaryBtn, opacity: 0.6 } : styles.primaryBtn}
              disabled={addingCoders || newCoders.every(r => !r.name.trim())}
              onClick={async () => {
                const valid = newCoders.filter(r => r.name.trim())
                if (!valid.length) return
                setAddingCoders(true)
                try {
                  const res = await addCodersToBatch(batchId, valid)
                  if (res.added.length) toast.success(`Added: ${res.added.join(', ')}`)
                  if (res.skipped_duplicates.length) toast(`Skipped (name or emp ID already in this batch): ${res.skipped_duplicates.join(', ')}`, { icon: 'ℹ️' })
                  setShowAddCoder(false)
                  setNewCoders([{ name: '', emp_id: '' }])
                  loadBatch()
                } catch (err: any) {
                  toast.error(err?.response?.data?.detail || 'Failed to add coders')
                } finally { setAddingCoders(false) }
              }}>
              {addingCoders ? <><Loader size={13} /> Adding...</> : 'Add to Batch'}
            </button>
          </div>
          <p style={{ fontSize: 11, color: '#9ca3af', margin: '8px 0 0' }}>New coders will be included in the next allocation cycle run.</p>
        </div>
      )}

      <div style={styles.table}>
        <div style={styles.tableHeader}><span>Coder</span><span>Emp ID</span><span>Charts Assigned</span><span>Submitted</span></div>
        {(batch.coders || []).map((c: any, i: number) => {
          const submitted = c.charts.filter((ch: any) => ch.submission_status === 'Submitted').length
          return (
            <div key={c.name} className={i % 2 === 1 ? 'pl-tr-alt' : 'pl-tr'} style={styles.tableRow}>
              <span style={{ fontWeight: 600 }}>{c.name}</span>
              <span style={{ color: '#0f766e', fontWeight: 600 }}>{c.emp_id || '—'}</span>
              <span>{c.charts.length}</span>
              <span style={{ color: submitted > 0 ? '#16a34a' : '#9ca3af' }}>{submitted} / {c.charts.length}</span>
            </div>
          )
        })}
      </div>

      <PracticeTokensSection batchId={batchId} isDirect={isDirectAssignment} awaitingCodes={hasCycles} batchOpen={isOpen} />

      <div style={styles.cycleSection}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
          <span style={{ fontWeight: 700, fontSize: 13, color: '#374151' }}>{V.log}</span>
          <button style={{ ...styles.outlineBtn, fontSize: 12, padding: '4px 10px' }} onClick={() => setShowNoteBox(p => !p)}>
            {showNoteBox ? 'Cancel' : '+ Add Note'}
          </button>
        </div>
        {showNoteBox && (
          <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
            <input style={{ ...styles.input, flex: 1 }} placeholder="Note for this batch…"
              value={noteText} onChange={e => setNoteText(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && handleAddNote()} />
            <button style={styles.primaryBtn} onClick={handleAddNote}>Add</button>
          </div>
        )}
        {(batch.notes || []).length === 0 && !showNoteBox && <div style={{ fontSize: 12, color: '#9ca3af' }}>No notes yet.</div>}
        {(batch.notes || []).map((n: any, i: number) => (
          <div key={i} style={styles.noteRow}>
            <span style={{ fontSize: 13, flex: 1 }}>{n.text}</span>
            <span style={{ fontSize: 11, color: '#9ca3af', whiteSpace: 'nowrap' as const }}>{n.author} · {new Date(n.ts).toLocaleDateString()}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

// ── Practice Tokens Section ────────────────────────────────────────────────────

function PracticeTokensSection({ batchId, isDirect, awaitingCodes, batchOpen = true }: {
  batchId: number; isDirect?: boolean; awaitingCodes?: boolean; batchOpen?: boolean
}) {
  const V = vocab(isDirect)
  const [tokens, setTokens] = useState<{ coder_name: string; token: string; reused: boolean }[] | null>(null)
  const [existing, setExisting] = useState<{ session_id: number; coder_name: string; token: string; status: string; submitted_at: string | null; held?: boolean; held_minutes_ago?: number }[]>([])
  const [loading, setLoading] = useState(false)
  const [showResults, setShowResults] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [reviewData, setReviewData] = useState<any>(null)
  const [reviewLoading, setReviewLoading] = useState(false)
  // The list grows with the batch: a search past a dozen, and its own scroll.
  const [who, setWho] = useState('')
  const [release, setRelease] = useState<ReleaseState | null>(null)

  const loadSessions = useCallback(() => {
    api.get(`/practicelab/practice-sessions/batch/${batchId}`).then(res => {
      setExisting(res.data.sessions || [])
      setRelease(res.data.results || null)
      if ((res.data.sessions || []).length) setExpanded(true)
    }).catch(() => {})
  }, [batchId])

  useEffect(() => { loadSessions() }, [loadSessions])

  async function generateTokens() {
    setLoading(true)
    try {
      const res = await api.post('/practicelab/practice-sessions/generate-tokens', {
        batch_id: batchId,
        show_results_to_coder: showResults,
      })
      setTokens(res.data.tokens)
      // Refresh existing list
      const listRes = await api.get(`/practicelab/practice-sessions/batch/${batchId}`)
      setExisting(listRes.data.sessions || [])
      setRelease(listRes.data.results || null)
      setExpanded(true)
      toast.success(`${res.data.tokens.length} practice session${res.data.tokens.length !== 1 ? 's' : ''} generated`)
    } catch (e: any) {
      const detail = e?.response?.data?.detail
      const status = e?.response?.status
      const msg = detail || (status ? `Server error ${status}` : e?.message || 'Failed to generate practice sessions')
      toast.error(msg, { duration: 8000 })
      console.error('Generate sessions error:', e?.response?.data, e?.message)
    }
    setLoading(false)
  }

  async function openReview(sessionId: number) {
    setReviewLoading(true)
    try {
      const res = await api.get(`/practicelab/practice-sessions/${sessionId}/review`)
      setReviewData({ ...res.data, session_id: sessionId })
    } catch {
      toast.error('Failed to load review')
    }
    setReviewLoading(false)
  }

  // A session is held by one browser so an access code cannot be worked from
  // two machines. The hold releases itself after silence, which covers a closed
  // tab — the browser tag survives that. What it does not cover is the tag
  // CHANGING while the session is live: a coder who switches browser, opens a
  // private window, or has their site data cleared arrives looking like a
  // stranger and is refused entry to their own work, told to close a device
  // that is the one in front of them. Nothing they can do fixes it, so a
  // trainer hands it back.
  async function releaseSession(sessionId: number, coderName: string) {
    if (!confirm(`Release ${coderName}'s session?\n\nTheir saved work is untouched — this only lets them open the access code again from a different browser.`)) return
    try {
      await api.post(`/practicelab/practice-sessions/${sessionId}/release`, { released_by: trainerName() })
      toast.success(`${coderName} can open their code again`)
      loadSessions()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'Could not release the session')
    }
  }

  // A code that was shared or lost is replaced; the old one stops working and
  // the coder's work stays on the session.
  async function reissueSession(sessionId: number, coderName: string) {
    if (!confirm(`Issue ${coderName} a new access code?\n\nThe current code stops working immediately. Their saved work and results are kept. Give them the new code.`)) return
    try {
      const res = await api.post(`/practicelab/practice-sessions/${sessionId}/reissue`, { reissued_by: trainerName() })
      navigator.clipboard?.writeText(res.data.token).catch(() => {})
      toast.success(`New code for ${coderName}: ${res.data.token} (copied)`, { duration: 8000 })
      loadSessions()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'Could not reissue the code')
    }
  }

  const needle = who.trim().toLowerCase()
  const shown = needle
    ? existing.filter(s => `${s.coder_name} ${s.token}`.toLowerCase().includes(needle))
    : existing

  async function regrade(sessionId: number) {
    try {
      const res = await api.post(`/practicelab/practice-sessions/${sessionId}/regrade`)
      toast.success(`Re-graded ${res.data.regraded} chart${res.data.regraded !== 1 ? 's' : ''}`)
      if (reviewData?.session_id === sessionId) openReview(sessionId)
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'Re-grade failed')
    }
  }

  const statusColor = (s: string) => s === 'submitted' ? '#059669' : s === 'in_progress' ? '#d97706' : '#9ca3af'

  return (
    <div style={{ ...styles.cycleSection, marginBottom: 12 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Key size={14} color="#7c3aed" />
          <span style={{ fontWeight: 700, fontSize: 13, color: '#374151' }}>{V.codesPanel}</span>
          {/* Charts are assigned and no codes exist, so nothing set up so far is
              usable by anyone yet — the last step, and the easiest to walk away
              without doing. A line beside the button that already does it; an
              earlier version put a second identical button directly above this
              one, which is not urgency, just clutter. */}
          {awaitingCodes && existing.length === 0 && !loading && (
            <span style={{ fontSize: 11, fontWeight: 600, color: '#7c3aed', background: '#f5f3ff',
              border: '1px solid #ddd6fe', borderRadius: 20, padding: '2px 10px' }}>
              Last step — {isDirect ? 'this coder' : 'coders'} cannot start without{' '}
              {isDirect ? 'a code' : 'codes'}
            </span>
          )}
          {existing.length > 0 && (
            <span style={{ fontSize: 11, background: '#ede9fe', color: '#7c3aed', borderRadius: 20, padding: '2px 8px', fontWeight: 600 }}>
              {existing.length} session{existing.length !== 1 ? 's' : ''}
            </span>
          )}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {/* Before codes exist: whether coders see results on submitting.
              Afterwards: release later (or withdraw) for the whole batch. */}
          {existing.length > 0 && release ? (
            <ReleaseResults state={release} people="coder"
              sees="their score and the review of what they coded against the key"
              onRelease={async () => {
                await api.post(`/practicelab/practice-sessions/batch/${batchId}/release-results`, { trainer_name: trainerName() })
                loadSessions()
              }}
              onWithdraw={async () => {
                await api.post(`/practicelab/practice-sessions/batch/${batchId}/withdraw-results`, { trainer_name: trainerName() })
                loadSessions()
              }} />
          ) : (
            <label title="On: each coder sees their results on submitting. Off: release later from here."
              style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: '#6b7280', cursor: 'pointer' }}>
              <input type="checkbox" checked={showResults} onChange={e => setShowResults(e.target.checked)} />
              Release results on submit
            </label>
          )}
          {/* The single button for this. It grows a ring while it is the
              outstanding step, rather than being duplicated by a second one. */}
          {/* Codes are not issued for a closed batch: a coder who received one
              could not work in it, and the existing list stays visible so the
              record of who was issued what is still readable. */}
          <button
            onClick={generateTokens}
            disabled={loading || !batchOpen}
            title={batchOpen ? undefined : 'Reopen the batch to issue access codes'}
            style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 14px', background: '#7c3aed', color: '#fff', border: 'none', borderRadius: 8, fontSize: 12, fontWeight: 700,
              boxShadow: (awaitingCodes && existing.length === 0 && !loading && batchOpen) ? '0 0 0 3px #ddd6fe' : 'none',
              opacity: batchOpen ? (loading ? 0.7 : 1) : 0.45,
              cursor: batchOpen ? 'pointer' : 'not-allowed' }}
          >
            <Key size={12} /> {loading ? 'Generating…' : existing.length ? V.remakeCodes : V.makeCodes}
          </button>
          {existing.length > 0 && (
            <button onClick={() => setExpanded(p => !p)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#7c3aed', fontSize: 12 }}>
              {expanded ? 'Hide' : 'Show'}
            </button>
          )}
        </div>
      </div>

      {existing.length > 0 && (
        <JoinPanel module="practicelab" batchId={batchId} trainer={trainerName()} batchOpen={batchOpen} reloadKey={existing} />
      )}
      {expanded && existing.length > 12 && (
        <input value={who} onChange={e => setWho(e.target.value)}
          placeholder={`Find a coder among ${existing.length}`}
          style={{ padding: '6px 10px', border: '1px solid #e5e7eb', borderRadius: 7, fontSize: 12, width: 260, marginBottom: 8 }} />
      )}
      {expanded && existing.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 460, overflowY: 'auto' as const }}>
          {shown.map((s, i) => (
            <div key={s.session_id} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 12px', background: i % 2 === 0 ? '#f9fafb' : '#fff', borderRadius: 8, border: '1px solid #f3f4f6' }}>
              <span style={{ fontWeight: 600, fontSize: 13, flex: 1 }}>{s.coder_name}</span>
              <code style={{ fontSize: 13, background: '#ede9fe', color: '#7c3aed', padding: '2px 8px', borderRadius: 6, letterSpacing: 1 }}>{s.token}</code>
              <button
                onClick={() => { navigator.clipboard.writeText(s.token); toast.success('Access code copied') }}
                style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#9ca3af', padding: 4 }}
                title="Copy access code"
              ><Copy size={13} /></button>
              <span style={{ fontSize: 11, fontWeight: 700, color: statusColor(s.status), width: 70, textAlign: 'center' as const }}>
                {s.status === 'submitted' ? '✓ Submitted' : s.status === 'in_progress' ? 'In Progress' : 'Pending'}
              </span>
              {s.held && (
                <button
                  onClick={() => releaseSession(s.session_id, s.coder_name)}
                  title={`A browser is holding this session (active ${s.held_minutes_ago ?? 0} min ago). Release it if the coder has to switch browsers.`}
                  style={{ background: '#fff7ed', border: '1px solid #fed7aa', borderRadius: 6, cursor: 'pointer', color: '#c2410c', padding: '3px 8px', fontSize: 12, whiteSpace: 'nowrap' as const }}
                >
                  <Unlock size={12} /> Release device
                </button>
              )}
              <button
                onClick={() => reissueSession(s.session_id, s.coder_name)}
                title="Replace this access code — the old one stops working; the coder's work is kept"
                style={{ background: 'none', border: '1px solid #e5e7eb', borderRadius: 6, cursor: 'pointer', color: '#6b7280', padding: '3px 8px', fontSize: 12, whiteSpace: 'nowrap' as const }}
              >
                <RefreshCw size={12} /> New code
              </button>
              {s.status === 'submitted' && (
                <>
                  <button
                    onClick={() => openReview(s.session_id)}
                    style={{ background: 'none', border: '1px solid #e5e7eb', borderRadius: 6, cursor: 'pointer', color: '#7c3aed', padding: '3px 8px', fontSize: 12 }}
                  >
                    <Eye size={12} /> Review
                  </button>
                  <button
                    onClick={() => regrade(s.session_id)}
                    title="Re-grade after uploading answer keys"
                    style={{ background: 'none', border: '1px solid #e5e7eb', borderRadius: 6, cursor: 'pointer', color: '#059669', padding: '3px 8px', fontSize: 12 }}
                  >
                    ↻ Re-grade
                  </button>
                  <button
                    onClick={() => downloadSessionCoderReportPdf(s.session_id)}
                    title="Download this coder's report for this session only"
                    style={{ background: 'none', border: '1px solid #e5e7eb', borderRadius: 6, cursor: 'pointer', color: '#4f46e5', padding: '3px 8px', fontSize: 12 }}
                  >
                    <Download size={12} /> PDF report
                  </button>
                </>
              )}
            </div>
          ))}
        </div>
      )}

      <SessionActivity url={`/practicelab/batches/${batchId}/session-events`} reloadKey={existing} />

      {tokens && !expanded && (
        <div style={{ fontSize: 12, color: '#059669' }}>Practice sessions generated — click Show to see them.</div>
      )}

      {/* Review modal */}
      {reviewData && (
        <ReviewModal
          reviewData={reviewData}
          onClose={() => setReviewData(null)}
          onRefresh={() => openReview(reviewData.session_id)}
        />
      )}
    </div>
  )
}

// ── Review Modal (IP/OP codes + E&D rubric scoring) ───────────────────────────

const ED_RUBRIC_ITEMS = [
  { key: 'review_pass', label: 'Review', points: 30 },
  { key: 'research_coding_pass', label: 'Research — Coding', points: 10 },
  { key: 'research_payer_pass', label: 'Research — Payer', points: 10 },
  { key: 'research_nuances_pass', label: 'Research — Nuances', points: 10 },
  { key: 'resolution_pass', label: 'Resolution', points: 35 },
]
const RATIONALE_SCORES: Record<string, number> = { acceptable: 5, needs_improvement: 3, not_acceptable: 0 }

// Trainer verdicts on a physician query raised by the coder. Recorded for
// coaching; none of them move the chart score.
const QUERY_VERDICT_OPTIONS = [
  { value: 'appropriate',   label: 'Appropriate',      color: '#059669' },
  { value: 'poorly_framed', label: 'Needs Rewording',  color: '#d97706' },
  { value: 'not_warranted', label: 'Not Warranted',    color: '#dc2626' },
]
const QUERY_VERDICT_LABELS: Record<string, string> = {
  appropriate: 'Query was appropriate',
  poorly_framed: 'Query was warranted but poorly framed',
  not_warranted: 'Query was not warranted',
}

function isEDSpecialty(sp: string) {
  const s = sp.toUpperCase()
  return s.includes('EDIT') || s.includes('DENIAL')
}

function ReviewModal({ reviewData, onClose, onRefresh }: { reviewData: any; onClose: () => void; onRefresh: () => void }) {
  const ed = isEDSpecialty(reviewData.specialty || '')
  const [rubrics, setRubrics] = useState<Record<number, any>>({})
  const [scoring, setScoring] = useState<number | null>(null)
  const [drgSaving, setDrgSaving] = useState<number | null>(null)
  const [drgChanging, setDrgChanging] = useState<number | null>(null)
  const [querySaving, setQuerySaving] = useState<number | null>(null)
  const [queryNotes, setQueryNotes] = useState<Record<number, string>>({})

  function initRubric(chartId: number, c: any) {
    setRubrics(prev => ({
      ...prev,
      [chartId]: prev[chartId] || {
        review_pass: c.ed_review_pass ?? false,
        research_coding_pass: c.ed_research_coding_pass ?? false,
        research_payer_pass: c.ed_research_payer_pass ?? false,
        research_nuances_pass: c.ed_research_nuances_pass ?? false,
        resolution_pass: c.ed_resolution_pass ?? false,
        rationale_tier: c.ed_rationale_tier || 'not_acceptable',
        trainer_note: c.ed_trainer_note || '',
      }
    }))
  }

  function calcScore(r: any) {
    const base = ED_RUBRIC_ITEMS.reduce((s, i) => s + (r[i.key] ? i.points : 0), 0)
    return base + (RATIONALE_SCORES[r.rationale_tier] ?? 0)
  }

  async function submitDrgReview(sessionId: number, chartId: number, drgError: boolean) {
    setDrgSaving(chartId)
    try {
      await api.post(`/practicelab/practice-sessions/${sessionId}/chart/${chartId}/drg-review`, {
        drg_error: drgError,
        reviewed_by: 'Trainer',
      })
      toast.success(drgError ? 'Recorded: DRG wrong — DRG earns 0 points' : 'Recorded: DRG correct — DRG earns its points')
      setDrgChanging(null)
      onRefresh()
    } catch {
      toast.error('Failed to save DRG review')
    }
    setDrgSaving(null)
  }

  async function submitQueryReview(sessionId: number, chartId: number, verdict: string) {
    setQuerySaving(chartId)
    try {
      await api.post(`/practicelab/practice-sessions/${sessionId}/chart/${chartId}/query-review`, {
        verdict,
        trainer_note: queryNotes[chartId] || '',
        reviewed_by: 'Trainer',
      })
      toast.success('Query decision saved')
      onRefresh()
    } catch {
      toast.error('Failed to save query decision')
    }
    setQuerySaving(null)
  }

  async function submitRubric(sessionId: number, chartId: number) {
    const r = rubrics[chartId]
    if (!r) return
    setScoring(chartId)
    try {
      await api.post(`/practicelab/practice-sessions/${sessionId}/chart/${chartId}/score-ed`, {
        ...r, graded_by: 'Trainer',
      })
      toast.success('Score saved')
      onRefresh()
    } catch {
      toast.error('Failed to save score')
    }
    setScoring(null)
  }

  return (
    <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 2000, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <div style={{ background: '#fff', borderRadius: 16, padding: 28, maxWidth: 820, width: '94%', maxHeight: '85vh', overflowY: 'auto', boxShadow: '0 8px 40px rgba(0,0,0,0.18)' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 16 }}>
          <div>
            <div style={{ fontWeight: 800, fontSize: 16 }}>{reviewData.coder_name} — Practice Submission</div>
            <div style={{ fontSize: 12, color: '#6b7280' }}>{reviewData.specialty} · Submitted {reviewData.submitted_at ? new Date(reviewData.submitted_at).toLocaleString() : '—'}</div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ReviewExportButton sessionId={reviewData.session_id} coderName={reviewData.coder_name} />
            <button onClick={onClose} style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: 20, color: '#6b7280' }}>✕</button>
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {(reviewData.charts || []).map((c: any, i: number) => {
            if (ed) {
              const r = rubrics[c.chart_id]
              if (!r) initRubric(c.chart_id, c)
              const liveScore = r ? calcScore(r) : (c.total_score ?? 0)
              const livePass = liveScore >= 80

              return (
                <div key={i} style={{ border: '1px solid #e5e7eb', borderRadius: 12, overflow: 'hidden' }}>
                  {/* chart header */}
                  <div style={{ padding: '10px 16px', background: '#f9fafb', borderBottom: '1px solid #e5e7eb' }}>
                    <ReviewHeader chartNumber={c.chart_number}
                      score={c.ed_scored ? c.total_score : null} passFail={c.ed_scored ? c.pass_fail : null}
                      flagged={c.flagged}>
                      {!c.ed_scored && <span style={{ fontSize: 11, fontWeight: 700, background: '#fef3c7', color: '#b45309', borderRadius: 6, padding: '2px 8px' }}>Pending Score</span>}
                    </ReviewHeader>
                  </div>

                  {/* coder responses */}
                  <div style={{ padding: '12px 16px', display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {[
                      { label: 'Review', val: c.ed_review },
                      { label: 'Research', val: c.ed_research },
                      { label: 'Resolution', val: c.ed_resolution },
                      { label: 'Final Rationale', val: c.ed_rationale },
                    ].map(({ label, val }) => (
                      <div key={label}>
                        <div style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase' as const, letterSpacing: 0.5, marginBottom: 3 }}>{label}</div>
                        <div style={{ fontSize: 13, color: '#111', background: '#f9fafb', borderRadius: 6, padding: '8px 10px', lineHeight: 1.5 }}>{val || <span style={{ color: '#d1d5db' }}>Not answered</span>}</div>
                      </div>
                    ))}
                    {c.coder_notes && (
                      <div style={{ fontSize: 12, color: '#6b7280', fontStyle: 'italic' }}>Coder notes: {c.coder_notes}</div>
                    )}

                    {/* Rubric scoring panel */}
                    {r && (
                      <div style={{ border: '1.5px solid #e5e7eb', borderRadius: 10, padding: '12px 14px', marginTop: 4, background: '#fafafa' }}>
                        <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 10 }}>
                          Rubric Score — <span style={{ color: livePass ? '#059669' : '#dc2626' }}>{liveScore} pts ({livePass ? 'PASS' : 'FAIL'})</span>
                        </div>
                        {ED_RUBRIC_ITEMS.map(item => (
                          <label key={item.key} style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 7, cursor: 'pointer', fontSize: 13 }}>
                            <input
                              type="checkbox"
                              checked={r[item.key] || false}
                              onChange={e => setRubrics(prev => ({ ...prev, [c.chart_id]: { ...prev[c.chart_id], [item.key]: e.target.checked } }))}
                            />
                            <span style={{ flex: 1 }}>{item.label}</span>
                            <span style={{ fontSize: 11, color: '#9ca3af' }}>{item.points} pts</span>
                          </label>
                        ))}
                        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 8 }}>
                          <span style={{ fontSize: 13, fontWeight: 600, minWidth: 80 }}>Rationale:</span>
                          <select
                            value={r.rationale_tier}
                            onChange={e => setRubrics(prev => ({ ...prev, [c.chart_id]: { ...prev[c.chart_id], rationale_tier: e.target.value } }))}
                            style={{ padding: '5px 8px', borderRadius: 6, border: '1px solid #e5e7eb', fontSize: 13, cursor: 'pointer' }}
                          >
                            <option value="acceptable">Acceptable (5 pts)</option>
                            <option value="needs_improvement">Needs Improvement (3 pts)</option>
                            <option value="not_acceptable">Not Acceptable (0 pts)</option>
                          </select>
                        </div>
                        <div style={{ marginTop: 8 }}>
                          <input
                            style={{ width: '100%', padding: '7px 10px', border: '1px solid #e5e7eb', borderRadius: 6, fontSize: 13, boxSizing: 'border-box' as const }}
                            placeholder="Trainer note (optional)"
                            value={r.trainer_note}
                            onChange={e => setRubrics(prev => ({ ...prev, [c.chart_id]: { ...prev[c.chart_id], trainer_note: e.target.value } }))}
                          />
                        </div>
                        <button
                          onClick={() => submitRubric(reviewData.session_id, c.chart_id)}
                          disabled={scoring === c.chart_id}
                          style={{ marginTop: 10, padding: '7px 18px', background: '#7c3aed', color: '#fff', border: 'none', borderRadius: 8, cursor: 'pointer', fontWeight: 700, fontSize: 13, opacity: scoring === c.chart_id ? 0.7 : 1 }}
                        >
                          {scoring === c.chart_id ? 'Saving…' : c.ed_scored ? 'Update Score' : 'Save Score'}
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              )
            }

            // IP / OP view
            // A flagged chart has no total until the DRG is decided, so a
            // missing total alone no longer means "no answer key".
            const noAK = c.total_score === null && c.pass_fail === null && !c.drg_flag
            const hasDRG = c.drg_flag && !noAK
            const drgDone = c.drg_reviewed
            const borderColor = noAK ? '#fed7aa' : hasDRG && !drgDone ? '#fca5a5' : '#e5e7eb'
            const bg = noAK ? '#fffbeb' : hasDRG && !drgDone ? '#fff5f5' : '#fff'
            return (
              <div key={i} style={{ border: `1px solid ${borderColor}`, borderRadius: 10, padding: '12px 16px', background: bg }}>
                <div style={{ marginBottom: 8 }}>
                <ReviewHeader chartNumber={c.chart_number}
                  score={noAK ? null : c.total_score} passFail={noAK ? null : c.pass_fail}
                  flagged={c.flagged}>
                  {noAK && <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 6, background: '#fef3c7', color: '#b45309' }}>⚠ No Answer Key</span>}
                  {hasDRG && !drgDone && <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 6, background: '#fee2e2', color: '#b91c1c' }}>⚑ DRG Review Needed</span>}
                  {hasDRG && drgDone && (c.drg_override === 'Y'
                    ? <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 6, background: '#fef2f2', color: '#b91c1c' }}>DRG wrong · decided</span>
                    : <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 6, background: '#ecfdf5', color: '#047857' }}>DRG correct · decided</span>)}
                  {c.query_flag && !c.query_reviewed && <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 6, background: '#fef3c7', color: '#b45309' }}>⚑ Query Review Needed</span>}
                  {c.query_flag && c.query_reviewed && <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 6, background: '#ecfdf5', color: '#047857' }}>✓ Query Reviewed</span>}
                </ReviewHeader>
                </div>
                {noAK ? (
                  <div style={{ fontSize: 12, color: '#92400e' }}>
                    <div>Coder submitted: PDx <code>{c.pdx_submitted || '—'}</code> — no answer key uploaded for this chart, grading was skipped.</div>
                    <div style={{ marginTop: 6, fontSize: 11, color: '#78350f' }}>Upload an answer key for this chart, then use the <strong>↻ Re-grade</strong> button on the session row to rescore.</div>
                  </div>
                ) : (
                  <>
                    {/* Every line, right and wrong, classified by section —
                        for E/M that is level, diagnoses, CPT, then COPA / Data
                        Review / Risk element by element. */}
                    <DpoStrip dpo={c.dpo} />
                    <SubmissionReview review={c.review} />
                    {/* The grader's own lines only when the review could not
                        be built for this result — otherwise every fact they
                        carry is already on a review row (CR-011-Nov). */}
                    {!c.review && c.feedback?.length > 0 && (
                      <details open style={{ marginTop: 8 }}>
                        <summary style={{ fontSize: 12, fontWeight: 600, color: '#6b7280', cursor: 'pointer' }}>Scoring notes</summary>
                        <GradingFeedback
                          feedback={c.feedback}
                          sdxKey={c.sdx_answer_key}
                          pdxKey={c.pdx_answer_key ? [{ code: c.pdx_answer_key }] : []}
                          describe={describeFromReview(c.review)}
                        />
                      </details>
                    )}
                    {hasDRG && (
                      <div style={{ marginTop: 10, padding: '10px 12px', background: drgDone ? '#f0fdf4' : '#fff1f2', borderRadius: 8, border: `1px solid ${drgDone ? '#bbf7d0' : '#fecaca'}` }}>
                        <div style={{ fontSize: 12, fontWeight: 700, color: drgDone ? '#059669' : '#dc2626', marginBottom: 6 }}>
                          {drgDone ? '✓ DRG decided' : '⚑ DRG review needed — score pending'}
                        </div>
                        <div style={{ fontSize: 11, color: '#6b7280', marginBottom: 8 }}>
                          {drgDone
                            ? (c.drg_override === 'Y'
                                ? `DRG wrong — DRG earns 0 points.${c.drg_reviewed_by ? ` Decided by ${c.drg_reviewed_by}.` : ''}`
                                : `DRG correct — DRG earns its points.${c.drg_reviewed_by ? ` Decided by ${c.drg_reviewed_by}.` : ''}`)
                            : 'The coding differs from the key in a way that can move the DRG. The chart has no score, and is left out of averages, until you decide.'}
                        </div>
                        {(!drgDone || drgChanging === c.chart_id) && (
                          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
                            <div style={{ fontSize: 12, fontWeight: 700, color: '#374151', marginRight: 4 }}>Is the coder's DRG correct?</div>
                            <button
                              style={{ padding: '6px 18px', background: '#059669', color: '#fff', border: 'none', borderRadius: 6, fontSize: 12, fontWeight: 700, cursor: drgSaving === c.chart_id ? 'wait' : 'pointer', opacity: drgSaving === c.chart_id ? 0.7 : 1 }}
                              disabled={drgSaving === c.chart_id}
                              onClick={() => submitDrgReview(reviewData.session_id, c.chart_id, false)}
                            >
                              DRG correct
                            </button>
                            <button
                              style={{ padding: '6px 18px', background: '#dc2626', color: '#fff', border: 'none', borderRadius: 6, fontSize: 12, fontWeight: 700, cursor: drgSaving === c.chart_id ? 'wait' : 'pointer', opacity: drgSaving === c.chart_id ? 0.7 : 1 }}
                              disabled={drgSaving === c.chart_id}
                              onClick={() => submitDrgReview(reviewData.session_id, c.chart_id, true)}
                            >
                              DRG wrong (0 pts)
                            </button>
                            {drgDone && (
                              <button style={{ background: 'none', border: 'none', color: '#6b7280', fontSize: 12, cursor: 'pointer', textDecoration: 'underline' }}
                                onClick={() => setDrgChanging(null)}>Cancel</button>
                            )}
                          </div>
                        )}
                        {drgDone && drgChanging !== c.chart_id && (
                          <button style={{ background: 'none', border: 'none', padding: 0, color: '#2563eb', fontSize: 12, cursor: 'pointer', textDecoration: 'underline' }}
                            onClick={() => setDrgChanging(c.chart_id)}>Change decision</button>
                        )}
                      </div>
                    )}
                  </>
                )}
                {c.query_flag && (
                  <div style={{ marginTop: 10, padding: '10px 12px', borderRadius: 8,
                                background: c.query_reviewed ? '#f0fdf4' : '#fffbeb',
                                border: `1px solid ${c.query_reviewed ? '#bbf7d0' : '#fde68a'}` }}>
                    <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 6,
                                  color: c.query_reviewed ? '#059669' : '#b45309' }}>
                      {c.query_reviewed ? '✓ Query Reviewed' : '⚑ Physician Query — Review Required'}
                    </div>
                    <div style={{ fontSize: 12, color: '#374151', background: '#fff', border: '1px solid #e5e7eb',
                                  borderRadius: 6, padding: '8px 10px', marginBottom: 8, whiteSpace: 'pre-wrap' }}>
                      {c.coder_notes || <span style={{ color: '#9ca3af' }}>No query text recorded.</span>}
                    </div>
                    {c.query_reviewed ? (
                      <div style={{ fontSize: 11, color: '#6b7280' }}>
                        {QUERY_VERDICT_LABELS[c.query_verdict || ''] || c.query_verdict}
                        {c.query_reviewed_by ? ` — ${c.query_reviewed_by}` : ''}
                        {c.query_trainer_note ? <div style={{ marginTop: 4, fontStyle: 'italic' }}>{c.query_trainer_note}</div> : null}
                      </div>
                    ) : (
                      <>
                        <div style={{ fontSize: 11, color: '#6b7280', marginBottom: 8 }}>
                          Was this query warranted, and is it well framed? This decision is recorded for
                          coaching — it does not change the chart score.
                        </div>
                        <textarea
                          style={{ width: '100%', boxSizing: 'border-box', height: 54, resize: 'vertical',
                                   fontSize: 12, fontFamily: 'system-ui, sans-serif', padding: '7px 9px',
                                   border: '1px solid #e5e7eb', borderRadius: 6, marginBottom: 8 }}
                          placeholder="Feedback for the coder (optional)…"
                          value={queryNotes[c.chart_id] || ''}
                          onChange={e => setQueryNotes(p => ({ ...p, [c.chart_id]: e.target.value }))}
                        />
                        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                          {QUERY_VERDICT_OPTIONS.map(o => (
                            <button
                              key={o.value}
                              disabled={querySaving === c.chart_id}
                              onClick={() => submitQueryReview(reviewData.session_id, c.chart_id, o.value)}
                              style={{ padding: '6px 14px', background: o.color, color: '#fff', border: 'none',
                                       borderRadius: 6, fontSize: 12, fontWeight: 700,
                                       cursor: querySaving === c.chart_id ? 'wait' : 'pointer',
                                       opacity: querySaving === c.chart_id ? 0.7 : 1 }}
                            >
                              {o.label}
                            </button>
                          ))}
                        </div>
                      </>
                    )}
                  </div>
                )}
                {c.coder_notes && !c.query_flag && (
                  <div style={{ marginTop: 6, fontSize: 12, color: '#6b7280', fontStyle: 'italic' }}>Notes: {c.coder_notes}</div>
                )}
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}
