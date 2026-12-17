import { useCallback, useEffect, useRef, useState } from 'react'
import toast from 'react-hot-toast'
import {
  AlertTriangle, CheckSquare, ChevronDown, ChevronLeft, ChevronRight, Copy,
  Download, Eye, FileSearch, FileText, Loader, Plus, RefreshCw, Search, Shuffle, Square,
  Unlock, Upload, X,
} from 'lucide-react'
import { AuditReview } from './AuditReview'
import {
  closeAuditBatch, createAuditBatch, forceCloseAuditBatch, getAuditableCharts, getAuditBatch,
  getAuditPlantings,
  downloadAuditBatchReportPdf, downloadAuditBatchResults, listAuditBatches, regenerateAssignment,
  addAuditorsToBatch, releaseAuditSession, reissueAuditSession, reopenAuditBatch, runAuditAllocation,
  releaseAuditResults, withdrawAuditResults,
} from '../../api/auditorApi'
import {
  downloadAuditBatchList, downloadCoderListTemplate, setAuditBatchDpo, getPoolPreview, parseCoderList, searchCharts,
} from '../../api'
import { CoderPicker } from '../../components/CoderPicker'
import { AddLatePerson } from '../../components/AddLatePerson'
import { SessionActivity } from '../../components/SessionActivity'
import { JoinPanel } from '../../components/JoinPanel'
import { ReleaseResults } from '../../components/ReleaseResults'
import { DIFFICULTIES } from '../practicelab/shared'
import s from './styles'
import { AUDITABLE } from './constants'


const MODES = [
  { key: 'auto', name: 'Automatic', blurb: 'The system decides the mix, the charts and the errors.' },
  { key: 'guided', name: 'Guided', blurb: 'You set how many of each type; the system picks which charts.' },
  { key: 'manual', name: 'Hand-picked', blurb: 'You choose the charts. The system still builds the errors.' },
]

type View = 'list' | 'create' | 'detail'

type StatusFilter = 'open' | 'closed' | 'all'

/**
 * Ageing groups, matching the coder batch home. A flat newest-first list looks
 * fine at a dozen batches and becomes unreadable at a hundred; grouping by
 * when something was created is how a trainer actually thinks about their
 * work in progress.
 */
const GROUP_ORDER = ['This Week', 'Last Week', 'This Month', 'Older']

function ageGroup(created?: string) {
  if (!created) return 'Older'
  const d = new Date(created)
  const now = new Date()
  const diff = Math.floor((now.getTime() - d.getTime()) / 86400000)
  const daysToMonday = (now.getDay() + 6) % 7
  if (diff <= daysToMonday) return 'This Week'
  if (diff <= daysToMonday + 7) return 'Last Week'
  if (diff <= now.getDate() - 1) return 'This Month'
  return 'Older'
}

/**
 * The descriptions behind one planted error.
 *
 * Silent when nothing is known — CPT is never described here, and an
 * environment without the code sets shows the plantings exactly as before.
 */
function PlantingCodes({ codes }: { codes?: any }) {
  if (!codes) return null
  const parts: string[] = []
  const correct = codes.correct
  const claim = codes.claim
  if (correct?.description) parts.push(correct.description)
  if (correct?.cc_mcc && correct.cc_mcc !== 'Neither') parts.push(correct.cc_mcc)
  const axes = correct?.pcs || {}
  for (const key of ['root_operation', 'approach', 'device']) {
    if (axes[key]) parts.push(axes[key])
  }
  if (!parts.length && !claim?.description) return null
  return (
    <div style={{ fontSize: 11, color: '#9ca3af', marginLeft: 10, marginTop: 1 }}>
      {parts.join(' · ')}
      {claim?.description && correct?.description
        && claim.description !== correct.description
        ? ` — planted as: ${claim.description}` : ''}
    </div>
  )
}

export function AuditBatches({ trainer }: { trainer: string }) {
  const [view, setView] = useState<View>('list')
  const [batches, setBatches] = useState<Record<string, any>[]>([])
  const [selected, setSelected] = useState<number | null>(null)
  const [reviewSession, setReviewSession] = useState<number | null>(null)
  // Open by default — closed batches are the record, not the work.
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('open')
  // Groups start collapsed, so the page opens as a short index rather than a
  // wall of rows.
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})
  const [search, setSearch] = useState('')
  const [total, setTotal] = useState(0)
  const [limit, setLimit] = useState(50)
  // Counts describe every batch, not the loaded page. Counting loaded rows
  // told a trainer there were no closed batches whenever they fell past the
  // first page.
  const [counts, setCounts] = useState({ open: 0, closed: 0, all: 0 })

  // Search runs on the server, so a few letters reach batches that were never
  // loaded. Debounced, because it fires on every keystroke.
  const load = useCallback(async () => {
    try {
      const r = await listAuditBatches({
        search: search.trim() || undefined,
        status: statusFilter === 'all' ? undefined
          : statusFilter === 'open' ? 'Open' : 'Closed',
        limit,
      })
      setBatches(r.batches)
      setTotal(r.total)
      setCounts(r.counts)
    } catch { toast.error('Could not load audit batches') }
  }, [search, limit, statusFilter])

  useEffect(() => {
    const t = setTimeout(load, search ? 250 : 0)
    return () => clearTimeout(t)
  }, [load, search])

  if (view === 'create') {
    return <CreateAuditBatch trainer={trainer}
      onDone={id => { load(); setSelected(id); setView('detail') }}
      onCancel={() => setView('list')} />
  }
  // A review sits on top of its batch, so closing it returns to the batch the
  // trainer opened it from rather than all the way out to the list.
  if (reviewSession !== null) {
    return <AuditReview sessionId={reviewSession} onBack={() => setReviewSession(null)} />
  }
  if (view === 'detail' && selected !== null) {
    return <AuditBatchDetail batchId={selected} trainer={trainer}
      onBack={() => { load(); setView('list') }}
      onReview={setReviewSession} />
  }

  const sorted = [...batches].sort((a, b) =>
    String(b.created_at || '').localeCompare(String(a.created_at || ''))
    || (Number(b.id) - Number(a.id)))

  // Status and search are applied by the server, so the page is already the
  // right set — only the ageing grouping happens here.
  const filtered = sorted

  const groups = GROUP_ORDER
    .map(label => ({ label, items: filtered.filter(b => ageGroup(b.created_at as string) === label) }))
    .filter(g => g.items.length)

  const TABS: { key: StatusFilter; label: string; count: number; color: string; bg: string }[] = [
    { key: 'open', label: 'Open', count: counts.open, color: '#1d4ed8', bg: '#eff6ff' },
    { key: 'closed', label: 'Closed', count: counts.closed, color: '#15803d', bg: '#f0fdf4' },
    { key: 'all', label: 'All', count: counts.all, color: '#374151', bg: '#f8fafc' },
  ]

  return (
    <div>
      <div style={s.rowBetween}>
        <div style={s.h1}>Audit Batches</div>
        <button style={s.primaryBtn} onClick={() => setView('create')}>
          <Plus size={15} /> New Audit Batch
        </button>
      </div>

      <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 16, flexWrap: 'wrap' }}>
        {TABS.map(t => {
          const on = statusFilter === t.key
          return (
            <button key={t.key} onClick={() => setStatusFilter(t.key)}
              style={{
                display: 'flex', alignItems: 'center', gap: 7, padding: '6px 13px',
                borderRadius: 8, cursor: 'pointer', fontSize: 12.5, fontWeight: 600,
                border: `1px solid ${on ? t.color : '#e5e7eb'}`,
                background: on ? t.bg : '#fff', color: on ? t.color : '#6b7280',
              }}>
              {t.label}
              <span style={{ fontSize: 11, fontWeight: 700, opacity: 0.8 }}>{t.count}</span>
            </button>
          )
        })}
        {/* The control that created a state has to be able to undo it. This
            had no clear action anywhere: not on the field, and not in the
            empty state below, so a search that matched nothing left you
            retyping or reloading. */}
        <div style={{ marginLeft: 'auto', position: 'relative', display: 'flex', alignItems: 'center' }}>
          <input style={{ ...s.input, width: 220, paddingRight: search ? 28 : undefined }}
            placeholder="Search by name or specialty…"
            value={search} onChange={e => setSearch(e.target.value)} />
          {search && (
            <button
              title="Clear search"
              onClick={() => setSearch('')}
              style={{
                position: 'absolute', right: 6, display: 'flex', alignItems: 'center',
                background: 'none', border: 'none', cursor: 'pointer', color: '#9ca3af', padding: 2,
              }}>
              <X size={13} />
            </button>
          )}
        </div>
        <button style={s.ghostBtn} title="Export this list to Excel — current filters, all matching rows"
          onClick={() => downloadAuditBatchList({
            search: search.trim() || undefined,
            status: statusFilter === 'all' ? undefined : statusFilter === 'open' ? 'Open' : 'Closed',
          }).catch((e: any) => toast.error(e?.message || 'Export failed'))}>
          <Download size={13} /> Export to Excel
        </button>
      </div>

      {filtered.length === 0 ? (
        <div style={s.empty}>
          {counts.all === 0 ? 'No audit batches yet.'
            : search.trim()
              ? `No batches match "${search.trim()}".`
              : `No ${statusFilter === 'all' ? '' : statusFilter} batches.`}
          {search.trim() && (
            <div style={{ marginTop: 10 }}>
              <button style={{ ...s.outlineBtn, fontSize: 12 }} onClick={() => setSearch('')}>
                Clear search
              </button>
            </div>
          )}
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 16 }}>
          {groups.map(({ label, items }) => {
            // Everything used to be collapsed on arrival, so the default view
            // of this screen was a stack of headers and no batches at all.
            // The newest non-empty group opens by default; `groups` has already
            // dropped the empty ones, so groups[0] is whichever category is
            // actually the most recent one — This Week, or This Month, or
            // Older if that is all there is. An explicit toggle still wins,
            // which is why this reads `undefined` rather than falsy.
            const isCollapsed = collapsed[label] !== undefined
              ? collapsed[label]
              : label !== groups[0]?.label
            return (
              <div key={label}>
                <button style={s.groupHead}
                  onClick={() => setCollapsed(p => ({ ...p, [label]: p[label] === false }))}>
                  {isCollapsed ? <ChevronRight size={14} color="#9ca3af" />
                    : <ChevronDown size={14} color="#9ca3af" />}
                  <span style={{ fontSize: 12, fontWeight: 700, color: '#6b7280' }}>{label}</span>
                  <span style={s.groupCount}>{items.length}</span>
                  <span style={{ flex: 1, height: 1, background: '#f3f4f6' }} />
                </button>
                {!isCollapsed && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginBottom: 4 }}>
                    {items.map(b => (
                      // A row that holds a button cannot itself be a <button>
                      // (nested buttons are invalid), so it is a row with
                      // button behaviour: click, Enter or Space opens it.
                      <div key={b.id as number} style={{ ...s.listRow, cursor: 'pointer', boxSizing: 'border-box' }}
                        role="button" tabIndex={0}
                        onClick={() => { setSelected(b.id as number); setView('detail') }}
                        onKeyDown={e => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault(); setSelected(b.id as number); setView('detail')
                          }
                        }}>
                        <span style={{ fontWeight: 700, fontSize: 14 }}>{b.name as string}</span>
                        <span style={s.tag}>{b.specialty as string}</span>
                        <span style={{
                          ...s.tag,
                          background: b.status === 'Open' ? '#eff6ff' : '#f3f4f6',
                          color: b.status === 'Open' ? '#1d4ed8' : '#6b7280',
                        }}>{b.status as string}</span>
                        {/* "Nd open" duplicated the date grouping these rows
                            already sit under, and the auditor count is a
                            detail-view fact. What a trainer scanning this list
                            actually wants is whether there is anything left to
                            do, which is one number, not three. */}
                        <span style={{ marginLeft: 'auto', fontSize: 12, color: '#6b7280' }}>
                          {b.scored as number} of {b.assigned as number} scored
                        </span>
                        {/* The same Report button as the PracticeLab batch list.
                            Disabled with a reason rather than hidden when nothing
                            is scored: the PDF is built from scored results. */}
                        <button
                          title={(b.scored as number) > 0
                            ? `Audit batch performance report — ${b.scored} scored`
                            : 'No scored results yet — nothing to report on'}
                          disabled={!((b.scored as number) > 0)}
                          onClick={async e => {
                            e.stopPropagation()
                            try { await downloadAuditBatchReportPdf(b.id as number) }
                            catch { toast.error(`No report could be generated for ${b.name}`) }
                          }}
                          onKeyDown={e => e.stopPropagation()}
                          style={{
                            display: 'inline-flex', alignItems: 'center', gap: 5, flexShrink: 0,
                            padding: '4px 10px', borderRadius: 6, fontSize: 12, fontWeight: 600,
                            border: '1px solid', background: '#fff',
                            ...((b.scored as number) > 0
                              ? { color: '#be185d', borderColor: '#fbcfe8', cursor: 'pointer' }
                              : { color: '#d1d5db', borderColor: '#f3f4f6', cursor: 'not-allowed' }),
                          }}
                        >
                          <FileText size={13} /> Report
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )
          })}
          {batches.length < total && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 10 }}>
              <button style={s.outlineBtn} onClick={() => setLimit(l => l + 50)}>
                Show more
              </button>
              <span style={{ fontSize: 12, color: '#9ca3af' }}>
                Showing {batches.length} of {total}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ── create ───────────────────────────────────────────────────────────────────

function CreateAuditBatch({ trainer, onDone, onCancel }: {
  trainer: string; onDone: (id: number) => void; onCancel: () => void
}) {
  const [name, setName] = useState('')
  const [specialty, setSpecialty] = useState('IP-DRG')
  const [categories, setCategories] = useState('')
  const [difficulties, setDifficulties] = useState<string[]>([])
  const [chartsPer, setChartsPer] = useState(5)
  const [mode, setMode] = useState('guided')
  const [cleanShare, setCleanShare] = useState(30)
  const [quotaClean, setQuotaClean] = useState(2)
  const [quotaManual, setQuotaManual] = useState(1)
  const [quotaAuto, setQuotaAuto] = useState(2)
  const [tier, setTier] = useState('')
  const [busy, setBusy] = useState(false)
  const [showResults, setShowResults] = useState(false)
  const [useDpo, setUseDpo] = useState(false)

  // Roster entry mirrors the coder batch screen exactly — same picker, same
  // Quick Add / Upload List toggle, same Excel template. Auditors and coders
  // are the same people in the same directory, so a second way of entering
  // them would only invite two spellings of one person.
  const [auditors, setAuditors] = useState<{ name: string; emp_id: string }[]>([])
  const [rosterMode, setRosterMode] = useState<'quick' | 'upload'>('quick')
  const [quickRow, setQuickRow] = useState({ name: '', emp_id: '' })
  const [parsing, setParsing] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const [pool, setPool] = useState<{ total_matching: number; with_answer_key: number } | null>(null)

  useEffect(() => {
    getPoolPreview(specialty, categories.trim() || undefined,
                   difficulties.join(',') || undefined)
      .then(setPool).catch(() => setPool(null))
  }, [specialty, categories, difficulties])

  function addQuick() {
    const name = quickRow.name.trim()
    const emp_id = quickRow.emp_id.trim()
    if (!name || !emp_id) return toast.error('Enter both name and Emp ID')
    if (auditors.some(a => a.emp_id === emp_id)) return toast.error('Emp ID already added')
    setAuditors(prev => [...prev, { name, emp_id }])
    setQuickRow({ name: '', emp_id: '' })
  }

  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    setParsing(true)
    try {
      const parsed = await parseCoderList(file)
      setAuditors(parsed)
      if (!parsed.length) {
        toast.error('No usable rows found — check that Name and Emp ID are both filled in below the header row')
      } else {
        toast.success(`${parsed.length} auditor(s) loaded`)
      }
    } catch (err) {
      const e2 = err as { response?: { data?: { detail?: string } } }
      toast.error(e2?.response?.data?.detail || 'Failed to parse the list')
    } finally {
      setParsing(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const guidedTotal = quotaClean + quotaManual + quotaAuto
  // A chart with no answer key has no truth to introduce errors in, so it is
  // excluded from the pool rather than assigned clean.
  const gradable = pool?.with_answer_key ?? 0
  const needed = auditors.length * chartsPer
  const shortfall = Math.max(0, needed - gradable)

  async function create() {
    if (!name.trim()) return toast.error('Name the batch')
    if (mode === 'guided') {
      if (guidedTotal > chartsPer) {
        return toast.error(
          `Those add up to ${guidedTotal} charts but each auditor gets ${chartsPer}. ` +
          `Clean is filled first, so the rest would be dropped.`)
      }
    }
    if (mode !== 'auto') {
      if (quotaClean >= chartsPer) {
        return toast.error(
          'Leave at least one chart carrying errors, or the session can only ' +
          'measure whether they left it alone.')
      }
    }
    if (!auditors.length) return toast.error('Add at least one auditor')
    setBusy(true)
    try {
      const res = await createAuditBatch({
        name: name.trim(), specialty,
        categories: categories.split(',').map(c => c.trim()).filter(Boolean),
        difficulties,
        charts_per_auditor: chartsPer, auditors, created_by: trainer,
        allocation_mode: mode, clean_share: cleanShare,
        // Guided is the only mode that sets the authored/generated split: it
        // is the mode where the system picks the charts, so it can pick to
        // meet a number. Hand-picked sends the clean count alone — the split
        // there is decided by which charts the trainer selects, and asking for
        // three authored when only one picked chart has a version is a request
        // nothing can satisfy.
        quota_clean: mode === 'auto' ? null : quotaClean,
        quota_manual: mode === 'guided' ? quotaManual : null,
        quota_auto: mode === 'guided' ? quotaAuto : null,
        difficulty_tier: tier || null,
        show_results_to_auditor: showResults,
        use_dpo: useDpo,
      })
      if (res.warning) toast(res.warning, { icon: '⚠️', duration: 6000 })
      toast.success('Audit batch created')
      onDone(res.batch_id)
    } catch (e) {
      const err = e as { response?: { data?: { detail?: string } } }
      toast.error(err?.response?.data?.detail || 'Could not create the batch')
    }
    setBusy(false)
  }

  return (
    <div style={{ maxWidth: 760 }}>
      <button style={s.backBtn} onClick={onCancel}><ChevronLeft size={14} /> Back</button>
      <div style={s.h1}>New Audit Batch</div>

      {/* Same grid, same controls, same wording as the coder batch form.
          Categories are free text per chart, so they are typed comma-separated
          rather than picked from a list; difficulties are a fixed set of three,
          so they are chips. Getting that round the wrong way was the tell that
          this screen had been written without reading the other one. */}
      <div style={s.formGrid}>
        <div style={s.formGroup}>
          <label style={s.label}>Batch Name *</label>
          <input style={s.input} value={name} onChange={e => setName(e.target.value)}
            placeholder="e.g. IP-DRG Audit — August Wave 1" />
        </div>
        <div style={s.formGroup}>
          <label style={s.label}>Specialty *</label>
          <select style={s.select} value={specialty}
            onChange={e => setSpecialty(e.target.value)}>
            {AUDITABLE.map(x => <option key={x}>{x}</option>)}
          </select>
        </div>
        <div style={s.formGroup}>
          <label style={s.label}>
            Chart Pool — Category Filter <span style={s.hint}>(comma-separated)</span>
          </label>
          <input style={s.input} value={categories} placeholder="e.g. Sepsis, Cardiac, Trauma"
            onChange={e => setCategories(e.target.value)} />
        </div>
        <div style={s.formGroup}>
          <label style={s.label}>Chart Pool — Difficulty Filter</label>
          <div style={s.chipRow}>
            {DIFFICULTIES.map(d => (
              <button key={d} style={difficulties.includes(d) ? s.chipActive : s.chip}
                onClick={() => setDifficulties(p => p.includes(d) ? p.filter(x => x !== d) : [...p, d])}>
                {d}
              </button>
            ))}
            <span style={s.hint}>None = all</span>
          </div>
        </div>
        <div style={s.formGroup}>
          <label style={s.label}>
            Charts per Auditor <span style={s.hint}>(overridable per cycle)</span>
          </label>
          <input type="number" min={1} max={20} style={{ ...s.input, width: 80 }}
            value={chartsPer}
            onChange={e => setChartsPer(parseInt(e.target.value) || 1)} />
        </div>
        <div style={s.formGroup}>
          <label style={s.label}>
            Error Difficulty <span style={s.hint}>(how hard the errors are to spot)</span>
          </label>
          <select style={s.select} value={tier} onChange={e => setTier(e.target.value)}>
            <option value="">Balanced</option>
            <option value="foundational">Foundational</option>
            <option value="intermediate">Intermediate</option>
            <option value="advanced">Advanced</option>
          </select>
        </div>
      </div>

      <Field label="How charts are chosen">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {MODES.map(m => (
            <button key={m.key} onClick={() => setMode(m.key)}
              style={{ ...s.modeCard, ...(mode === m.key ? s.modeCardOn : {}) }}>
              <div style={{ fontWeight: 700, fontSize: 13 }}>{m.name}</div>
              <div style={{ fontSize: 12, color: '#6b7280' }}>{m.blurb}</div>
            </button>
          ))}
        </div>
      </Field>

      {mode === 'guided' ? (
        <Field label="How many of each, per auditor">
          <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end', flexWrap: 'wrap' }}>
            <Num label="Clean" value={quotaClean} onChange={setQuotaClean} />
            <Num label="Yours" value={quotaManual} onChange={setQuotaManual} />
            <Num label="System" value={quotaAuto} onChange={setQuotaAuto} />
            <span style={{ fontSize: 12,
                           color: guidedTotal > chartsPer ? '#dc2626'
                             : guidedTotal === chartsPer ? '#059669' : '#d97706' }}>
              {guidedTotal} of {chartsPer}
              {guidedTotal > chartsPer
                && ' — too many; clean is filled first and the rest would be dropped'}
              {guidedTotal < chartsPer && ` — the remaining ${chartsPer - guidedTotal} will be system-generated`}
            </span>
          </div>
          <div style={s.note}>
            "Yours" means a chart whose errors you authored in Audit Keys. The system
            picks charts to meet these numbers, and tells you if the pool cannot.
          </div>
        </Field>
      ) : mode === 'manual' ? (
        <Field label="How many come up clean, per auditor">
          <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end', flexWrap: 'wrap' }}>
            <Num label="Clean" value={quotaClean} onChange={setQuotaClean} />
            <span style={{ fontSize: 12,
                           color: quotaClean >= chartsPer ? '#dc2626' : '#6b7280' }}>
              of {chartsPer}
              {quotaClean >= chartsPer
                && ' — every chart cannot be clean; leave at least one with something to find'}
            </span>
          </div>
          <div style={s.note}>
            This is the only number to set here. You choose the charts themselves after
            the batch is created, and that choice decides the rest: a picked chart with
            errors you authored uses them, and one without gets system-generated errors.
            Asking for a count of each would be a request the charts you pick may not be
            able to meet.
          </div>
        </Field>
      ) : (
        <Field label="Share of charts with nothing wrong">
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <input type="range" min={0} max={90} step={10} value={cleanShare}
              onChange={e => setCleanShare(parseInt(e.target.value))} style={{ flex: 1, maxWidth: 260 }} />
            <span style={{ fontWeight: 700, fontSize: 14 }}>{cleanShare}%</span>
            <span style={{ fontSize: 12, color: '#6b7280' }}>
              {Math.floor(chartsPer * cleanShare / 100)} of {chartsPer} charts
            </span>
          </div>
          <div style={s.note}>
            Rounded down, so every session keeps at least one chart with something to find.
            Clean charts measure whether an auditor can leave a correct claim alone — they
            are drawn per auditor, and never the same chart numbers twice.
          </div>
        </Field>
      )}

      {pool && (
        <div style={{
          ...s.infoBox, marginBottom: 16,
          ...(shortfall > 0 ? { background: '#fffbeb', border: '1px solid #fde68a', color: '#92400e' } : {}),
        }}>
          <div>
            <strong>Pool preview:</strong> {pool.total_matching} matching chart(s)
            {' · '}{pool.with_answer_key} with answer keys
          </div>
          {gradable === 0 ? (
            <div style={{ color: '#dc2626', marginTop: 6, fontWeight: 600 }}>
              ⚠ No chart here has an answer key, so there is nothing to introduce errors in.
              Upload keys before running allocation.
            </div>
          ) : auditors.length === 0 ? (
            <div style={{ marginTop: 6, color: '#6b7280' }}>
              Add auditors below to see whether the pool covers them.
            </div>
          ) : shortfall > 0 ? (
            <div style={{ marginTop: 6, fontWeight: 600 }}>
              ⚠ Short by {shortfall}. {auditors.length} auditor{auditors.length === 1 ? '' : 's'} ×{' '}
              {chartsPer} chart{chartsPer === 1 ? '' : 's'} = <strong>{needed} needed</strong>,{' '}
              {gradable} available. Widen the filters or add keys — allocation will otherwise
              give everyone what it can and stop short.
            </div>
          ) : (
            <div style={{ marginTop: 6, color: '#15803d', fontWeight: 600 }}>
              ✓ {auditors.length} auditor{auditors.length === 1 ? '' : 's'} × {chartsPer}{' '}
              chart{chartsPer === 1 ? '' : 's'} = {needed} needed. Pool is sufficient.
            </div>
          )}
        </div>
      )}

      <div style={{ marginBottom: 16 }}>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5, cursor: 'pointer' }}>
          <input type="checkbox" checked={showResults}
            onChange={e => setShowResults(e.target.checked)} />
          Release results on submit
        </label>
        <div style={s.note}>
          Off: release later from the batch, once the sitting is over. Leave it off if you
          plan to reuse these charts soon, since the missed-error list describes what was
          in the chart.
        </div>
      </div>

      <div style={{ marginBottom: 16 }}>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5, cursor: 'pointer' }}>
          <input type="checkbox" checked={useDpo} onChange={e => setUseDpo(e.target.checked)} />
          Show auditors their Accuracy (DPO)
        </label>
        <div style={s.note}>
          The same switch a PracticeLab batch has. Accuracy (DPO) is always calculated — it is
          part of the Audit Score — this only decides whether auditors see it in their results.
        </div>
      </div>

      <div style={{ marginBottom: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
          <div style={s.label}>Auditors *</div>
          <div style={s.modeToggle}>
            <button style={rosterMode === 'quick' ? s.modeTabActive : s.modeTab}
              onClick={() => setRosterMode('quick')}>Quick Add</button>
            <button style={rosterMode === 'upload' ? s.modeTabActive : s.modeTab}
              onClick={() => setRosterMode('upload')}>Upload List</button>
          </div>
        </div>

        {rosterMode === 'quick' && (
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 8 }}>
            {/* Picking someone already in the directory carries their Emp ID
                across, so a new spelling does not fork the history they have. */}
            <div style={{ flex: 1 }}>
              <CoderPicker
                value={quickRow.name}
                width="100%"
                allowFreeText
                placeholder="Auditor name — search or type a new one"
                onSelect={(name, empId) =>
                  setQuickRow(r => ({ ...r, name, emp_id: empId || r.emp_id }))}
              />
            </div>
            <input style={{ ...s.input, width: 130 }} placeholder="Emp ID"
              value={quickRow.emp_id}
              onChange={e => setQuickRow(r => ({ ...r, emp_id: e.target.value }))}
              onKeyDown={e => e.key === 'Enter' && addQuick()} />
            <button style={s.ghostBtn} onClick={addQuick}>+ Add</button>
          </div>
        )}

        {rosterMode === 'upload' && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
            <button style={s.ghostBtn} onClick={downloadCoderListTemplate}>
              <Download size={15} /> Download Template
            </button>
            <label style={{ ...s.primaryBtn, opacity: parsing ? 0.6 : 1 }}>
              {parsing ? <><Loader size={14} /> Parsing…</> : <><Upload size={15} /> Upload Filled List</>}
              <input ref={fileRef} type="file" accept=".xlsx" style={{ display: 'none' }}
                onChange={handleUpload} disabled={parsing} />
            </label>
          </div>
        )}

        {auditors.length > 0 && (
          <>
            <div style={s.rosterTable}>
              <div style={s.rosterHeader}><span>Auditor Name</span><span>Emp ID</span><span /></div>
              {auditors.map((a, i) => (
                <div key={i} style={s.rosterRow}>
                  <span>{a.name}</span>
                  <span style={{ fontWeight: 700, color: '#9333ea' }}>{a.emp_id}</span>
                  <button style={s.removeRow}
                    onClick={() => setAuditors(prev => prev.filter((_, j) => j !== i))}>✕</button>
                </div>
              ))}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 8 }}>
              <span style={{ fontSize: 11, color: '#9ca3af' }}>
                {auditors.length} auditor{auditors.length !== 1 ? 's' : ''} ready
              </span>
              <button
                style={{ ...s.ghostBtn, fontSize: 12, padding: '4px 10px', color: '#dc2626', border: '1px solid #fca5a5' }}
                onClick={() => setAuditors([])}>Clear all</button>
            </div>
          </>
        )}
      </div>

      {/* Cancel sits beside the primary action as well as at the top, matching
          the coder batch screen — someone who has scrolled to the bottom of a
          long form should not have to scroll back up to abandon it. */}
      <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
        <button style={{ ...s.primaryBtn, opacity: busy ? 0.6 : 1 }} disabled={busy} onClick={create}>
          {busy ? 'Creating…' : 'Create Audit Batch'}
        </button>
        <button style={{ ...s.ghostBtn, opacity: busy ? 0.5 : 1 }} disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}

// ── detail ───────────────────────────────────────────────────────────────────

function AuditBatchDetail({ batchId, trainer, onBack, onReview }: {
  batchId: number; trainer: string; onBack: () => void
  onReview: (sessionId: number) => void
}) {
  const [batch, setBatch] = useState<any>(null)
  const [errors, setPlantings] = useState<any[]>([])
  const [showPlantings, setShowPlantings] = useState(false)
  // The QA list showed the first 200 silently. On a large batch that is a
  // partial review that looks like a complete one.
  const [errorLimit, setErrorLimit] = useState(100)
  const [plantingTotal, setPlantingTotal] = useState(0)
  const [busy, setBusy] = useState(false)
  // Two-step, like the coder screen: closing is the point at which results
  // become the record, so it is never one stray click away.
  // Hand-picked mode: the trainer chooses WHICH charts; the quotas still
  // decide the mix within them. Same picker as the coder allocation panel.
  const [picked, setPicked] = useState<Set<number>>(new Set())
  const [pinnedVersions, setPinnedVersions] = useState<Record<string, string>>({})
  // A cap, not a target. Left at 0 it follows the selection, so ticking six
  // charts gives every auditor those six — the coder screen's behaviour. A
  // trainer who wants a subset drawn from a wider selection types a number.
  const [maxOverride, setMaxOverride] = useState(0)
  // What this cycle hands each auditor. Left at 0 it follows the obvious
  // default: the charts you ticked in Hand-picked, the batch's own number
  // otherwise. Typing here changes THIS allocation only — the batch keeps its
  // setting, so cycle 1 can run at four and cycle 2 at six.
  const handPicked = batch?.allocation_mode === 'manual'
  const defaultPerAuditor = handPicked && picked.size > 0
    ? picked.size : (batch?.charts_per_auditor ?? 0)
  const maxPerAuditor = maxOverride > 0 ? maxOverride : defaultPerAuditor
  // Only meaningful in Guided — the other two modes leave the split to the
  // pool, so there is no stated total to contradict.
  const quotaTotal = (batch?.quota_clean || 0) + (batch?.quota_manual || 0)
    + (batch?.quota_auto || 0)
  const [hits, setHits] = useState<Record<string, any>[]>([])
  const [chartSearch, setChartSearch] = useState('')
  const [chartCat, setChartCat] = useState('')
  const [chartDiff, setChartDiff] = useState('')
  // The code list grows with the batch: past a dozen it gets a search, and it
  // always scrolls inside its own height rather than lengthening the page.
  const [codeSearch, setCodeSearch] = useState('')
  const [searching, setSearching] = useState(false)
  const [confirmingClose, setConfirmingClose] = useState(false)
  const [closing, setClosing] = useState(false)
  const [forcing, setForcing] = useState(false)
  const [forcePass, setForcePass] = useState('')
  const [forceReason, setForceReason] = useState('')
  const [reopenPass, setReopenPass] = useState('')

  const load = useCallback(async () => {
    try {
      setBatch(await getAuditBatch(batchId))
      const p = await getAuditPlantings(batchId, { limit: errorLimit })
      setPlantings(p.plantings)
      setPlantingTotal(p.total)
    } catch { toast.error('Could not load the batch') }
  }, [batchId, errorLimit])

  useEffect(() => { load() }, [load])

  async function findCharts() {
    setSearching(true)
    try {
      // Only charts that can actually be audited — same join the allocation
      // pool uses, so what you can pick is exactly what you can allocate.
      const res = await getAuditableCharts({
        specialty: batch.specialty,
        q: chartSearch.trim() || undefined,
        category: chartCat.trim() || undefined,
        difficulty: chartDiff || undefined,
      })
      setHits(res.charts)
    } catch { toast.error('Chart search failed') }
    setSearching(false)
  }

  async function allocate() {
    if (handPicked && picked.size === 0) {
      return toast.error('Pick at least one chart, or switch the batch to Guided')
    }
    const manualSetIds = Object.fromEntries(
      Object.entries(pinnedVersions)
        .filter(([chartId, setId]) => picked.has(Number(chartId)) && setId)
        .map(([chartId, setId]) => [Number(chartId), Number(setId)]),
    )
    setBusy(true)
    try {
      const res = await runAuditAllocation(batchId, {
        run_by: trainer,
        manual_chart_ids: handPicked ? Array.from(picked) : [],
        manual_set_ids: handPicked ? manualSetIds : {},
        // Sent for every mode, as the coder screen does. It used to be omitted
        // entirely, so the batch's creation-time number always won: picking
        // ten charts for a batch created at four handed each auditor a random
        // four of them, and no cycle could ever differ from any other.
        charts_per_auditor: maxPerAuditor,
      })
      toast.success(`Allocated ${res.charts_allocated} chart(s)`)
      ;(res.pool_notes || []).forEach((n: string) => toast(n, { icon: 'ℹ️', duration: 6000 }))
      load()
    } catch (e) {
      const err = e as { response?: { data?: { detail?: string } } }
      toast.error(err?.response?.data?.detail || 'Allocation failed')
    }
    setBusy(false)
  }

  async function reroll(assignmentId: number) {
    try {
      await regenerateAssignment(assignmentId, trainer)
      toast.success('Errors rerolled')
      load()
    } catch (e) {
      const err = e as { response?: { data?: { detail?: string } } }
      toast.error(err?.response?.data?.detail || 'Could not reroll')
    }
  }

  async function forceClose() {
    if (!forcePass.trim()) return toast.error('Passphrase required to force-close')
    if (!forceReason.trim()) return toast.error('A reason is required')
    setClosing(true)
    try {
      await forceCloseAuditBatch(batchId, trainer, forceReason, forcePass)
      toast.success('Batch force-closed')
      setForcing(false); setForcePass(''); setForceReason('')
      load()
    } catch (e) {
      const err = e as { response?: { data?: { detail?: string } } }
      toast.error(err?.response?.data?.detail || 'Could not force-close the batch')
    }
    setClosing(false)
  }

  async function close() {
    setClosing(true)
    try {
      await closeAuditBatch(batchId, trainer)
      toast.success('Batch closed')
      setConfirmingClose(false)
      load()
    } catch (e) {
      const err = e as { response?: { data?: { detail?: string } } }
      toast.error(err?.response?.data?.detail || 'Could not close the batch')
    }
    setClosing(false)
  }

  async function reopen() {
    if (!reopenPass.trim()) return toast.error('Passphrase required to reopen')
    try {
      await reopenAuditBatch(batchId, trainer, reopenPass)
      toast.success('Batch reopened')
      setReopenPass('')
      load()
    } catch (e) {
      const err = e as { response?: { data?: { detail?: string } } }
      toast.error(err?.response?.data?.detail || 'Could not reopen the batch')
    }
  }

  if (!batch) return <div style={s.empty}>Loading…</div>

  // Export is offered once there is something in it. Before that the file is
  // headers and nothing else, which reads as a broken export.
  const scoredCount = Object.values(batch.assignments || {})
    .flat().filter((a: any) => a.scored).length

  const codes = Object.values(batch.tokens_by_cycle || {}).flat() as any[]
  const cycleEntries = Object.entries(batch.tokens_by_cycle || {})
    .sort(([a], [b]) => Number(b) - Number(a))
  const cycleNumberById = Object.fromEntries((batch.allocation_cycles || [])
    .map((c: any) => [String(c.id), c.cycle_number]))
  const latestCycle = [...(batch.allocation_cycles || [])]
    .sort((a: any, b: any) => Number(b.cycle_number) - Number(a.cycle_number))[0]
  const assignmentRows = Object.values(batch.assignments || {}).flat() as any[]
  const assignedTotal = assignmentRows.length
  const openedTotal = assignmentRows.filter((a: any) => a.opened).length
  const pendingTotal = assignmentRows.filter((a: any) => !a.scored).length
  const cleanTarget = batch.allocation_mode === 'auto'
    ? `${batch.clean_share || 0}%`
    : String(batch.quota_clean || 0)
  const opportunityTarget = batch.allocation_mode === 'guided'
    ? `${(batch.quota_manual || 0) + (batch.quota_auto || 0)}`
    : batch.allocation_mode === 'manual'
      ? `${Math.max(0, maxPerAuditor - (batch.quota_clean || 0))}`
      : 'system'

  function copyAccessCode(c: any) {
    navigator.clipboard.writeText(c.token)
    toast.success('Copied')
  }

  async function releaseDevice(c: any) {
    if (!window.confirm(`Release the browser holding ${c.auditor_name}'s session?\n\n` +
      'Their drafts are kept; they can carry on from another browser. ' +
      'Do this only when they have asked — it is also how a second machine would get in.')) return
    try {
      await releaseAuditSession(c.session_id, trainer)
      toast.success(`Released — ${c.auditor_name} can open the session again`)
      load()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'Could not release the session')
    }
  }

  async function addLate(name: string, empId: string): Promise<boolean> {
    try {
      const out = await addAuditorsToBatch(batchId, [{ name, emp_id: empId }], trainer)
      if (out.skipped_duplicates.length) {
        toast.error(`${name} is already on this batch`)
        return false
      }
      const code = out.access_codes[0]
      toast.success(code ? `${name} added to the current cycle — code ${code.token}` : `${name} added to the roster`,
        { duration: 8000 })
      load()
      return true
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'Could not add the auditor')
      return false
    }
  }

  async function reissueCode(c: any) {
    if (!window.confirm(`Issue ${c.auditor_name} a new access code?\n\n` +
      'The current code stops working immediately. Their drafts and results are kept. Give them the new code.')) return
    try {
      const out = await reissueAuditSession(c.session_id, trainer)
      navigator.clipboard?.writeText(out.token).catch(() => {})
      toast.success(`New code for ${c.auditor_name}: ${out.token} (copied)`, { duration: 8000 })
      load()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'Could not reissue the code')
    }
  }

  const codeNeedle = codeSearch.trim().toLowerCase()
  const codeMatch = (c: any) => !codeNeedle ||
    `${c.auditor_name} ${c.emp_id || ''} ${c.token}`.toLowerCase().includes(codeNeedle)

  function copyAllAccessCodes() {
    const text = codes.map(c =>
      `${c.auditor_name}${c.emp_id ? ` (${c.emp_id})` : ''}\t${c.token}`).join('\n')
    navigator.clipboard.writeText(text)
    toast.success('All access codes copied')
  }

  return (
    <div>
      <button style={s.backBtn} onClick={onBack}><ChevronLeft size={14} /> All audit batches</button>
      <div style={s.rowBetween}>
        <div>
          <div style={s.h1}>{batch.name}</div>
          <div style={s.sub}>
            {batch.specialty} · {batch.auditors.length} auditor(s) · {batch.allocation_mode} ·{' '}
            {batch.status}
          </div>
          {/* PracticeLab's batch DPO switch, for auditors. Always calculated
              (it is half the Audit Score); this decides whether auditors see it. */}
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, marginTop: 6, fontSize: 12, color: '#374151', cursor: 'pointer' }}>
            <input type="checkbox" checked={!!batch.use_dpo}
              onChange={async e => {
                try { await setAuditBatchDpo(batchId, e.target.checked); await load() }
                catch { toast.error('Could not change the DPO setting') }
              }} />
            Show auditors their Accuracy (DPO)
          </label>
        </div>
        {batch.status === 'Open' && (
          <div style={s.actionRow}>
            <button style={{ ...s.primaryBtn, opacity: busy ? 0.6 : 1 }} disabled={busy} onClick={allocate}>
              <Shuffle size={15} /> {busy ? 'Allocating…' : 'Run Allocation'}
            </button>
            {scoredCount > 0 && (
              <>
                <button style={s.outlineBtn}
                  title="Audit batch performance report (PDF)"
                  onClick={async () => {
                    try { await downloadAuditBatchReportPdf(batchId) }
                    catch { toast.error('No PDF report could be generated for this audit batch') }
                  }}>
                  <FileSearch size={15} /> PDF report
                </button>
                <button style={s.outlineBtn}
                  title="Per-chart scores and every finding, as Excel (.xlsx)"
                  onClick={() => downloadAuditBatchResults(batchId)}>
                  <Download size={15} /> Export to Excel
                </button>
              </>
            )}
            {/* The button was disabled whenever anything was outstanding, with
                the reason only in a hover title — so it read as a button that
                does nothing. The count is on screen now, and there is a way
                through: refusing was previously the ONLY behaviour, which left
                a batch open forever when an auditor never sat their session. */}
            {batch.pending_scoring > 0 && !forcing ? (
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <span style={{ fontSize: 12, color: '#92400e' }}>
                  Cannot close — <strong>{batch.pending_scoring}</strong> assigned
                  chart{batch.pending_scoring === 1 ? '' : 's'} not yet submitted.
                </span>
                <button style={{ ...s.destructiveOutlineBtn, padding: '5px 12px', fontSize: 12 }}
                  onClick={() => setForcing(true)}>
                  Force close…
                </button>
              </div>
            ) : forcing ? (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap',
                            background: '#fff7ed', border: '1px solid #fed7aa',
                            borderRadius: 8, padding: '8px 12px' }}>
                <span style={{ fontSize: 12, color: '#92400e', fontWeight: 600 }}>
                  Closing with {batch.pending_scoring} unsubmitted. Scores become the record.
                </span>
                <input style={{ ...s.input, width: 210 }} value={forceReason}
                  placeholder="Reason (recorded on the batch)"
                  onChange={e => setForceReason(e.target.value)} />
                <input style={{ ...s.input, width: 150 }} type="password"
                  autoComplete="new-password" value={forcePass}
                  placeholder="Master passphrase"
                  onChange={e => setForcePass(e.target.value)} />
                <button style={{ ...s.destructiveBtn, padding: '5px 12px', fontSize: 12 }}
                  disabled={closing} onClick={forceClose}>
                  {closing ? 'Closing…' : 'Force close'}
                </button>
                <button style={{ ...s.outlineBtn, padding: '5px 12px', fontSize: 12 }}
                  onClick={() => { setForcing(false); setForcePass(''); setForceReason('') }}>
                  Cancel
                </button>
              </div>
            ) : !confirmingClose ? (
              <button style={s.destructiveOutlineBtn}
                title="Close this batch"
                onClick={() => setConfirmingClose(true)}>
                ✕ Close Batch
              </button>
            ) : (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, background: '#fff7ed',
                            border: '1px solid #fed7aa', borderRadius: 8, padding: '6px 12px' }}>
                <span style={{ fontSize: 12, color: '#92400e', fontWeight: 600 }}>
                  Close this batch? Scores become the record and cannot change.
                </span>
                <button style={{ ...s.destructiveBtn, padding: '5px 12px', fontSize: 12 }}
                  disabled={closing} onClick={close}>
                  {closing ? 'Closing…' : 'Yes, Close'}
                </button>
                <button style={{ ...s.outlineBtn, padding: '5px 12px', fontSize: 12 }}
                  onClick={() => setConfirmingClose(false)}>Cancel</button>
              </div>
            )}
          </div>
        )}
        {batch.status !== 'Open' && (
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            {scoredCount > 0 && (
              <button style={s.outlineBtn}
                title="Audit batch performance report (PDF)"
                onClick={async () => {
                  try { await downloadAuditBatchReportPdf(batchId) }
                  catch { toast.error('No PDF report could be generated for this audit batch') }
                }}>
                <FileSearch size={15} /> Report
              </button>
            )}
            <button style={s.outlineBtn}
              title="Per-chart scores and every finding, as Excel (.xlsx)"
              onClick={() => downloadAuditBatchResults(batchId)}>
              <Download size={15} /> Export to Excel
            </button>
            <input style={{ ...s.input, width: 170 }} type="password" placeholder="Passphrase"
              value={reopenPass} onChange={e => setReopenPass(e.target.value)} />
            <button style={s.outlineBtn} onClick={reopen}>Reopen Batch</button>
          </div>
        )}
      </div>

      {batch.status === 'Open' && (
        <Panel title="Next allocation">
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(145px, 1fr))',
                        gap: 10, marginBottom: 12 }}>
            <Metric label="Latest cycle" value={latestCycle ? `Cycle ${latestCycle.cycle_number}` : 'Not run'} />
            <Metric label="Assigned charts" value={assignedTotal} tone="#4f46e5" />
            <Metric label="Opened" value={openedTotal} tone="#d97706" />
            <Metric label="Pending score" value={pendingTotal} tone={pendingTotal ? '#dc2626' : '#059669'} />
            <Metric label="Clean target" value={cleanTarget} tone="#2563eb" />
            <Metric label="Opportunity target" value={opportunityTarget} tone="#7c3aed" />
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <label style={{ fontSize: 12, color: '#374151', fontWeight: 600 }}>
              {handPicked ? 'Max charts per auditor' : 'Charts per auditor'}
            </label>
            <input type="number" min={1} max={50} style={{ ...s.input, width: 80 }}
              value={maxPerAuditor}
              onChange={e => setMaxOverride(parseInt(e.target.value) || 0)} />
            {maxOverride > 0 && maxOverride !== defaultPerAuditor && (
              <button style={s.linkBtn} onClick={() => setMaxOverride(0)}>
                Reset to {defaultPerAuditor}
              </button>
            )}
            <span style={{ fontSize: 12, color: '#6b7280' }}>
              {handPicked
                ? (picked.size === 0
                    ? 'follows your selection below once you tick some charts'
                    : maxPerAuditor >= picked.size
                      ? `every auditor gets all ${picked.size} you picked`
                      : `each auditor draws ${maxPerAuditor} of the ${picked.size}, least-seen first`)
                : 'this cycle only — the batch keeps its own setting'}
              {!handPicked && ` (${batch.charts_per_auditor})`}
            </span>
          </div>
          {batch.allocation_mode === 'guided' && quotaTotal > 0
            && quotaTotal !== maxPerAuditor && (
            <div style={{ ...s.warnBox, marginTop: 10 }}>
              <AlertTriangle size={14} color="#d97706" style={{ flexShrink: 0, marginTop: 1 }} />
              <span>
                This batch's quotas add up to {quotaTotal} ({batch.quota_clean} clean,{' '}
                {batch.quota_manual} yours, {batch.quota_auto} system) but this cycle
                hands out {maxPerAuditor}. The clean quota is filled first, so the
                mix will not come out as the batch describes it.
              </span>
            </div>
          )}
        </Panel>
      )}

      {batch.status === 'Open' && handPicked && (
        <Panel title="Choose the charts for the next allocation">
          <div style={s.chartSearchRow}>
            <input style={{ ...s.input, flex: 1 }} placeholder="Chart number"
              value={chartSearch} onChange={e => setChartSearch(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && findCharts()} />
            <input style={{ ...s.input, flex: 1 }} placeholder="Category"
              value={chartCat} onChange={e => setChartCat(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && findCharts()} />
            <select style={s.select} value={chartDiff}
              onChange={e => setChartDiff(e.target.value)}>
              <option value="">All difficulties</option>
              {DIFFICULTIES.map(d => <option key={d}>{d}</option>)}
            </select>
            <button style={s.outlineBtn} onClick={findCharts} disabled={searching}>
              {searching ? <Loader size={13} /> : <Search size={13} />} Search
            </button>
          </div>

          {picked.size > 0 && (
            <>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10,
                            margin: '8px 0', flexWrap: 'wrap' }}>
                <span style={{ fontSize: 12, color: '#4f46e5', fontWeight: 700 }}>
                  {picked.size} chart{picked.size !== 1 ? 's' : ''} selected — assigned to
                  every auditor below, skipping any they have already sat.
                </span>
                <button style={s.linkBtn} onClick={() => {
                  setPicked(new Set()); setPinnedVersions({}); setMaxOverride(0)
                }}>Clear</button>
              </div>
              {batch.quota_clean > 0 && (
                <div style={s.note}>
                  {batch.quota_clean} of each auditor's charts will come up clean. Of the
                  rest, a chart whose errors you authored uses them and one without gets
                  system-generated errors.
                </div>
              )}
            </>
          )}

          {hits.length > 0 ? (
            <div style={s.chartPickerList}>
              <div style={s.chartPickerListHeader}>
                <span>Chart</span><span>Category</span><span>Difficulty</span><span /></div>
              {hits.map(c => {
                const on = picked.has(c.id as number)
                const versions = ((c.audit_key_sets as any[]) || [])
                return (
                  <div key={c.id as number}
                    style={{ ...s.chartPickerRow, background: on ? '#eef2ff' : '#fff' }}
                    onClick={() => setPicked(p => {
                      const next = new Set(p)
                      if (next.has(c.id as number)) {
                        next.delete(c.id as number)
                        setPinnedVersions(v => {
                          const out = { ...v }
                          delete out[String(c.id)]
                          return out
                        })
                      } else {
                        next.add(c.id as number)
                      }
                      return next
                    })}>
                    <span style={s.chartPickerNum}>{c.chart_number as string}</span>
                    <span style={s.chartPickerCat}>{c.category as string}</span>
                    <span style={s.chartPickerDiff}>
                      {c.difficulty as string}
                      {versions.length > 0 && (
                        <span style={{ ...s.tag, marginLeft: 6 }}>
                          {versions.length} version{versions.length !== 1 ? 's' : ''}
                        </span>
                      )}
                      {on && versions.length > 0 && (
                        <select
                          style={{ ...s.select, marginTop: 6, width: '100%', fontSize: 12 }}
                          value={pinnedVersions[String(c.id)] || ''}
                          onClick={e => e.stopPropagation()}
                          onChange={e => {
                            const value = e.target.value
                            setPinnedVersions(v => value
                              ? { ...v, [String(c.id)]: value }
                              : Object.fromEntries(Object.entries(v)
                                .filter(([chartId]) => chartId !== String(c.id))))
                          }}>
                          <option value="">Use next version automatically</option>
                          {versions.map(v => (
                            <option key={v.id as number} value={String(v.id)}>
                              {v.name as string} ({v.planting_count as number} error{Number(v.planting_count) === 1 ? '' : 's'})
                              {v.always_plant ? ' - always used' : ''}
                            </option>
                          ))}
                        </select>
                      )}
                    </span>
                    <span>{on ? <CheckSquare size={16} color="#4f46e5" />
                      : <Square size={16} color="#d1d5db" />}</span>
                  </div>
                )
              })}
            </div>
          ) : (
            <div style={s.note}>
              Search to list charts. Only active {batch.specialty} charts with an
              answer key are listed — without one there is no truth to introduce
              errors into, so they cannot be audited at all.
            </div>
          )}
        </Panel>
      )}

      {codes.length > 0 && (
        <Panel title="Access code distribution"
          right={<div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            {batch.results && (
              <ReleaseResults state={batch.results} people="auditor"
                sees="their score and the review of their findings against the planted errors"
                onRelease={async () => { await releaseAuditResults(batchId, trainer); await load() }}
                onWithdraw={async () => { await withdrawAuditResults(batchId, trainer); await load() }} />
            )}
            <AddLatePerson what="auditor" onAdd={addLate} disabled={batch.status !== 'Open'}
              disabledReason="Reopen the batch to add an auditor" />
            <button style={s.linkBtn} onClick={copyAllAccessCodes}>
              <Copy size={13} /> Copy all
            </button>
          </div>}>
          <div style={s.note}>
            Access codes are grouped by allocation cycle. Emp ID is shown here so
            same-name auditors can be distributed and tracked without ambiguity.
          </div>
          <JoinPanel module="auditor" batchId={batchId} trainer={trainer}
            batchOpen={batch.status === 'Open'} reloadKey={batch} />
          {codes.length > 12 && (
            <div style={{ position: 'relative', marginTop: 10, width: 280 }}>
              <Search size={13} style={{ position: 'absolute', left: 9, top: 9, color: '#9ca3af' }} />
              <input value={codeSearch} onChange={e => setCodeSearch(e.target.value)}
                placeholder={`Find an auditor among ${codes.length}`}
                style={{ ...s.input, paddingLeft: 28, width: '100%', boxSizing: 'border-box' as const }} />
            </div>
          )}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginTop: 10,
                        maxHeight: 460, overflowY: 'auto' as const }}>
            {cycleEntries.map(([cycleId, allCycleCodes]) => {
              const cycleCodes = (allCycleCodes as any[]).filter(codeMatch)
              if (codeNeedle && cycleCodes.length === 0) return null
              return (
              <div key={cycleId}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 7 }}>
                  <span style={{ fontWeight: 800, fontSize: 12, color: '#374151' }}>
                    Cycle {cycleNumberById[cycleId] ?? cycleId}
                  </span>
                  <span style={s.groupCount}>{(cycleCodes as any[]).length} code(s)</span>
                  <span style={{ flex: 1, height: 1, background: '#f3f4f6' }} />
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))',
                              gap: 8 }}>
                  {(cycleCodes as any[]).map((c, i) => (
                    <div key={`${cycleId}-${i}`} style={s.codeRow}>
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                          <span style={{ fontWeight: 700, fontSize: 13 }}>{c.auditor_name}</span>
                          {c.emp_id && <span style={{ ...s.tag, background: '#f5f3ff', color: '#7c3aed' }}>
                            {c.emp_id}
                          </span>}
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 7, marginTop: 7 }}>
                          <code style={s.codeChip}>{c.token}</code>
                          <button style={s.iconBtn} title="Copy access code"
                            onClick={() => copyAccessCode(c)}>
                            <Copy size={13} />
                          </button>
                        </div>
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end',
                                    gap: 6 }}>
                        <span style={{
                          ...s.tag,
                          background: c.status === 'submitted' ? '#d1fae5' : '#eff6ff',
                          color: c.status === 'submitted' ? '#059669' : '#2563eb',
                        }}>
                          {/* The stored value is snake_case; a trainer should
                              not be reading the database's spelling. */}
                          {c.status === 'in_progress' ? 'In progress'
                            : c.status === 'submitted' ? 'Submitted'
                            : c.status === 'not_started' ? 'Not started'
                            : c.status}
                        </span>
                        {c.status === 'submitted' && (
                          <button style={s.linkBtn} onClick={() => onReview(c.session_id)}>
                            <FileSearch size={13} /> Review
                          </button>
                        )}
                        <button style={{ ...s.linkBtn, color: '#6b7280' }}
                          title="Replace this access code — the old one stops working; the work is kept"
                          onClick={() => reissueCode(c)}>
                          <RefreshCw size={13} /> New code
                        </button>
                        {c.held && (
                          <button style={{ ...s.linkBtn, color: '#c2410c' }}
                            title="A browser is holding this session. Release it if the auditor has to switch browsers."
                            onClick={() => releaseDevice(c)}>
                            <Unlock size={13} /> Release device
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
              )
            })}
          </div>
          <SessionActivity url={`/auditor/batches/${batchId}/session-events`} reloadKey={batch} />
        </Panel>
      )}

      {errors.length > 0 && (
        <Panel
          title={`Errors introduced (${errors.length}${
            plantingTotal > errors.length ? ` of ${plantingTotal}` : ''} chart${
            plantingTotal !== 1 ? 's' : ''})`}
          right={
            <button style={s.linkBtn} onClick={() => setShowPlantings(v => !v)}>
              <Eye size={13} /> {showPlantings ? 'Hide' : 'Show'}
            </button>
          }
        >
          <div style={s.note}>
            Visible to you only. Reroll anything that looks wrong — possible until the
            auditor opens the chart, after which the claim is what they saw.
          </div>
          {showPlantings && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10 }}>
              {errors.map(p => (
                <div key={p.assignment_id} style={s.errorRow}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                    <span style={{ fontWeight: 700, fontSize: 13 }}>{p.chart_number}</span>
                    <span style={{ fontSize: 12, color: '#6b7280' }}>{p.auditor_name}</span>
                    <span style={{ ...s.tag, background: SOURCE_BG[p.source], color: SOURCE_FG[p.source] }}>
                      {p.source === 'Clean' ? 'Clean — no errors' : p.source}
                    </span>
                    <span style={{ fontSize: 12, color: '#6b7280' }}>
                      {p.ground_truth.length} error(s)
                    </span>
                    {p.locked
                      ? <span style={{ ...s.tag, background: '#f3f4f6', color: '#6b7280' }}>Opened — locked</span>
                      : p.source !== 'Clean' && (
                        <button style={{ ...s.linkBtn, marginLeft: 'auto' }}
                          onClick={() => reroll(p.assignment_id)}>
                          <RefreshCw size={12} /> Reroll
                        </button>
                      )}
                  </div>
                  {p.ground_truth.length > 0 && (
                    <div style={{ marginTop: 6, display: 'flex', flexDirection: 'column', gap: 3 }}>
                      {p.ground_truth.map((g: any, i: number) => (
                        <div key={i} style={{ fontSize: 11.5, color: '#4b5563' }}>
                          • <strong>{g.action}</strong> {g.section}
                          {g.field && g.field !== 'code' ? ` ${g.field}` : ''}
                          {g.line !== undefined && g.action !== 'Add' ? ` line ${g.line + 1}` : ''}
                          {' — '}
                          {g.action === 'Add' ? g.correct_value
                            : g.action === 'Delete' ? g.claim_value
                              : `${g.claim_value} should be ${g.correct_value}`}
                          {g.pcs_character ? ` (${g.pcs_character})` : ''}
                          {g.origin === 'observed' && (
                            <span style={s.observedTag}>
                              seen in {g.observed_coders} coder submission(s)
                            </span>
                          )}
                          {/* What the codes ARE. This list is the QA step
                              before an auditor sees the chart, and judging
                              whether an error is sensible to ask means knowing
                              what was changed into what. */}
                          <PlantingCodes codes={g.codes} />
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
              {errors.length < plantingTotal && (
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 8 }}>
                  <button style={s.outlineBtn} onClick={() => setErrorLimit(l => l + 200)}>
                    Show more
                  </button>
                  <span style={{ fontSize: 12, color: '#9ca3af' }}>
                    Showing {errors.length} of {plantingTotal} chart(s)
                  </span>
                </div>
              )}
            </div>
          )}
        </Panel>
      )}

      <Panel title="Assignments">
        {Object.keys(batch.assignments).length === 0 ? (
          <div style={s.empty}>Nothing allocated yet.</div>
        ) : Object.entries(batch.assignments).map(([auditor, rows]) => (
          <div key={auditor} style={{ marginBottom: 12 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
              <span style={{ fontWeight: 700, fontSize: 13 }}>{auditor}</span>
              <span style={s.groupCount}>{(rows as any[]).length} chart(s)</span>
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
              {(rows as any[]).map(r => (
                <span key={r.assignment_id} style={{
                  ...s.tag,
                  background: r.scored ? '#d1fae5' : r.opened ? '#fef3c7' : '#f3f4f6',
                  color: r.scored ? '#059669' : r.opened ? '#b45309' : '#6b7280',
                }}>
                  {r.chart_number}
                </span>
              ))}
            </div>
          </div>
        ))}
      </Panel>
    </div>
  )
}

const SOURCE_BG: Record<string, string> = { Clean: '#eff6ff', Manual: '#f5f3ff', Auto: '#f0fdf4' }
const SOURCE_FG: Record<string, string> = { Clean: '#2563eb', Manual: '#7c3aed', Auto: '#059669' }

function Panel({ title, right, children }: { title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div style={s.panel}>
      <div style={s.panelHead}>
        <span style={{ fontWeight: 700, fontSize: 13 }}>{title}</span>
        {right && <span style={{ marginLeft: 'auto' }}>{right}</span>}
      </div>
      <div style={{ padding: '12px 16px' }}>{children}</div>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ marginBottom: 16 }}>
      <div style={s.label}>{label}</div>
      {children}
    </div>
  )
}

function Num({ label, value, onChange }: { label: string; value: number; onChange: (n: number) => void }) {
  return (
    <div>
      <div style={{ fontSize: 11, color: '#6b7280', marginBottom: 3 }}>{label}</div>
      <input style={{ ...s.input, width: 74 }} type="number" min={0} value={value}
        onChange={e => onChange(Math.max(0, parseInt(e.target.value) || 0))} />
    </div>
  )
}

function Metric({ label, value, tone = '#374151' }: {
  label: string; value: React.ReactNode; tone?: string
}) {
  return (
    <div style={{
      border: '1px solid #eef2f7', borderRadius: 8, padding: '9px 10px',
      background: '#fcfcfd',
    }}>
      <div style={{ fontSize: 10.5, fontWeight: 700, color: '#9ca3af',
                    textTransform: 'uppercase' }}>
        {label}
      </div>
      <div style={{ marginTop: 4, fontSize: 17, fontWeight: 800, color: tone }}>
        {value}
      </div>
    </div>
  )
}
