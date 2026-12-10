import { useState, useEffect, useRef } from 'react'
import { DescribedCodes } from '../../components/DescribedCodes'
import { Link, useSearchParams } from 'react-router-dom'
import { Loader } from 'lucide-react'
import toast from 'react-hot-toast'
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
  LineChart, Line, PieChart, Pie, Cell,
} from 'recharts'
import {
  getPLAnalyticsOverview, getPLAnalyticsBySpecialty, getPLAnalyticsByChart,
  getPLAnalyticsByBatch, getCoderTrend, getCoderSummary, downloadCoderReportPdf,
  downloadCoderPerformanceXlsx, downloadPLAnalyticsWorkbook, downloadBatchReportPdf, downloadBatchAnalyticsXlsx,
  downloadCoderMatrixXlsx, downloadTopicHeatmapXlsx, downloadChartSignalsXlsx,
  getPLErrorAnalysis, getPLErrorDetail, downloadErrorAnalysisXlsx, getPLErrorCoders,
  getPLSpecificity, getPLEmLevels,
  getPLAnalyticsByCategory, getPLChartTeachingValue, getPLCoderMatrix, getPLChartDetail,
  getBatchEMBreakdown, getEMMdmCumulative, getPLSpecialtyProfile,
  type PLFilters,
} from '../../api'
import { CoderPicker } from '../../components/CoderPicker'
import { round1 } from './shared'
import { barHeight, recent, extremes, tickInterval, axisLabel, TREND_WINDOWS } from './chartScale'
import styles from './styles'

// Share of charts expected to pass. A POPULATION target — deliberately not
// the per-chart pass_threshold, which is a score and a different scale.
const PASS_RATE_TARGET = 70

/**
 * What each label means. These describe the rule the backend actually applies;
 * "Too Easy" previously claimed "avg ≥90%" while the real cutoff is derived
 * from the chart's own pass mark — 90 for an IP chart, 95 for an OP one. A
 * legend that disagrees with the labelling is worse than no legend.
 */
const TEACHING_LABEL_META: Record<string, { color: string; bg: string; desc: string }> = {
  'High Confusion':{ color: '#92400e', bg: '#fef3c7', desc: 'Under half of attempts pass AND 3+ different codes are missed — the chart or its key may be ambiguous' },
  'High Fail':     { color: '#991b1b', bg: '#fee2e2', desc: 'Under half of attempts pass, but coders miss the same few codes — a genuine difficulty, not confusion' },
  'High Yield':    { color: '#166534', bg: '#dcfce7', desc: '50–80% of attempts pass with 2+ different codes missed — hard enough to teach from, not so hard it defeats everyone' },
  'Standard':      { color: '#374151', bg: '#f9fafb', desc: 'Typical performance — no strong teaching signal either way' },
  'Too Easy':      { color: '#1d4ed8', bg: '#dbeafe', desc: 'Average well above this chart\u2019s pass mark — suitable for beginner packs' },
  'Underused':     { color: '#6b7280', bg: '#f3f4f6', desc: 'Fewer than 2 graded attempts — not enough to judge' },
}

// Below this many graded charts, a percentage is one result away from moving
// double digits, so it is flagged rather than presented as a finding.
const LOW_SAMPLE = 10

const TAB_STORAGE_KEY = 'pl_analytics_tab'
// Persisted alongside the tab. Opening a batch from Analytics unmounts this
// view, so without it you came back to the right tab reading the wrong
// population — and nothing on screen would have told you it had reset.
const SCOPE_STORAGE_KEY = 'pl_analytics_scope'

// One height for every control in a search-and-actions row. The input, the
// primary button and the outline buttons all carry different padding and
// border widths, so without this they render at three near-but-not-equal
// heights — which is what reads as "misaligned".
const ctrlH: React.CSSProperties = { height: 38, paddingTop: 0, paddingBottom: 0 }

const sectionLabel: React.CSSProperties = {
  fontSize: 11, fontWeight: 700, color: '#6b7280', marginBottom: 8,
  textTransform: 'uppercase', letterSpacing: 0.5,
}

/**
 * Search input with a clear button.
 *
 * Every search on this page was a plain <input>: the only way out was to
 * select the text and delete it. Typing is a filter you can see; an empty box
 * you have to manufacture is not an undo. The batch list and the coder picker
 * already had this — the ones added later did not, so the page taught two
 * different habits for the same control.
 */
function SearchBox({ value, onChange, placeholder, width = 220 }: {
  value: string; onChange: (v: string) => void; placeholder: string; width?: number
}) {
  return (
    <span style={{ position: 'relative', display: 'inline-flex', alignItems: 'center' }}>
      <input
        placeholder={placeholder}
        value={value}
        onChange={e => onChange(e.target.value)}
        onKeyDown={e => { if (e.key === 'Escape') onChange('') }}
        style={{ padding: '5px 26px 5px 10px', border: '1px solid #e5e7eb', borderRadius: 6, fontSize: 12, width }}
      />
      {value && (
        <button onClick={() => onChange('')} title="Clear (Esc)"
          style={{ position: 'absolute', right: 6, background: 'none', border: 'none', cursor: 'pointer',
                   color: '#9ca3af', padding: 0, display: 'flex', alignItems: 'center', fontSize: 14, lineHeight: 1 }}>
          ×
        </button>
      )}
    </span>
  )
}

/**
 * A tile whose value is a NAME rather than a number.
 *
 * statValue is 28px, built for "1,240". "ED Single Path" at that size wraps to
 * three lines and the row of tiles stops lining up, so text values get their
 * own smaller scale with the supporting figure beneath.
 */
function NameBox({ label, name, figure, color, hint }: {
  label: string; name?: string | null; figure?: string; color?: string; hint?: string
}) {
  return (
    <div style={styles.statCard}>
      <div style={{ fontSize: 15, fontWeight: 800, color: color || '#111', lineHeight: 1.25,
                    minHeight: 38, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        {name || '—'}
      </div>
      {figure && <div style={{ fontSize: 12, fontWeight: 700, color: color || '#6b7280' }}>{figure}</div>}
      <div style={styles.statLabel}>{label}</div>
      {hint && <div style={{ fontSize: 10, color: '#9ca3af', marginTop: 2 }}>{hint}</div>}
    </div>
  )
}

/**
 * One clinical axis — chapter, CC/MCC, or a PCS character.
 *
 * A list rather than a chart. These have long labels ("Diseases of the
 * genitourinary system"), a handful of rows, and the number that matters is
 * the count next to the name; a bar chart would spend most of its width on
 * axis labels to show three bars.
 *
 * Each row carries its spread for the same reason the code rows do: eight
 * errors from one coder on one chart is not the same finding as eight from
 * four coders across four charts, and the count alone cannot tell them apart.
 */
/**
 * What a code is, above its drilldown.
 *
 * Absent rather than apologetic when nothing is known — that is the ordinary
 * case for CPT, which this application does not carry, and a row reading
 * "description unavailable" would draw the eye to a permanent condition.
 */
function CodeIdentity({ info }: { info?: any }) {
  if (!info) return null
  const axes = info.pcs || {}
  const chips: [string, string][] = [
    ['Chapter', info.chapter],
    ['CC/MCC', info.cc_mcc],
    ['Root operation', axes.root_operation],
    ['Body system', axes.body_system],
    ['Body part', axes.body_part],
    ['Approach', axes.approach],
    ['Device', axes.device],
    ['Qualifier', axes.qualifier],
  ].filter(([, v]) => !!v) as [string, string][]
  return (
    <div style={{ gridColumn: '1 / -1', background: '#fff', border: '1px solid #e5e7eb', borderRadius: 8, padding: '10px 12px' }}>
      <div style={{ fontSize: 13, color: '#111', fontWeight: 600, marginBottom: chips.length ? 6 : 0 }}>
        {info.description}
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap' as const, gap: 6 }}>
        {chips.map(([label, value]) => (
          <span key={label} style={{ fontSize: 11, background: '#f8fafc', border: '1px solid #e5e7eb', borderRadius: 20, padding: '2px 9px', color: '#475569' }}>
            <span style={{ color: '#94a3b8' }}>{label}</span> {value}
          </span>
        ))}
      </div>
    </div>
  )
}

function ClinicalAxis({ title, rows, color }: {
  title: string; rows: any[]; color: string
}) {
  const top = (rows || []).slice(0, 8)
  const max = Math.max(1, ...top.map(r => r.count))
  return (
    <div>
      <div style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase' as const, letterSpacing: 0.4, marginBottom: 8 }}>{title}</div>
      <div style={{ display: 'flex', flexDirection: 'column' as const, gap: 6 }}>
        {top.map(r => (
          <div key={r.label}>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, fontSize: 12 }}>
              <span style={{ flex: 1, color: '#111', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={r.label}>{r.label}</span>
              <span style={{ fontWeight: 800, color }}>{r.count}</span>
              <span style={{ fontSize: 11, color: '#9ca3af', flexShrink: 0 }}>
                {r.coders_affected} coder{r.coders_affected !== 1 ? 's' : ''} · {r.charts_affected} chart{r.charts_affected !== 1 ? 's' : ''}
              </span>
            </div>
            <div style={{ height: 4, background: '#f1f5f9', borderRadius: 99, marginTop: 3 }}>
              <div style={{ height: '100%', width: `${(r.count / max) * 100}%`, background: color, borderRadius: 99, opacity: 0.75 }} />
            </div>
          </div>
        ))}
        {rows.length > top.length && (
          <div style={{ fontSize: 11, color: '#9ca3af' }}>+{rows.length - top.length} more</div>
        )}
      </div>
    </div>
  )
}

function Box({ label, value, color, hint }: { label: string; value: any; color?: string; hint?: string }) {
  return (
    <div style={styles.statCard}>
      <div style={{ ...styles.statValue, color: color || '#111' }}>{value}</div>
      <div style={styles.statLabel}>{label}</div>
      {hint && <div style={{ fontSize: 10, color: '#9ca3af', marginTop: 2 }}>{hint}</div>}
    </div>
  )
}

export function PLAnalyticsView({ onOpenBatch }: { onOpenBatch?: (batchId: number) => void } = {}) {
  // The view lives in the URL, so "look at the E/M tab" is a link rather than
  // a sentence. localStorage stays as the fallback for a bare visit — it
  // remembers where you were — but an address always wins over it.
  const [params, setParams] = useSearchParams()
  // TABS is declared further down (it depends on loaded data), so the valid
  // keys are listed here rather than derived from it.
  const KEYS = ['overview', 'specialty', 'chart', 'batch', 'coder', 'category',
                'teaching', 'matrix', 'errors', 'em_mdm']
  const urlView = params.get('view')
  const tab = (KEYS.includes(urlView as any)
    ? urlView
    : (localStorage.getItem(TAB_STORAGE_KEY) || 'overview')) as
      'overview' | 'specialty' | 'chart' | 'batch' | 'coder' | 'category' | 'teaching' | 'matrix' | 'errors' | 'em_mdm'
  const setTab = (t: string) => setParams(prev => {
    const next = new URLSearchParams(prev)
    next.set('view', t)
    return next
  }, { replace: false })

  useEffect(() => { localStorage.setItem(TAB_STORAGE_KEY, tab) }, [tab])
  const [overview, setOverview] = useState<any>(null)
  const [bySpecialty, setBySpecialty] = useState<any[]>([])
  const [byChart, setByChart] = useState<any[]>([])
  const [byBatch, setByBatch] = useState<any[]>([])
  const [coderName, setCoderName] = useState('')
  const [coderTrend, setCoderTrend] = useState<any[]>([])
  const [coderSummary, setCoderSummary] = useState<any>(null)
  // The coder whose data is currently on screen — distinct from the text in
  // the input box, so a filter change can re-fetch the RIGHT coder.
  const [loadedCoder, setLoadedCoder] = useState('')
  // emp_id is the stable identity — see GradingResult.emp_id
  const [coderEmpId, setCoderEmpId] = useState<string | null>(null)
  const [loadedEmpId, setLoadedEmpId] = useState<string | null>(null)
  const [coderEmpty, setCoderEmpty] = useState(false)
  const [coderLoading, setCoderLoading] = useState(false)
  const [categoryData, setCategoryData] = useState<{ team: any[]; coder_category: any[]; coder_scope_note?: string } | null>(null)
  const [teachingData, setTeachingData] = useState<any[]>([])
  const [matrixData, setMatrixData] = useState<{ batches: any[]; coders: string[]; coder_emp_ids?: Record<string, string>; coder_names?: Record<string, string>; scope_note?: string; total_coders?: number; coder_last_activity?: Record<string, string>; cells: any[] } | null>(null)
  const [teachingFilter, setTeachingFilter] = useState<string>('All')
  const [refreshing, setRefreshing] = useState(false)
  const [expandedCategory, setExpandedCategory] = useState<string | null>(null)
  const [expandedChart, setExpandedChart] = useState<string | null>(null)
  const [chartDetail, setChartDetail] = useState<Record<string, any>>({})
  const [draftFilters, setDraftFilters] = useState<PLFilters>({})
  const [filters, setFilters] = useState<PLFilters>({})
  const [ipThreshold, setIpThreshold] = useState(80)
  const [opThreshold, setOpThreshold] = useState(90)
  const [emBatchId, setEmBatchId] = useState<number | null>(null)
  const [emBreakdown, setEmBreakdown] = useState<any>(null)
  const [emLoading, setEmLoading] = useState(false)

  // Score color derived from the active pass threshold
  function thresholdFor(specialty?: string): number {
    // Was a hardcoded list of "OP-like" specialties, which went stale the moment
    // Surgery and ED Single Path were added — both were then coloured against
    // the IP threshold (80) rather than OP (90). The backend now supplies the
    // map, so it cannot drift again.
    if (specialty && overview?.pass_thresholds?.[specialty] != null) {
      return overview.pass_thresholds[specialty]
    }
    return specialty === 'OP' ? opThreshold : ipThreshold
  }

  /**
   * Colour a POPULATION SHARE (what % of charts or coders passed).
   *
   * Distinct from sc() on purpose. sc() judges a SCORE against the specialty's
   * pass threshold; a share is a different scale entirely, and running it
   * through sc() painted an SDS specialty red at 85% of charts passing — a good
   * result — purely because 85 < the 90 score threshold.
   */
  function rc(v: number | null | undefined): string {
    if (v == null) return '#9ca3af'
    if (v >= PASS_RATE_TARGET) return '#16a34a'
    if (v >= PASS_RATE_TARGET * 0.7) return '#d97706'
    return '#dc2626'
  }

  /**
   * Colour a coder's score against the threshold the BACKEND resolved for
   * them. sc() infers a threshold from a specialty string, and a coder spans
   * several — every call in this tab passed no specialty at all, so an SDS
   * coder at 85% was coloured green against IP's 80 when their bar is 90.
   */
  function cc(v: number | null | undefined, threshold?: number): string {
    if (v == null) return '#9ca3af'
    const pt = threshold ?? 80
    return v >= pt ? '#16a34a' : v >= Math.round(pt * 0.75) ? '#d97706' : '#dc2626'
  }

  function sc(v: number | null | undefined, specialty?: string): string {
    if (v == null) return '#9ca3af'
    const pt = thresholdFor(specialty)
    const low = Math.round(pt * 0.75)
    return v >= pt ? '#16a34a' : v >= low ? '#d97706' : '#dc2626'
  }
  const [filterVersion, setFilterVersion] = useState(0)
  // Overview is batch work by default. Direct assignments were excluded with
  // no way to see them, so a coder who only practised that way was invisible.
  const [scope, setScope] = useState<'formal' | 'direct' | 'all'>(
    () => (localStorage.getItem(SCOPE_STORAGE_KEY) as any) || 'formal'
  )
  useEffect(() => { localStorage.setItem(SCOPE_STORAGE_KEY, scope) }, [scope])
  // A default should describe the data that exists, not a shape it might have.
  // In an organisation whose work is mostly direct assignments, opening on
  // "Batches" shows an empty screen and reads as "nothing has been captured" —
  // when in fact everything was, just out of scope. Switches once, on the first
  // visit only, and never argues with a choice the trainer has made.
  const [autoScoped, setAutoScoped] = useState(() => !!localStorage.getItem(SCOPE_STORAGE_KEY))
  useEffect(() => {
    if (autoScoped || !overview) return
    setAutoScoped(true)
    if ((overview.total_graded || 0) === 0 && (overview.out_of_scope_results || 0) > 0) {
      setScope('all')
    }
  }, [overview, autoScoped])
  const [matrixCoderSearch, setMatrixCoderSearch] = useState('')
  // "Batch" is wrong wording under the Direct scope, where no row is a batch.
  const unitLabel = scope === 'direct' ? 'Assignment' : 'Batch'
  const unitPlural = scope === 'direct' ? 'direct assignments' : scope === 'all' ? 'batches or assignments' : 'batches'
  const [trendWindow, setTrendWindow] = useState<number | 'all'>(25)

  // Overview mini-trend: its own specialty filter and its own window.
  // Under the "Both" scope each point can be a batch OR a direct assignment,
  // so the window doubles — otherwise showing 3 points across two mixed
  // streams can mean only one or two of each, which is not a trend.
  const [miniSpecialty, setMiniSpecialty] = useState('')
  const miniPool = miniSpecialty ? byBatch.filter((b: any) => b.specialty === miniSpecialty) : byBatch
  const miniTrend = recent(miniPool, scope === 'all' ? 6 : 3)
  // Strongest and weakest categories, in score order. Taking the top N would
  // hide every struggling category the moment the list grew, which is the
  // opposite of what this page is for.
  const [profileSpecialty, setProfileSpecialty] = useState<string | null>(null)
  const [profile, setProfile] = useState<any>(null)
  const [profileLoading, setProfileLoading] = useState(false)
  /**
   * Coder rows, paged forward.
   *
   * Both grids showed 25 and offered "Show all" — which at a thousand coders
   * is a request to mount a thousand rows times every column, in one render.
   * The cap was doing its job; the escape hatch undid it.
   */
  const [matrixPage, setMatrixPage] = useState(1)
  const [matrixSortMode, setMatrixSortMode] = useState<'recent' | 'name'>('recent')
  const [matrixBelowOnly, setMatrixBelowOnly] = useState(false)
  /**
   * What a column IS. Batches are events; specialties are buckets.
   *
   * Specialties by default: that axis has a natural ceiling — ten of them,
   * ever — while batch columns grow forever and are readable for about as
   * long as the last dozen. Specialty is also the only view where direct
   * assignments have a column to sit in.
   */
  const [matrixGroupBy, setMatrixGroupBy] = useState<'batch' | 'specialty'>('specialty')
  // How many batch columns to show when the axis is batches. Recency is the
  // only ordering that needs no explanation, so the window takes the latest N.
  const [matrixColWindow, setMatrixColWindow] = useState<number>(10)
  const [heatmapCoderSearch, setHeatmapCoderSearch] = useState('')
  const [heatmapPage, setHeatmapPage] = useState(1)
  // Tab-local, like the Overview trend's picker: narrowing this tab should not
  // re-scope the other seven.
  const [topicSpecialty, setTopicSpecialty] = useState('')
  const [topicSearch, setTopicSearch] = useState('')
  const [topicShowAll, setTopicShowAll] = useState(false)
  const [heatmapShowAllCols, setHeatmapShowAllCols] = useState(false)

  // Topics are free text, so this list has no ceiling. Search + a visible cap
  // rather than a table that grows until it is unusable.
  const TOPIC_PAGE = 20
  const topicRows = (categoryData?.team ?? []).filter((r: any) =>
    !topicSearch.trim() || r.category.toLowerCase().includes(topicSearch.trim().toLowerCase()))
  const visibleTopics = topicShowAll ? topicRows : topicRows.slice(0, TOPIC_PAGE)
  const categoryChartRows = extremes(topicRows, (r: any) => r.avg_score)
  const [heatmapSort, setHeatmapSort] = useState<{ col: string; dir: 'asc' | 'desc' }>({ col: 'coder', dir: 'asc' })
  const [matrixSort, setMatrixSort] = useState<{ col: string; dir: 'asc' | 'desc' }>({ col: 'overall', dir: 'desc' })
  // Pages forward in blocks rather than a "Show all" that mounts every card.
  // At 2000 charts, "show all" is a request to render 2000 DOM subtrees.
  const [chartValuePage, setChartValuePage] = useState(1)
  const [chartValueSearch, setChartValueSearch] = useState('')
  // By Chart rendered EVERY attempted chart — no cap, no search. At 2000
  // charts that is 2000 expandable rows mounted before you can look at one.
  const [byChartSearch, setByChartSearch] = useState('')
  const [byChartPage, setByChartPage] = useState(1)
  const [errorData, setErrorData] = useState<any>(null)
  const [errorSection, setErrorSection] = useState('')
  const [errorIssue, setErrorIssue] = useState('')
  const [errorSearch, setErrorSearch] = useState('')
  const [errorPage, setErrorPage] = useState(1)
  const [errorPattern, setErrorPattern] = useState('')
  // "Scattered" is, by definition, the codes with too few occurrences to act
  // on. They are most of the list and none of the decisions.
  const [showScattered, setShowScattered] = useState(false)
  const [showAllInsights, setShowAllInsights] = useState(false)
  const [errorCoders, setErrorCoders] = useState<any>(null)
  const [specificity, setSpecificity] = useState<any>(null)
  const [emLevels, setEmLevels] = useState<any>(null)
  const [expandedErrCoder, setExpandedErrCoder] = useState<string | null>(null)
  const [expandedCode, setExpandedCode] = useState<string | null>(null)
  const [codeDetail, setCodeDetail] = useState<Record<string, any>>({})
  const ERROR_PAGE = 25
  const BY_CHART_PAGE = 30
  const [chartValueSort, setChartValueSort] = useState<'score_asc' | 'attempts_desc' | 'score_desc'>('score_asc')

  const CODER_PAGE = 25
  const CHART_VALUE_PAGE = 24

  function sortIcon(col: string, active: { col: string; dir: string }) {
    if (active.col !== col) return <span style={{ color: '#d1d5db', fontSize: 10 }}> ⇅</span>
    return <span style={{ color: '#4f46e5', fontSize: 10 }}>{active.dir === 'asc' ? ' ↑' : ' ↓'}</span>
  }
  function toggleSort(col: string, current: { col: string; dir: 'asc' | 'desc' }, setter: (v: any) => void) {
    setter(current.col === col ? { col, dir: current.dir === 'asc' ? 'desc' : 'asc' } : { col, dir: 'asc' })
  }

  const SPECIALTIES = ['IP-DRG', 'ED Facility', 'ED Profee', 'ED Single Path', 'SDS', 'Surgery', 'Edits', 'Denials', 'Ancillary', 'E/M']
  const activeFilterCount = Object.values(filters).filter(Boolean).length

  function applyFilters() {
    setFilters({ ...draftFilters })
    setByChart([]); setCategoryData(null); setTeachingData([]); setMatrixData(null)
    setFilterVersion(v => v + 1)
  }

  function clearFilters() {
    setDraftFilters({})
    setFilters({})
    setByChart([]); setCategoryData(null); setTeachingData([]); setMatrixData(null)
    setFilterVersion(v => v + 1)
  }

  /**
   * Scope is a SERVER filter — every figure on these tabs is an aggregate
   * computed in SQL, so flipping it has to make the round trip. What was not
   * acceptable was blanking the whole page while it did: the spinner replaced
   * the tab bar and the scope switch itself, so the control you had just
   * clicked vanished under you.
   *
   * Two changes: results are cached per (filters, scope) so going back to a
   * scope you have already seen is instant, and a pending fetch now shows an
   * "Updating…" marker beside the switch while the current numbers stay on
   * screen, instead of unmounting the page.
   */
  const scopeCache = useRef<Record<string, [any, any[], any[]]>>({})

  useEffect(() => {
    const key = JSON.stringify([filters, scope])
    const hit = scopeCache.current[key]
    if (hit) {
      const [ov, sp, bt] = hit
      setOverview(ov); setBySpecialty(sp); setByBatch(bt)
    }
    setRefreshing(true)
    Promise.all([
      getPLAnalyticsOverview(filters, scope),
      getPLAnalyticsBySpecialty(filters, scope),
      getPLAnalyticsByBatch(filters, scope),
    ]).then(([ov, sp, bt]) => {
      scopeCache.current[key] = [ov, sp, bt]
      setOverview(ov); setBySpecialty(sp); setByBatch(bt)
      if (ov?.ip_pass_threshold) setIpThreshold(ov.ip_pass_threshold)
      if (ov?.op_pass_threshold) setOpThreshold(ov.op_pass_threshold)
    }).catch(() => toast.error('Failed to load analytics')).finally(() => setRefreshing(false))
  }, [filters, scope])

  // Reloads on scope and filter changes too — a profile left open while the
  // scope switch is flipped would otherwise contradict the table above it.
  useEffect(() => {
    if (!profileSpecialty) { setProfile(null); return }
    // Keeping stale data on screen is right for a scope change and wrong for a
    // specialty change — the second would show one specialty's numbers under
    // another's name until the fetch landed.
    setProfile((p: any) => (p && p.specialty === profileSpecialty ? p : null))
    setProfileLoading(true)
    getPLSpecialtyProfile(profileSpecialty, filters, scope)
      .then(setProfile)
      .catch(() => toast.error('Failed to load specialty profile'))
      .finally(() => setProfileLoading(false))
  }, [profileSpecialty, filters, scope])

  useEffect(() => {
    if ((tab === 'chart' || tab === 'category') && byChart.length === 0) getPLAnalyticsByChart(filters, scope).then(setByChart).catch(() => {})
    if (tab === 'category' && !categoryData) getPLAnalyticsByCategory({ ...filters, specialty: topicSpecialty || filters.specialty }, scope).then(setCategoryData).catch(() => {})
    if (tab === 'teaching' && teachingData.length === 0) getPLChartTeachingValue(filters, scope).then(setTeachingData).catch(() => {})
    if ((tab === 'matrix' || tab === 'coder') && !matrixData) loadMatrix()
  }, [tab, filterVersion])

  // Topic Mastery honours the scope switch now, so a change has to refetch it
  // rather than leaving stale rows under a new scope label.
  // Chart Signals honours the scope switch now — it always excluded direct
  // assignments, so it could disagree with every other tab without saying so.
  /**
   * Rows come from the server, filtered, ordered and paged there.
   *
   * The grid used to receive every coder and slice them in the browser, which
   * is not paging — a thousand rows still crossed the wire before 25 were
   * drawn. Everything that decides WHICH rows qualify has to travel with the
   * request, or it would only ever filter the page already loaded.
   */
  function loadMatrix(page = matrixPage) {
    return getPLCoderMatrix(filters, scope, matrixGroupBy, {
      limit: page * CODER_PAGE,
      search: matrixCoderSearch,
      belowOnly: matrixBelowOnly,
      sort: matrixSortMode,
    }).then(setMatrixData).catch(() => {})
  }

  // Debounced: typing a coder name should not fire a request per keystroke.
  useEffect(() => {
    if (tab !== 'matrix') return
    const t = setTimeout(() => loadMatrix(), 250)
    return () => clearTimeout(t)
  }, [matrixCoderSearch, matrixBelowOnly, matrixSortMode, matrixPage, matrixGroupBy])

  useEffect(() => {
    if (tab === 'teaching') getPLChartTeachingValue(filters, scope).then(setTeachingData).catch(() => {})
    if (tab === 'matrix') loadMatrix()
    if (tab === 'chart') getPLAnalyticsByChart(filters, scope).then(setByChart).catch(() => {})
    if (tab === 'errors') {
      loadErrors()
      getPLErrorCoders(filters, scope).then(setErrorCoders).catch(() => {})
      getPLSpecificity(filters, scope).then(setSpecificity).catch(() => {})
    }
  }, [scope, tab, filterVersion, matrixGroupBy])

  useEffect(() => {
    if (tab === 'category') {
      getPLAnalyticsByCategory({ ...filters, specialty: topicSpecialty || filters.specialty }, scope)
        .then(setCategoryData).catch(() => {})
    }
  }, [scope, tab, filterVersion, topicSpecialty])

  useEffect(() => {
    if (tab === 'em_mdm') getPLEmLevels(filters, scope).then(setEmLevels).catch(() => {})
    if (tab === 'em_mdm' && emBatchId === null) {
      // "All batches" — the default now. The tab used to require a batch, so
      // every E/M question was a per-batch question and nothing about the
      // specialty as a whole was answerable.
      setEmLoading(true)
      getEMMdmCumulative(filters).then(setEmBreakdown).catch(() => {}).finally(() => setEmLoading(false))
    }
    if (tab === 'em_mdm' && emBatchId) {
      setEmLoading(true)
      getBatchEMBreakdown(emBatchId).then(setEmBreakdown).catch(() => {}).finally(() => setEmLoading(false))
    }
  }, [tab, emBatchId, filterVersion])

  async function fetchCoder(name: string, empId: string | null = coderEmpId) {
    if (!name && !empId) return
    setCoderLoading(true)
    setCoderSummary(null)
    setCoderTrend([])
    setCoderEmpty(false)
    const [summary, trend] = await Promise.all([
      getCoderSummary(name, filters, empId).catch(() => null),
      getCoderTrend(name, filters, empId).catch(() => null),
    ])
    setLoadedCoder(name)
    setLoadedEmpId(empId)
    // An empty result under an active filter is a real answer, not a failure —
    // show it on screen rather than leaving the previous numbers up.
    setCoderEmpty(!summary && !trend?.length)
    if (summary) setCoderSummary(summary)
    if (trend) setCoderTrend(trend)
    setCoderLoading(false)
  }

  function loadCoderTrend() { fetchCoder(coderName.trim(), coderEmpId) }

  function jumpToCoder(name: string, empId: string | null = null) {
    setCoderName(name)
    setCoderEmpId(empId)
    setTab('coder')
    fetchCoder(name, empId)
  }

  // Re-fetch whenever the date/specialty filter changes. Without this the coder
  // tab kept showing unfiltered totals while the PDF button sent the NEW filter,
  // so the screen and the download disagreed — and an empty range only surfaced
  // as a blank tab from the download.
  useEffect(() => {
    if (loadedCoder || loadedEmpId) fetchCoder(loadedCoder, loadedEmpId)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterVersion])

  /** Lazy, like the chart drilldown: only fetch a code's spread when asked. */
  /**
   * The code table is filtered, searched and paged on the SERVER.
   *
   * It grows with every graded chart and never shrinks — a code missed once a
   * year ago is still a row. Searching a client-side slice would stop finding
   * things exactly when the list got long enough to need searching.
   */
  function loadErrors() {
    return getPLErrorAnalysis(filters, scope, {
      section: errorSection, issueType: errorIssue,
      codeSearch: errorSearch, pattern: errorPattern,
      includeScattered: showScattered,
      limit: 500,
    })
      .then(setErrorData)
      // Was swallowed. A failed refetch left the previous, shorter response on
      // screen with nothing to say so — which reads as data disappearing.
      .catch(() => toast.error('Could not load error analysis'))
  }

  // Debounced — a code search should not fire a request per keystroke.
  useEffect(() => {
    if (tab !== 'errors') return
    const t = setTimeout(() => loadErrors(), 250)
    return () => clearTimeout(t)
  }, [errorSearch, errorPattern, errorSection, errorIssue, showScattered])

  /**
   * Lazy, like the chart drilldown — and keyed by the FILTERS as well as the
   * code. Keyed by code alone, reopening J18.9 after changing scope or the
   * date range served the previous answer: a panel describing one population
   * sitting under a row describing another.
   */
  const detailKey = (code: string) =>
    `${code}|${scope}|${filters.specialty || ''}|${filters.from_date || ''}|${filters.to_date || ''}`

  function toggleCodeDetail(code: string) {
    if (expandedCode === code) { setExpandedCode(null); return }
    setExpandedCode(code)
    const k = detailKey(code)
    if (!codeDetail[k]) {
      getPLErrorDetail(code, filters, scope)
        .then(dd => setCodeDetail(prev => ({ ...prev, [k]: dd })))
        .catch(() => toast.error(`Could not load detail for ${code}`))
    }
  }

  async function toggleChartDetail(chartNumber: string) {
    if (expandedChart === chartNumber) { setExpandedChart(null); return }
    if (chartDetail[chartNumber]) { setExpandedChart(chartNumber); return }
    try {
      const d = await getPLChartDetail(chartNumber)
      setChartDetail(prev => ({ ...prev, [chartNumber]: d }))
      setExpandedChart(chartNumber)
    } catch { toast.error('Failed to load chart detail') }
  }

  const coderLink = (name: string) => (
    <button onClick={() => jumpToCoder(name)}
      style={{ background: 'none', border: 'none', padding: 0, color: '#4f46e5', fontWeight: 700, cursor: 'pointer', fontSize: 'inherit', textDecoration: 'underline' }}>
      {name}
    </button>
  )

  const TABS = [
    { key: 'overview', label: 'Overview', title: 'Headline figures across the team' },
    { key: 'specialty', label: 'Specialty', title: 'Performance by specialty, with a deep dive' },
    { key: 'batch', label: 'Batches', title: 'How each batch went, over time' },
    { key: 'coder', label: 'Coders', title: 'Coder Profile — one coder end to end' },
    { key: 'category', label: 'Topics', title: 'Topic Mastery — performance by chart topic' },
    { key: 'teaching', label: 'Signals', title: 'Chart Signals — which charts are worth teaching with' },
    { key: 'matrix', label: 'Matrix', title: 'Coder Matrix — coders against batches or specialties' },
    { key: 'chart', label: 'Charts', title: 'Chart Audit — everything that happened on one chart' },
    { key: 'errors', label: 'Errors', title: 'Error Analysis — which mistakes, by whom, and what to do' },
    { key: 'em_mdm', label: 'E/M', title: 'E/M levels, direction, and medical decision making' },
  ]

  // Only the very first load takes over the page. After that there is always
  // something real on screen to update in place.
  if (refreshing && !overview) return <div style={styles.center}><Loader size={24} /></div>

  return (
    <div style={styles.section}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 4 }}>
        <span style={styles.sectionTitle}>Analytics</span>
      </div>

      <div style={{ display: 'flex', gap: 8, alignItems: 'center', padding: '10px 14px', background: '#f8fafc', border: '1px solid #e5e7eb', borderRadius: 8, marginBottom: 8, flexWrap: 'wrap' as const }}>
        <span style={{ fontSize: 12, fontWeight: 700, color: '#6b7280', marginRight: 4 }}>Filter</span>
        <input type="date" style={{ ...styles.input, width: 140, fontSize: 12 }}
          value={draftFilters.from_date || ''}
          onChange={e => setDraftFilters(f => ({ ...f, from_date: e.target.value || undefined }))} />
        <span style={{ fontSize: 12, color: '#9ca3af' }}>→</span>
        <input type="date" style={{ ...styles.input, width: 140, fontSize: 12 }}
          value={draftFilters.to_date || ''}
          onChange={e => setDraftFilters(f => ({ ...f, to_date: e.target.value || undefined }))} />
        <select style={{ ...styles.select, fontSize: 12 }}
          value={draftFilters.specialty || ''}
          onChange={e => setDraftFilters(f => ({ ...f, specialty: e.target.value || undefined }))}>
          <option value="">All specialties</option>
          {SPECIALTIES.map(s => <option key={s} value={s}>{s}</option>)}
        </select>
        <button style={styles.primaryBtn} onClick={applyFilters}>Apply</button>
        {activeFilterCount > 0 && (
          <button style={styles.outlineBtn} onClick={clearFilters}>
            Clear {activeFilterCount > 0 ? `(${activeFilterCount})` : ''}
          </button>
        )}
        {activeFilterCount > 0 && (
          <span style={{ fontSize: 11, color: '#4f46e5', fontWeight: 700 }}>Filtered view active</span>
        )}
        {/* Names what the file IS — one row per graded chart, every coder —
            rather than what someone might do with it afterwards. Honours the
            same filters as the charts above. */}
        <button
          style={{ ...styles.outlineBtn, marginLeft: 'auto' }}
          title="Excel: every analytics tab, one sheet each, current filters and scope applied"
          onClick={async () => {
            try { await downloadPLAnalyticsWorkbook(filters, scope) }
            catch { toast.error('No results match the current filter') }
          }}>
          Export all to Excel
        </button>
      </div>

      {/*
        Navigation, deliberately a DIFFERENT SHAPE from everything below it.

        Main tabs and the filter chips inside a tab were both indigo pills, so
        the only way to tell "move to another view" from "narrow this view" was
        to know already. Shape carries the distinction now, not colour:

          main tabs   underlined, transparent, sitting on a rule — a tab bar
          sub-filters rounded pills that fill when active — a chip

        One row always. Wrapping split the strip into two ragged lines reading
        as two groups, with whatever fell to line two looking demoted; past ten
        it scrolls sideways instead, so the control keeps its shape.
      */}
      {/*
        Navigation, in its own colour and its own shape.

        Slate rather than indigo or teal: those two are spoken for by the
        filter chips and the scope switch, so reusing either would put
        navigation in the same visual language as the controls inside a view.
        A dark bar reads as chrome — the thing you move around in, not a
        setting you change.

        Labels are short so all ten fit one row at ordinary widths, with the
        full name on hover. A scrolling tab bar hides half the app behind a
        gesture nobody thinks to make, and a wrapping one reads as two groups.
      */}
      <div style={{ display: 'flex', border: '1px solid #cbd5e1', borderRadius: 10,
                    overflow: 'hidden', alignSelf: 'flex-start', maxWidth: '100%',
                    flexWrap: 'wrap' as const, background: '#f8fafc' }}>
        {/* Links: an analytics view is a destination, so it can be opened in a
            new tab and sent to someone. */}
        {TABS.map(t => (
          <Link key={t.key} title={(t as any).title} to={`?tab=analytics&view=${t.key}`}
            style={{
              textDecoration: 'none',
              padding: '8px 15px',
              border: 'none',
              cursor: 'pointer',
              whiteSpace: 'nowrap' as const,
              fontSize: 13,
              fontWeight: 700,
              letterSpacing: 0.2,
              background: tab === t.key ? '#334155' : 'transparent',
              color: tab === t.key ? '#fff' : '#64748b',
            }}
            onClick={() => setTab(t.key as any)}>{t.label}</Link>
        ))}
      </div>

      {/* Direct assignments are one-off charts, so folding them into batch
          trends by default would change what the trend line means. Offered as a
          switch instead of being silently absent.

          Rendered outside the tab bodies because all three scope-aware tabs are
          driven by the same state: it lived inside Overview, so By Specialty
          silently inherited whatever had been picked there with nothing on
          screen saying so. */}
      {(tab === 'overview' || tab === 'specialty' || tab === 'batch' || tab === 'category' || tab === 'teaching' || tab === 'matrix' || tab === 'chart' || tab === 'errors') && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' as const, marginBottom: 16 }}>
          <div style={{ display: 'flex', border: '1px solid #e5e7eb', borderRadius: 8, overflow: 'hidden' }}>
            {([['formal', 'Batches'], ['direct', 'Direct Assignments'], ['all', 'Both']] as const).map(([k, label]) => (
              <button key={k} onClick={() => setScope(k)}
                style={{
                  padding: '6px 14px', border: 'none', cursor: 'pointer', fontSize: 12, fontWeight: 700,
                  borderRight: k === 'all' ? 'none' : '1px solid #e5e7eb',
                  background: scope === k ? '#0f766e' : '#fff',
                  color: scope === k ? '#fff' : '#6b7280',
                }}>
                {label}
              </button>
            ))}
          </div>
          {/* An omission the trainer can see is a choice; one they cannot is a
              screen that lies about how much work exists. */}
          {scope !== 'all' && (overview?.out_of_scope_results || 0) > 0 && (
            <button
              onClick={() => setScope('all')}
              title="Show batches and direct assignments together"
              style={{
                display: 'flex', alignItems: 'center', gap: 6, padding: '6px 12px',
                borderRadius: 8, border: '1px solid #fde68a', background: '#fffbeb',
                color: '#92400e', fontSize: 11, fontWeight: 700, cursor: 'pointer',
              }}>
              {overview.out_of_scope_results} graded chart{overview.out_of_scope_results === 1 ? '' : 's'}{' '}
              {scope === 'formal' ? 'from direct assignments' : 'from batches'} not shown — show both
            </button>
          )}
          {refreshing && (
            <span style={{ fontSize: 11, color: '#0f766e', fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 5 }}>
              <Loader size={12} /> Updating…
            </span>
          )}
          <span style={{ fontSize: 11, color: '#9ca3af' }}>
            {scope === 'formal' && 'Formal batch work only — direct assignments shown separately'}
            {scope === 'direct' && 'One-off direct assignments only'}
            {scope === 'all' && 'Batches and direct assignments combined'}
            {tab === 'overview' && ' · batch counts by created date, grading by graded date'}
          </span>
        </div>
      )}

      {tab === 'overview' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          {!overview ? (
            <div style={styles.emptyState}>No grading data yet</div>
          ) : (
            <>
              <div style={styles.statsRow}>
                {[
                  { label: 'Total Batches', value: overview.total_batches },
                  { label: 'Open Batches', value: overview.open_batches ?? 0, color: '#2563eb' },
                  { label: 'Closed Batches', value: overview.complete_batches ?? 0, color: '#16a34a' },
                  { label: 'Total Graded', value: overview.total_graded },
                  { label: 'Graded Chart Pass Rate', value: `${overview.overall_pass_rate}%`, color: rc(overview.overall_pass_rate) },
                ].map(s => (
                  <div key={s.label} style={styles.statCard}>
                    <div style={{ ...styles.statValue, color: (s as any).color || '#111' }}>{s.value}</div>
                    <div style={styles.statLabel}>{s.label}</div>
                  </div>
                ))}
              </div>
              {/* Where effort is going, and where it is going wrong. Two
                  different questions that look alike — volume is a coverage
                  question, error density is a quality one, and ranking either
                  by raw count answers the other one by accident. */}
              {(overview.most_practised || overview.most_errors) && (
                <div style={styles.statsRow}>
                  <NameBox label="Most Practised" color="#0f766e"
                    name={overview.most_practised?.specialty}
                    figure={overview.most_practised ? `${overview.most_practised.charts} charts` : undefined} />
                  <NameBox label="Least Practised" color="#b45309"
                    name={overview.least_practised?.specialty}
                    figure={overview.least_practised ? `${overview.least_practised.charts} charts` : undefined}
                    hint={overview.untouched_specialties?.length
                      ? `${overview.untouched_specialties.length} specialty(s) with no graded work at all`
                      : undefined} />
                  <NameBox label="Most Errors" color="#dc2626"
                    name={overview.most_errors?.specialty}
                    figure={overview.most_errors ? `${overview.most_errors.errors_per_chart} per chart` : undefined}
                    hint={overview.most_errors ? undefined : `needs ${overview.min_charts_to_rank}+ graded charts to rank`} />
                  <NameBox label="Fewest Errors" color="#16a34a"
                    name={overview.least_errors?.specialty}
                    figure={overview.least_errors ? `${overview.least_errors.errors_per_chart} per chart` : undefined}
                    hint="per chart, so volume does not decide it" />
                </div>
              )}

              {/* Attention banner */}
              {overview.total_graded > 0 && (() => {
                // Two DIFFERENT signals, deliberately kept apart — they are not
                // measured on the same scale:
                //   avg_score  is a per-chart SCORE, so it is the thing
                //              pass_threshold governs and can be compared to it
                //   pass_rate  is the SHARE of charts that passed, a population
                //              figure; comparing it to a score threshold is a
                //              units error (85% of OP charts passing is healthy,
                //              yet 85 < 90 would flag it)
                const reasons = (s: any) => {
                  const out: string[] = []
                  const pt = thresholdFor(s.specialty)
                  if (s.avg_score < pt) out.push(`average score ${s.avg_score}% is below the ${pt}% pass mark`)
                  // Coders, not charts. "50% of charts passed" describes the
                  // work; "3 of 8 coders passed" describes the people you would
                  // put in a room — which is what an attention banner is for.
                  // A coder passes when their average score reaches the pass mark.
                  if (s.coders > 0 && s.coder_pass_rate < PASS_RATE_TARGET) {
                    out.push(`only ${s.coders_passed} of ${s.coders} coders passed (${s.coder_pass_rate}%)`)
                  }
                  return out
                }
                const atRisk = bySpecialty
                  .map((s: any) => ({ ...s, why: reasons(s) }))
                  .filter((s: any) => s.why.length)
                if (!atRisk.length) return null
                return (
                  <div style={{ background: '#fff7ed', border: '1px solid #fed7aa', borderRadius: 10, padding: '12px 16px', display: 'flex', flexDirection: 'column', gap: 6 }}>
                    <div style={{ fontSize: 13, fontWeight: 700, color: '#92400e' }}>⚠ Needs attention</div>
                    {atRisk.map((s: any) => (
                      <div key={s.specialty} style={{ fontSize: 13, color: '#92400e' }}>
                        <strong>{s.specialty}</strong> — {s.why.join('; ')}
                        {s.coder_pass_rate < 50 && s.coders > 0 && <span style={{ marginLeft: 8, fontSize: 11, fontWeight: 700, background: '#fecaca', color: '#991b1b', padding: '1px 8px', borderRadius: 10 }}>Critical</span>}
                      </div>
                    ))}
                  </div>
                )
              })()}

              {/* Mini batch trend. Its own specialty picker, deliberately not
                  the page-wide filter — narrowing this one chart should not
                  re-scope the tiles and the Needs-attention banner above it. */}
              {byBatch.length > 1 && (
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10, flexWrap: 'wrap' as const }}>
                    <div style={{ fontSize: 12, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase' as const, letterSpacing: 0.5 }}>
                      Pass rate trend — last {miniTrend.length} of {miniPool.length}
                      {miniSpecialty ? ` ${miniSpecialty}` : ''} {scope === 'direct' ? 'assignments' : 'batches'}
                    </div>
                    <select value={miniSpecialty} onChange={e => setMiniSpecialty(e.target.value)}
                      style={{ ...styles.select, marginLeft: 'auto', fontSize: 12, padding: '5px 10px' }}>
                      <option value="">All specialties</option>
                      {SPECIALTIES.filter(sp => byBatch.some((b: any) => b.specialty === sp)).map(sp => (
                        <option key={sp} value={sp}>{sp}</option>
                      ))}
                    </select>
                  </div>
                  {miniTrend.length === 0 ? (
                    <div style={{ ...styles.emptyState, margin: 0 }}>No graded {miniSpecialty} batches in range.</div>
                  ) : (
                  <ResponsiveContainer width="100%" height={100}>
                    <LineChart data={miniTrend.map((b: any) => ({ ...b, label: axisLabel(b.batch_name, 12) }))} margin={{ left: 0, right: 16, top: 4, bottom: 4 }}>
                      <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                      <YAxis domain={[0, 100]} tickFormatter={v => `${v}%`} tick={{ fontSize: 10 }} width={32} />
                      <Tooltip formatter={(v: any) => [`${v}%`, 'Pass Rate']} contentStyle={{ fontSize: 11, borderRadius: 8 }} />
                      <Line type="monotone" dataKey="pass_rate" stroke="#16a34a" strokeWidth={2} dot={{ r: 4, fill: '#16a34a' }} />
                    </LineChart>
                  </ResponsiveContainer>
                  )}
                </div>
              )}

              {overview.total_graded === 0 ? (
                <div style={{ ...styles.warnBox, lineHeight: 1.6 }}>
                  No grading results yet. Run an allocation cycle inside a batch, then have coders complete their practice sessions to unlock analytics.
                </div>
              ) : (
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '18px 16px', display: 'flex', alignItems: 'center', gap: 32 }}>
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 700, color: '#111', marginBottom: 4 }}>Overall Pass / Fail Split</div>
                    <div style={{ fontSize: 11, color: '#6b7280' }}>{overview.total_graded} graded submissions</div>
                  </div>
                  <PieChart width={180} height={180}>
                    <Pie data={[{ name: 'Passed', value: overview.total_passed }, { name: 'Failed', value: overview.total_graded - overview.total_passed }]}
                      cx={90} cy={90} innerRadius={52} outerRadius={80} paddingAngle={3} dataKey="value">
                      <Cell fill="#16a34a" /><Cell fill="#dc2626" />
                    </Pie>
                    <Tooltip formatter={(v: any, name: any) => [v, name]} contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                    <Legend iconType="circle" iconSize={10} wrapperStyle={{ fontSize: 12 }} />
                  </PieChart>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {tab === 'specialty' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 22 }}>

          <div>
            <div style={{ fontSize: 14, fontWeight: 800, color: '#111', marginBottom: 4 }}>All Specialties Compared</div>
            <div style={{ fontSize: 11, color: '#6b7280' }}>Only specialties with graded results appear here</div>
          </div>

          {bySpecialty.length === 0 ? <div style={styles.emptyState}>No specialty data yet — upload and grade at least one batch to see a breakdown here.</div> : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '18px 16px' }}>
                <div style={{ fontSize: 13, fontWeight: 700, color: '#111', marginBottom: 16 }}>Avg Grading Score & Pass Rate by Specialty</div>
                <ResponsiveContainer width="100%" height={Math.max(200, bySpecialty.length * 56)}>
                  <BarChart data={bySpecialty} layout="vertical" margin={{ left: 20, right: 50, top: 4, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" horizontal={false} />
                    <XAxis type="number" domain={[0, 100]} tickFormatter={v => `${v}%`} tick={{ fontSize: 11 }} />
                    <YAxis type="category" dataKey="specialty" width={110} tick={{ fontSize: 12, fontWeight: 600 }} />
                    <Tooltip formatter={(v: any, name: any) => [`${v}%`, name === 'avg_score' ? 'Avg Grading Score' : 'Pass Rate']} contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                    <Legend formatter={n => n === 'avg_score' ? 'Avg Grading Score' : 'Pass Rate'} />
                    <Bar dataKey="avg_score" name="avg_score" radius={[0, 4, 4, 0]} fill="#4f46e5" fillOpacity={0.85} />
                    <Bar dataKey="pass_rate" name="pass_rate" radius={[0, 4, 4, 0]} fill="#16a34a" fillOpacity={0.85} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div style={styles.table}>
                {/* Pass Mark is shown because the two rate columns are NOT
                    comparable across rows without it — 85% average is a pass in
                    IP-DRG (80) and a fail in SDS (90), and the bar chart above
                    puts them side by side as though one bar were simply longer. */}
                <div style={{ ...styles.tableHeader, gridTemplateColumns: '2fr 0.8fr 0.8fr 1.2fr 1.2fr 1fr' }}>
                  <span>Specialty</span><span>Graded</span><span>Pass Mark</span>
                  <span>Avg Grading Score</span><span>Chart Pass Rate</span><span></span>
                </div>
                {/* Weakest first — a trainer opens this tab to find where to
                    intervene, not to read an alphabetical list. */}
                {[...bySpecialty].sort((a: any, b: any) => a.avg_score - b.avg_score).map((r: any, i: number) => {
                  const pt = thresholdFor(r.specialty)
                  const needsReview = r.avg_score < pt || r.pass_rate < PASS_RATE_TARGET
                  const lowSample = r.total < LOW_SAMPLE
                  const isOpen = profileSpecialty === r.specialty
                  return (
                    <div key={r.specialty} className={i % 2 === 1 ? 'pl-tr-alt' : 'pl-tr'}
                      onClick={() => {
                        // Always select, never toggle off. Toggling made sense
                        // when the row expanded itself; against a panel further
                        // down the page, re-clicking the row you are studying
                        // silently emptied it.
                        setProfileSpecialty(r.specialty)
                        // A click that loads the panel off-screen looks like a
                        // click that did nothing — which is exactly how it read.
                        document.getElementById('pl-specialty-deepdive')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
                      }}
                      style={{
                        ...styles.tableRow, gridTemplateColumns: '2fr 0.8fr 0.8fr 1.2fr 1.2fr 1fr',
                        cursor: 'pointer', alignItems: 'center',
                        // The selected row stays marked, so the panel below is
                        // visibly tied to a row rather than floating free.
                        background: isOpen ? '#ecfeff' : undefined,
                        boxShadow: isOpen ? 'inset 3px 0 0 #0f766e' : undefined,
                      }}>
                      {/* No ▸/▾ here. That marker means "expands in place" on
                          By Chart and By Category; this row sends you to a panel
                          further down, and borrowing the same glyph for a
                          different action is how the click came to feel broken. */}
                      <span style={{ fontWeight: 600, color: isOpen ? '#0f766e' : undefined }}>{r.specialty}</span>
                      <span>
                        {r.total}
                        {lowSample && <span title={`Fewer than ${LOW_SAMPLE} graded charts — these percentages move a lot on one result`}
                          style={{ marginLeft: 6, fontSize: 10, fontWeight: 700, background: '#f3f4f6', color: '#6b7280', padding: '1px 6px', borderRadius: 8 }}>Low sample</span>}
                      </span>
                      <span style={{ color: '#6b7280' }}>{pt != null ? `${pt}%` : '—'}</span>
                      <span style={{ fontWeight: 700, color: sc(r.avg_score, r.specialty) }}>{r.avg_score}%</span>
                      <span style={{ fontWeight: 700, color: rc(r.pass_rate) }}>{r.pass_rate}%</span>
                      <span style={{ display: 'flex', alignItems: 'center', gap: 8, justifyContent: 'space-between' }}>
                        {needsReview
                          ? <span style={{ fontSize: 10, fontWeight: 700, background: '#fef3c7', color: '#92400e', padding: '2px 8px', borderRadius: 10 }}>Needs review</span>
                          : <span />}
                        {/* Names the destination instead of implying expansion. */}
                        <span style={{ fontSize: 11, fontWeight: 700, color: isOpen ? '#0f766e' : '#9ca3af', whiteSpace: 'nowrap' as const }}>
                          {isOpen ? 'Shown below' : 'Deep dive ↓'}
                        </span>
                      </span>
                    </div>
                  )
                })}
              </div>
              <div style={{ fontSize: 11, color: '#9ca3af' }}>
                Pass Mark is the per-chart score a coder must reach. Chart Pass Rate is the share of graded
                charts that reached it — a population figure, not a score. Click any row to open that
                specialty in the Deep Dive below.
              </div>

            </div>
          )}

          {/* ── Deep dive ────────────────────────────────────────────────
              Below the comparison, not above it. The tab reads general →
              specific: find the weak specialty, then drill into it, which is
              also where a row click lands you.

              It sat above, directly beneath the scope switch, which made the
              switch look like it governed this panel — and the panel's first
              section, Library, is the one part of the tab scope does NOT
              affect (a chart exists however it was assigned).

              Not gated on there being grading data: library and readiness are
              real facts about a specialty before anyone has practised it, and
              "nothing has been attempted yet" is itself an answer. The
              selector lists every specialty for the same reason — the
              comparison above can only offer the graded ones. */}
          <div id="pl-specialty-deepdive" style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '18px 16px', display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' as const }}>
              <div>
                <div style={{ fontSize: 14, fontWeight: 800, color: '#111' }}>Specialty Deep Dive</div>
                <div style={{ fontSize: 11, color: '#6b7280', marginTop: 2 }}>Library, participation, outcome and standing for one specialty</div>
              </div>
              <select value={profileSpecialty || ''} onChange={e => setProfileSpecialty(e.target.value || null)}
                style={{ ...styles.select, minWidth: 200, marginLeft: 'auto' }}>
                <option value="">Select a specialty…</option>
                {SPECIALTIES.map(s => {
                  const graded = bySpecialty.find((r: any) => r.specialty === s)
                  return <option key={s} value={s}>{s}{graded ? ` (${graded.total} graded)` : ' (no grading yet)'}</option>
                })}
              </select>
              {profileSpecialty && (
                <button onClick={() => setProfileSpecialty(null)} style={{ ...styles.outlineBtn, padding: '6px 12px', fontSize: 12 }}>Clear</button>
              )}
            </div>

            {!profileSpecialty ? (
              <div style={{ ...styles.emptyState, margin: 0 }}>
                Pick a specialty above to see how many charts it has, how many are ready to practise,
                who has attempted them, how it compares with the other specialties, and which charts
                people are struggling on.
              </div>
            ) : !profile ? (
              // Same rule as the page: only an empty panel waits: a scope flip
              // with a profile already open updates it rather than clearing it.
              <div style={{ ...styles.emptyState, margin: 0 }}>Loading {profileSpecialty}…</div>
            ) : (
                  <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '18px 16px', display: 'flex', flexDirection: 'column', gap: 18 }}>
                    <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' as const }}>
                      <div style={{ fontSize: 15, fontWeight: 800, color: '#111' }}>{profile.specialty}</div>
                      <div style={{ fontSize: 11, color: '#6b7280' }}>
                        {profile.pass_threshold != null ? `pass mark ${profile.pass_threshold}%` : 'rubric-graded — no numeric pass mark'}
                        {' · '}{scope === 'formal' ? 'batch work' : scope === 'direct' ? 'direct assignments' : 'batches and direct'}
                      </div>
                    </div>

                    {/* Library — capacity, not outcome. A specialty can look
                        healthy on scores while having almost nothing left to
                        practise on, and nothing else in analytics shows that. */}
                    <div>
                      {/* Says so out loud: this is the one group the scope
                          switch does not move, and silent invariance under a
                          control is indistinguishable from a broken control. */}
                      <div style={sectionLabel}>
                        Library
                        <span style={{ marginLeft: 8, fontWeight: 600, textTransform: 'none' as const, letterSpacing: 0, color: '#9ca3af' }}>
                          — all charts, unaffected by the Batches / Direct filter
                        </span>
                      </div>
                      <div style={styles.statsRow}>
                        <Box label="Charts" value={profile.library.total_charts} />
                        <Box label="Ready to Practise" value={profile.library.practice_ready} color="#16a34a"
                          hint={profile.library.uses_answer_keys ? 'has a complete answer key' : 'rubric-graded — no key needed'} />
                        <Box label="Awaiting Key" value={profile.library.awaiting_key}
                          color={profile.library.awaiting_key > 0 ? '#d97706' : '#111'} hint="cannot be graded yet" />
                        <Box label="Charts Attempted" value={profile.activity.charts_attempted}
                          hint={`of ${profile.library.practice_ready} ready`} />
                      </div>
                    </div>

                    <div>
                      <div style={sectionLabel}>
                        Participation &amp; Outcome
                        <span style={{ marginLeft: 8, fontWeight: 600, textTransform: 'none' as const, letterSpacing: 0, color: '#9ca3af' }}>
                          — {scope === 'formal' ? 'batch work only' : scope === 'direct' ? 'direct assignments only' : 'batches and direct assignments'}
                        </span>
                      </div>
                      <div style={styles.statsRow}>
                        <Box label="Attempts" value={profile.activity.attempts} />
                        <Box label="Coders" value={profile.activity.coders} />
                        <Box label="Avg Grading Score" value={`${profile.performance.avg_score}%`}
                          color={sc(profile.performance.avg_score, profile.specialty)} hint="per-chart score" />
                        <Box label="Chart Pass Rate" value={`${profile.performance.chart_pass_rate}%`}
                          color={rc(profile.performance.chart_pass_rate)} hint="share of charts that passed" />
                        <Box label="Coders Clearing" value={`${profile.performance.coder_clear_rate}%`}
                          color={rc(profile.performance.coder_clear_rate)}
                          hint={`${profile.performance.coders_cleared} of ${profile.activity.coders} — ${profile.performance.coder_clear_rule}`} />
                      </div>
                    </div>

                    {/* The one figure a per-specialty view cannot work out for
                        itself: where this sits among the others. */}
                    <div>
                      <div style={sectionLabel}>Standing vs Other Specialties</div>
                      <div style={styles.statsRow}>
                        <Box label="Rank — Avg Score" value={profile.standing.rank_by_avg_score ? `#${profile.standing.rank_by_avg_score}` : '—'}
                          hint={`of ${profile.standing.peers} specialties`} />
                        <Box label="Rank — Pass Rate" value={profile.standing.rank_by_pass_rate ? `#${profile.standing.rank_by_pass_rate}` : '—'}
                          hint={`of ${profile.standing.peers} specialties`} />
                        <Box label="All-Specialty Avg Score" value={profile.standing.peer_avg_score != null ? `${profile.standing.peer_avg_score}%` : '—'}
                          hint={profile.standing.peer_avg_score != null
                            ? `${profile.performance.avg_score >= profile.standing.peer_avg_score ? '+' : ''}${(profile.performance.avg_score - profile.standing.peer_avg_score).toFixed(1)} pts vs this specialty` : ''} />
                      </div>
                    </div>

                    <div>
                      <div style={sectionLabel}>Chart Difficulty in Practice</div>
                      <div style={styles.statsRow}>
                        <Box label="Most Clear It" value={profile.charts.well_cleared} color="#16a34a"
                          hint={`≥${profile.charts.well_cleared_at}% of attempts passed`} />
                        <Box label="Most Struggle" value={profile.charts.struggling} color="#dc2626"
                          hint={`<${profile.charts.struggling_below}% of attempts passed`} />
                        <Box label="Too Few Attempts" value={profile.charts.low_sample}
                          hint={`under ${profile.charts.min_attempts} attempts — not rated`} />
                      </div>
                      {profile.charts.struggling_list.length > 0 && (
                        <div style={{ marginTop: 12 }}>
                          <div style={{ fontSize: 11, color: '#6b7280', marginBottom: 6 }}>Hardest charts — candidates for a teaching session</div>
                          <div style={{ display: 'flex', flexWrap: 'wrap' as const, gap: 8 }}>
                            {profile.charts.struggling_list.map((c: any) => (
                              <span key={c.chart_number} style={{ fontSize: 11, background: '#fef2f2', color: '#991b1b', border: '1px solid #fecaca', padding: '3px 10px', borderRadius: 10 }}>
                                <strong>{c.chart_number}</strong> · {c.pass_rate}% passed · {c.attempts} attempts
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>

                    {profile.knowledge_gaps?.length > 0 && (
                      <div>
                        <div style={sectionLabel}>
                          Knowledge Gaps
                          <span style={{ fontWeight: 600, textTransform: 'none' as const, letterSpacing: 0, color: '#9ca3af', marginLeft: 8 }}>
                            — themes running through this coder's errors, not individual codes
                          </span>
                        </div>
                        <div style={{ display: 'flex', flexWrap: 'wrap' as const, gap: 8 }}>
                          {profile.knowledge_gaps.map((g: any) => (
                            <span key={g.kind + g.label} style={{ fontSize: 12, background: '#f0fdfa', color: '#0f766e', border: '1px solid #99f6e4', padding: '4px 11px', borderRadius: 10 }}>
                              <span style={{ color: '#5eead4' }}>{g.kind}</span>{' '}
                              <strong>{g.label}</strong> · {g.count} error{g.count !== 1 ? 's' : ''}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                    {profile.top_missed_codes.length > 0 && (
                      <div>
                        <div style={sectionLabel}>Most Missed Codes</div>
                        <div style={{ display: 'flex', flexWrap: 'wrap' as const, gap: 8 }}>
                          {profile.top_missed_codes.map((m: any) => (
                            <span key={m.code} title={m.description || undefined}
                              style={{ fontSize: 11, background: '#eef2ff', color: '#3730a3', border: '1px solid #c7d2fe', padding: '3px 10px', borderRadius: 10 }}>
                              <strong>{m.code}</strong>
                              {m.description && <span style={{ color: '#6366f1' }}> {m.description}</span>}
                              {' '}· missed {m.count}×
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
            )}
          </div>
        </div>
      )}

      {tab === 'chart' && (() => {
        const q = byChartSearch.trim().toLowerCase()
        const rows = byChart.filter((r: any) => !q
          || r.chart_number.toLowerCase().includes(q)
          || (r.category || '').toLowerCase().includes(q)
          || (r.specialty || '').toLowerCase().includes(q))
        const shown = rows.slice(0, byChartPage * BY_CHART_PAGE)
        return (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {/* Above the gate: a search that empties the list must not vanish
              with it. */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' as const }}>
            <SearchBox width={260} placeholder="Find a chart, topic or specialty…"
              value={byChartSearch} onChange={v => { setByChartSearch(v); setByChartPage(1) }} />
            <span style={{ fontSize: 11, color: '#9ca3af' }}>
              Showing {shown.length} of {rows.length} charts · worst scoring first
            </span>
            <span style={{ fontSize: 11, color: '#9ca3af', marginLeft: 'auto' }}>
              Chart Signals says which charts to look at; this is what happened on one.
            </span>
          </div>
          {byChart.length === 0 ? <div style={styles.emptyState}>No chart data yet — charts appear here once grading results are submitted.</div>
           : rows.length === 0 ? <div style={styles.emptyState}>No charts match "{byChartSearch.trim()}"</div> : (
            <div style={styles.table}>
              <div style={{ ...styles.tableHeader, gridTemplateColumns: '120px 1fr 1fr 80px 90px' }}>
                <span>Chart</span><span>Category</span><span>Specialty</span>
                <span style={{ textAlign: 'center' as const }}>Attempts</span>
                <span style={{ textAlign: 'center' as const }}>Avg Grading Score</span>
              </div>
              {shown.map((r: any, i: number) => (
                <div key={r.chart_number} style={{ borderBottom: '1px solid #f3f4f6', background: expandedChart === r.chart_number ? '#f5f3ff' : i % 2 === 1 ? '#f9fafb' : '#fff' }}>
                  {/* Main data row */}
                  <div style={{ display: 'grid', gridTemplateColumns: '120px 1fr 1fr 80px 90px', padding: '10px 16px', alignItems: 'center', cursor: 'pointer' }}
                    onClick={() => toggleChartDetail(r.chart_number)}>
                    <span style={{ fontWeight: 700, color: '#4f46e5', fontSize: 13 }}>{r.chart_number} {expandedChart === r.chart_number ? '▲' : '▼'}</span>
                    <span style={{ fontSize: 12, color: '#374151' }}>{r.category}</span>
                    <span style={{ fontSize: 12, color: '#6b7280' }}>{r.specialty}</span>
                    <span style={{ fontSize: 13, textAlign: 'center' as const }}>{r.attempt_count}</span>
                    <span title={r.pass_threshold ? `Pass mark ${r.pass_threshold}% · ${r.pass_rate}% of attempts passed` : undefined}
                      style={{ fontWeight: 700, fontSize: 13, textAlign: 'center' as const, color: cc(r.avg_score, r.pass_threshold) }}>
                      {r.avg_score}%
                    </span>
                  </div>
                  {/* Top missed badges — only when collapsed */}
                  {r.top_missed?.length > 0 && expandedChart !== r.chart_number && (
                    <div style={{ padding: '0 16px 8px 136px', display: 'flex', gap: 6, flexWrap: 'wrap' as const }}>
                      {r.top_missed.map(([code, cnt]: any) => (
                        <span key={code} style={{ fontSize: 10, fontWeight: 700, background: '#fee2e2', color: '#dc2626', padding: '2px 8px', borderRadius: 10 }}>{code} {cnt}×</span>
                      ))}
                    </div>
                  )}
                  {expandedChart === r.chart_number && chartDetail[r.chart_number] && (
                    <div style={{ padding: '12px 16px', background: '#fafafa', borderTop: '1px solid #ede9fe' }}>
                      <div style={{ fontSize: 12, fontWeight: 700, color: '#6b7280', marginBottom: 8, textTransform: 'uppercase' as const, letterSpacing: 0.4 }}>Coder breakdown</div>
                      {chartDetail[r.chart_number].coders.length === 0 ? (
                        <div style={{ fontSize: 12, color: '#9ca3af' }}>No graded results for this chart.</div>
                      ) : (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                          {chartDetail[r.chart_number].coders.slice(0, 8).map((c: any) => (
                            <div key={`${c.coder_name}-${c.batch_name}`} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '6px 10px', background: '#fff', border: '1px solid #e5e7eb', borderRadius: 6, fontSize: 12 }}>
                              <span style={{ minWidth: 140 }}>{coderLink(c.coder_name)}</span>
                              <span style={{ fontSize: 11, color: '#9ca3af', flex: 1 }}>{c.batch_name}</span>
                              <span style={{ fontWeight: 700, color: sc(c.total_score) }}>{c.total_score}%</span>
                              <span style={{ fontWeight: 700, fontSize: 11, color: c.pass_fail === 'PASS' ? '#16a34a' : '#dc2626' }}>{c.pass_fail}</span>
                              {c.missed_codes?.length > 0 && (
                                <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' as const, alignItems: 'center' }}>
                                  {c.missed_codes.slice(0, 5).map((code: string) => (
                                    <span key={code} style={{ fontSize: 10, fontWeight: 700, background: '#fee2e2', color: '#dc2626', padding: '1px 6px', borderRadius: 8 }}>{code}</span>
                                  ))}
                                  {c.missed_codes.length > 5 && (
                                    <span style={{ fontSize: 10, color: '#9ca3af' }}>+{c.missed_codes.length - 5} more</span>
                                  )}
                                </div>
                              )}
                            </div>
                          ))}
                          {chartDetail[r.chart_number].coders.length > 8 && (
                            <div style={{ fontSize: 11, color: '#6b7280', padding: '4px 10px' }}>
                              + {chartDetail[r.chart_number].coders.length - 8} more attempts — use Coder Matrix for full view
                            </div>
                          )}
                        </div>
                      )}
                      {chartDetail[r.chart_number].total_coders > 8 && (
                        <div style={{ fontSize: 11, color: '#6b7280', marginTop: 6 }}>
                          + {chartDetail[r.chart_number].total_coders - 8} more coder
                          {chartDetail[r.chart_number].total_coders - 8 !== 1 ? 's' : ''} — lowest eight shown
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
          {rows.length > shown.length && (
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 12 }}>
              <span style={{ fontSize: 11, color: '#9ca3af' }}>{rows.length - shown.length} more</span>
              <button onClick={() => setByChartPage(n => n + 1)}
                style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 14px' }}>
                Load more
              </button>
            </div>
          )}
        </div>
        )
      })()}

      {/* Error Analysis — the unit is the ERROR, not a coder or a chart. */}
      {tab === 'errors' && (() => {
        const d = errorData
        const PATTERN_META: Record<string, { color: string; bg: string }> = {
          'Team-wide': { color: '#991b1b', bg: '#fee2e2' },
          'One chart': { color: '#92400e', bg: '#fef3c7' },
          'One coder': { color: '#1d4ed8', bg: '#dbeafe' },
          'Scattered': { color: '#6b7280', bg: '#f3f4f6' },
        }
        // Search and pattern ran on the server, so they reach every code, not
        // just the loaded ones. Paging is back in the browser: it is instant,
        // and no round trip can fail halfway through and look like a shorter
        // list.
        const returned = d?.codes ?? []
        const codes = returned.slice(0, errorPage * ERROR_PAGE)
        const matching = d?.matching_codes ?? returned.length
        return (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>

          {/* Controls above the gate — a filter that empties the tab must not
              take itself with it. */}
          <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' as const }}>
              <span style={{ fontSize: 11, fontWeight: 700, color: '#9ca3af', textTransform: 'uppercase' as const, letterSpacing: 0.5, width: 56 }}>Issue</span>
              {/* Derived from what the data actually contains, plus whatever
                  is currently selected. A hardcoded list silently drops a new
                  issue type the moment grading adds one — the same staleness
                  that put Surgery on the wrong pass threshold. */}
              {['', ...new Set([...(d?.by_issue_type || []).map((e: any) => e.type),
                                ...(errorIssue ? [errorIssue] : [])])].map(t => (
                <button key={t || 'all'} onClick={() => { setErrorIssue(t); setErrorPage(1) }}
                  style={{ padding: '4px 11px', borderRadius: 20, fontSize: 12, fontWeight: 600, cursor: 'pointer',
                    background: errorIssue === t ? '#4f46e5' : '#f3f4f6',
                    color: errorIssue === t ? '#fff' : '#374151',
                    border: '1px solid ' + (errorIssue === t ? '#4f46e5' : '#e5e7eb') }}>
                  {t ? t.replace(/_/g, ' ') : 'All'}
                </button>
              ))}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' as const }}>
              <span style={{ fontSize: 11, fontWeight: 700, color: '#9ca3af', textTransform: 'uppercase' as const, letterSpacing: 0.5, width: 56 }}>Section</span>
              {['', ...new Set([...(d?.by_section || []).map((e: any) => e.section),
                                ...(errorSection ? [errorSection] : [])])].map(t => (
                <button key={t || 'all'} onClick={() => { setErrorSection(t); setErrorPage(1) }}
                  style={{ padding: '4px 11px', borderRadius: 20, fontSize: 12, fontWeight: 600, cursor: 'pointer',
                    background: errorSection === t ? '#0f766e' : '#f3f4f6',
                    color: errorSection === t ? '#fff' : '#374151',
                    border: '1px solid ' + (errorSection === t ? '#0f766e' : '#e5e7eb') }}>
                  {t || 'All'}
                </button>
              ))}
              <span style={{ marginLeft: 'auto', display: 'inline-flex', gap: 8, alignItems: 'center' }}>
                <SearchBox width={180} placeholder="Find a code…" value={errorSearch}
                  onChange={v => { setErrorSearch(v); setErrorPage(1) }} />
                {(errorIssue || errorSection || errorSearch || errorPattern) && (
                  <button onClick={() => { setErrorIssue(''); setErrorSection(''); setErrorSearch(''); setErrorPattern(''); setErrorPage(1) }}
                    style={{ fontSize: 12, fontWeight: 700, color: '#dc2626', background: 'none', border: '1px solid #fecaca', borderRadius: 6, padding: '5px 11px', cursor: 'pointer' }}>
                    Reset
                  </button>
                )}
                <button
                  title="Excel: insights, breakdowns and every matching code — same filters, without the paging"
                  onClick={() => downloadErrorAnalysisXlsx(filters, scope, {
                    section: errorSection, issueType: errorIssue,
                    codeSearch: errorSearch, pattern: errorPattern,
                    includeScattered: showScattered,
                  })}
                  style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 12px' }}>
                  Export to Excel
                </button>
              </span>
            </div>
          </div>

          {!d ? <div style={styles.emptyState}>Loading…</div> : d.total_errors === 0 ? (
            <div style={styles.emptyState}>
              {errorIssue || errorSection ? 'No errors match these filters.' : 'No graded errors yet.'}
            </div>
          ) : (
            <>
              {/* Commentary first. The charts show WHAT; this says what it
                  means and what to do — which is the reason a trainer opened
                  the tab. Each line clears a threshold before appearing, so
                  it stays silent rather than narrating noise. */}
              {d.commentary?.length > 0 && (
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div style={sectionLabel}>Error Insights</div>
                  {/* Above the findings: it changes how all of them read. */}
                  {d.not_represented?.length > 0 && (
                    <div style={{ background: '#fef3c7', border: '1px solid #fde68a', borderRadius: 8, padding: '9px 12px', fontSize: 12, color: '#92400e', lineHeight: 1.5 }}>
                      <strong>Not covered here:</strong> {d.not_represented.join(', ')}. These grade without
                      code-level feedback, so "0 errors" above means not measured — not clean.
                    </div>
                  )}
                  {[...d.commentary, ...(showAllInsights ? (d.commentary_more || []) : [])].map((n: any, i: number) => {
                    const meta: Record<string, { c: string; bg: string; icon: string }> = {
                      curriculum: { c: '#991b1b', bg: '#fee2e2', icon: '👥' },
                      key:        { c: '#92400e', bg: '#fef3c7', icon: '🔑' },
                      coaching:   { c: '#1d4ed8', bg: '#dbeafe', icon: '👤' },
                      focus:      { c: '#3730a3', bg: '#eef2ff', icon: '◎' },
                      good:       { c: '#166534', bg: '#dcfce7', icon: '↓' },
                      warn:       { c: '#92400e', bg: '#fef3c7', icon: '↑' },
                      info:       { c: '#374151', bg: '#f9fafb', icon: '·' },
                    }
                    const m = meta[n.kind] || meta.info
                    return (
                      <div key={i} style={{ display: 'flex', gap: 10, alignItems: 'flex-start', background: m.bg, border: `1px solid ${m.c}22`, borderRadius: 8, padding: '9px 12px' }}>
                        <span style={{ fontSize: 13 }}>{m.icon}</span>
                        <span style={{ fontSize: 12.5, color: m.c, lineHeight: 1.5 }}>{n.text}</span>
                      </div>
                    )
                  })}
                  {/* Ranked by what to act on first and cut to six — eleven
                      lines of advice gets skimmed and acted on nowhere. The
                      rest is held, not dropped. */}
                  {d.commentary_more?.length > 0 && (
                    <button onClick={() => setShowAllInsights(v => !v)}
                      style={{ alignSelf: 'flex-start', fontSize: 11, fontWeight: 700, color: '#4f46e5',
                               background: 'none', border: 'none', cursor: 'pointer', padding: 0 }}>
                      {showAllInsights ? 'Show fewer' : `${d.commentary_more.length} more finding${d.commentary_more.length !== 1 ? 's' : ''}`}
                    </button>
                  )}
                </div>
              )}

              <div style={styles.statsRow}>
                <Box label="Total Errors" value={d.total_errors} />
                <Box label="Errors per Chart" value={d.errors_per_chart}
                  hint="normalised for how much practice happened" />
                <Box label="Distinct Codes" value={d.total_codes} />
                <Box label="Graded Charts" value={d.graded_charts} />
                {/* Ranked on errors PER CHART. On raw counts the "cleanest"
                    specialty is just the least practised one. */}
                <NameBox label="Most Errors" color="#dc2626"
                  name={d.worst_specialty?.specialty}
                  figure={d.worst_specialty ? `${d.worst_specialty.errors_per_chart} per chart` : undefined}
                  hint={d.worst_specialty ? `${d.worst_specialty.errors} over ${d.worst_specialty.charts} charts` : 'not enough graded work to rank'} />
                <NameBox label="Fewest Errors" color="#16a34a"
                  name={d.best_specialty?.specialty}
                  figure={d.best_specialty ? `${d.best_specialty.errors_per_chart} per chart` : undefined}
                  hint={d.best_specialty ? `${d.best_specialty.errors} over ${d.best_specialty.charts} charts` : `needs ${d.min_charts_to_rank}+ graded charts`} />
              </div>

              {/* Coders, ranked on ERROR DENSITY.
                  Not on score — that is the Coder Profile tab's question. This
                  one is about errors, and errors per chart is the only measure
                  that does not just rank people by how much they practised. */}
              {errorCoders?.coders?.length > 0 && (() => {
                const ec = errorCoders
                const ADVICE_META: Record<string, { c: string; bg: string; icon: string }> = {
                  coaching:   { c: '#1d4ed8', bg: '#dbeafe', icon: '👤' },
                  curriculum: { c: '#991b1b', bg: '#fee2e2', icon: '👥' },
                  good:       { c: '#166534', bg: '#dcfce7', icon: '★' },
                  info:       { c: '#374151', bg: '#f9fafb', icon: '·' },
                }
                const DIR: Record<string, { t: string; c: string }> = {
                  improving: { t: '↓ improving', c: '#16a34a' },
                  worsening: { t: '↑ worsening', c: '#dc2626' },
                  steady:    { t: '→ steady', c: '#6b7280' },
                }

                const CoderCard = ({ r, rank, tone }: any) => {
                  const open = expandedErrCoder === r.coder_id
                  const dir = r.direction ? DIR[r.direction] : null
                  return (
                    <div style={{ border: '1px solid #e5e7eb', borderRadius: 10, background: '#fff', overflow: 'hidden' }}>
                      <div onClick={() => setExpandedErrCoder(open ? null : r.coder_id)}
                        style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', cursor: 'pointer',
                                 borderLeft: `3px solid ${tone}` }}>
                        <span style={{ fontSize: 11, fontWeight: 800, color: '#9ca3af', width: 16 }}>{rank}</span>
                        <span style={{ flex: 1, minWidth: 0 }}>
                          <div style={{ fontWeight: 700, fontSize: 13 }}>{coderLink(r.coder_name)}</div>
                          {r.emp_id && r.emp_id !== r.coder_name && (
                            <div style={{ fontSize: 10, color: '#9ca3af' }}>{r.emp_id}</div>
                          )}
                        </span>
                        {/* All three figures, labelled. The rate is what the
                            ranking uses, but it hides its own denominator —
                            1.0 reads very differently over 6 charts and 600. */}
                        <span style={{ display: 'flex', gap: 14, textAlign: 'center' as const }}>
                          <span>
                            <div style={{ fontSize: 15, fontWeight: 800, color: tone }}>{r.errors_per_chart}</div>
                            <div style={{ fontSize: 9, color: '#9ca3af' }}>per chart</div>
                          </span>
                          <span>
                            <div style={{ fontSize: 15, fontWeight: 700, color: '#374151' }}>{r.errors}</div>
                            <div style={{ fontSize: 9, color: '#9ca3af' }}>errors</div>
                          </span>
                          <span>
                            <div style={{ fontSize: 15, fontWeight: 700, color: '#374151' }}>{r.charts}</div>
                            <div style={{ fontSize: 9, color: '#9ca3af' }}>charts</div>
                          </span>
                        </span>
                        {dir && <span style={{ fontSize: 10, fontWeight: 700, color: dir.c, whiteSpace: 'nowrap' as const }}>{dir.t}</span>}
                        <span style={{ fontSize: 11, color: '#9ca3af' }}>{open ? '▲' : '▼'}</span>
                      </div>
                      {open && (
                        <div style={{ padding: '10px 12px', borderTop: '1px solid #f3f4f6', background: '#fafafa', display: 'flex', flexDirection: 'column', gap: 10 }}>
                          {/* Their own rate over time — improving means improving
                              for them, not relative to anyone else. */}
                          {r.trend.length > 1 && (
                            <ResponsiveContainer width="100%" height={90}>
                              <LineChart data={r.trend} margin={{ left: 0, right: 8, top: 4, bottom: 0 }}>
                                <XAxis dataKey="month" tick={{ fontSize: 9 }} />
                                <YAxis tick={{ fontSize: 9 }} width={26} />
                                <Tooltip contentStyle={{ fontSize: 11, borderRadius: 8 }}
                                  formatter={(v: any, n: any) => [v, n === 'errors_per_chart' ? 'Errors per chart' : n]} />
                                <Line type="monotone" dataKey="errors_per_chart" stroke={tone} strokeWidth={2} dot={{ r: 3 }} />
                              </LineChart>
                            </ResponsiveContainer>
                          )}
                          {r.advice.map((a: any, i: number) => {
                            const m = ADVICE_META[a.kind] || ADVICE_META.info
                            return (
                              <div key={i} style={{ display: 'flex', gap: 8, background: m.bg, border: `1px solid ${m.c}22`, borderRadius: 8, padding: '8px 10px' }}>
                                <span style={{ fontSize: 12 }}>{m.icon}</span>
                                <span style={{ fontSize: 12, color: m.c, lineHeight: 1.5 }}>{a.text}</span>
                              </div>
                            )
                          })}
                          {r.top_codes.length > 0 && (
                            <div style={{ fontSize: 11, color: '#6b7280' }}>
                              Most missed:{' '}
                              <DescribedCodes codes={r.top_codes.map((c: any) => c.code)}>{describe => r.top_codes.map((c: any, k: number) => (
                                <span key={c.code}>
                                  {k > 0 && ' · '}
                                  <span title={describe(c.code) || undefined} style={{ cursor: describe(c.code) ? 'help' : undefined, borderBottom: describe(c.code) ? '1px dotted #9ca3af' : undefined }}>
                                    {c.code}
                                  </span> ({c.count})
                                </span>
                              ))}</DescribedCodes>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )
                }

                return (
                  <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px' }}>
                    <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' as const, marginBottom: 12 }}>
                      <div style={sectionLabel}>Coders by Error Rate</div>
                      <span style={{ fontSize: 11, color: '#9ca3af' }}>
                        errors per graded chart · team average {ec.team?.errors_per_chart}
                        {ec.excluded_thin > 0 && ` · ${ec.excluded_thin} coder(s) under ${ec.min_charts} charts not ranked`}
                      </span>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                      <div>
                        <div style={{ fontSize: 11, fontWeight: 700, color: '#166534', marginBottom: 8 }}>
                          Coders with few errors
                        </div>
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                          {ec.top.map((r: any, i: number) => <CoderCard key={r.coder_id} r={r} rank={i + 1} tone="#16a34a" />)}
                        </div>
                      </div>
                      <div>
                        <div style={{ fontSize: 11, fontWeight: 700, color: '#991b1b', marginBottom: 8 }}>
                          Coders with most errors
                        </div>
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                          {ec.bottom.length === 0
                            ? <div style={{ fontSize: 12, color: '#9ca3af' }}>Only one ranked coder — no comparison to draw.</div>
                            : ec.bottom.map((r: any, i: number) => <CoderCard key={r.coder_id} r={r} rank={i + 1} tone="#dc2626" />)}
                        </div>
                      </div>
                    </div>
                  </div>
                )
              })()}

              {/* Where the errors are: by type and by section, side by side. */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px' }}>
                  <div style={sectionLabel}>By Issue Type</div>
                  <ResponsiveContainer width="100%" height={barHeight(d.by_issue_type.length, 34, 120)}>
                    <BarChart data={d.by_issue_type.map((e: any) => ({ ...e, label: e.type.replace(/_/g, ' ') }))}
                      layout="vertical" margin={{ left: 8, right: 40, top: 2, bottom: 2 }}>
                      <XAxis type="number" tick={{ fontSize: 10 }} />
                      <YAxis type="category" dataKey="label" width={110} tick={{ fontSize: 11 }} />
                      <Tooltip formatter={(v: any, _n: any, p: any) => [`${v} (${p.payload.pct}%)`, 'Errors']}
                        contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                      <Bar dataKey="count" radius={[0, 6, 6, 0]} fill="#4f46e5" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px' }}>
                  <div style={sectionLabel}>By Section</div>
                  <ResponsiveContainer width="100%" height={barHeight(d.by_section.length, 34, 120)}>
                    <BarChart data={d.by_section} layout="vertical" margin={{ left: 8, right: 40, top: 2, bottom: 2 }}>
                      <XAxis type="number" tick={{ fontSize: 10 }} />
                      <YAxis type="category" dataKey="section" width={110} tick={{ fontSize: 11 }} />
                      <Tooltip formatter={(v: any, _n: any, p: any) => [`${v} (${p.payload.pct}%)`, 'Errors']}
                        contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                      <Bar dataKey="count" radius={[0, 6, 6, 0]} fill="#0f766e" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              {/* ── What the errors are ABOUT ──────────────────────────────
                  Every panel above groups administratively — by type, by
                  section, by coder. These group clinically, which is the
                  question a trainer is actually asking. Inpatient work carries
                  all three; everything else carries chapters only, because
                  outpatient procedures are CPT and this app does not hold CPT. */}
              {(d.by_chapter?.length > 0 || d.by_ccmcc?.length > 0
                || Object.keys(d.by_pcs_axis || {}).length > 0) && (
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px' }}>
                  <div style={sectionLabel}>
                    What The Errors Are About
                    <span style={{ fontWeight: 600, textTransform: 'none' as const, letterSpacing: 0, color: '#9ca3af', marginLeft: 8 }}>
                      — a share of errors, not a difficulty rate: a chapter is
                      here because these charts use it, not only because it is hard
                    </span>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                    {d.by_chapter?.length > 0 && (
                      <ClinicalAxis title="Diagnosis Chapter" rows={d.by_chapter} color="#4f46e5" />
                    )}
                    {d.by_ccmcc?.length > 0 && (
                      <ClinicalAxis title="CC / MCC (secondary diagnoses)" rows={d.by_ccmcc} color="#b45309" />
                    )}
                    {Object.entries(d.by_pcs_axis || {}).map(([axis, rows]: any) => (
                      <ClinicalAxis key={axis} color="#0f766e" rows={rows}
                        title={'PCS ' + axis.replace(/_/g, ' ').replace(/\b\w/g, (m: string) => m.toUpperCase())} />
                    ))}
                  </div>
                  {d.enrichment && (d.enrichment.licensed_cpt > 0 || d.enrichment.not_in_edition > 0) && (
                    <div style={{ fontSize: 11, color: '#9ca3af', marginTop: 10 }}>
                      {d.enrichment.described} of {d.enrichment.described + d.enrichment.licensed_cpt + d.enrichment.not_in_edition} errors described
                      {d.enrichment.licensed_cpt > 0 && <> · {d.enrichment.licensed_cpt} CPT (not carried — AMA licence)</>}
                      {d.enrichment.not_in_edition > 0 && <> · {d.enrichment.not_in_edition} not in the loaded edition</>}
                    </div>
                  )}
                </div>
              )}

              {/* Unspecified-code usage.
                  The only figure on this tab with a real denominator: it is
                  computed over every diagnosis SUBMITTED, not over the errors,
                  so it is a rate rather than a share. Usage is a habit —
                  sometimes unspecified is the right code — and the drops below
                  are where it was not. */}
              {specificity?.available && specificity.team?.rate !== null && (
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px' }}>
                  <div style={sectionLabel}>
                    Unspecified Code Usage
                    <span style={{ fontWeight: 600, textTransform: 'none' as const, letterSpacing: 0, color: '#9ca3af', marginLeft: 8 }}>
                      — of {specificity.team.resolved} diagnoses submitted, not of the errors
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'baseline', gap: 14, marginBottom: 10 }}>
                    <span style={{ fontSize: 30, fontWeight: 800, color: '#b45309', letterSpacing: -1 }}>
                      {specificity.team.rate}%
                    </span>
                    <span style={{ fontSize: 12, color: '#6b7280' }}>
                      {specificity.team.unspecified} of {specificity.team.resolved} submitted diagnoses were unspecified codes.
                      Not an error in itself — sometimes unspecified is what the documentation supports.
                    </span>
                  </div>
                  {specificity.drops?.length > 0 && (
                    <>
                      <div style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase' as const, letterSpacing: 0.4, margin: '10px 0 6px' }}>
                        Where it was wrong — a specific code was expected
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column' as const, gap: 6 }}>
                        {specificity.drops.slice(0, 6).map((dr: any) => (
                          <div key={dr.coded + dr.expected} style={{ fontSize: 12, display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' as const }}>
                            <code style={{ fontWeight: 700, color: '#b45309' }}>{dr.coded}</code>
                            <span style={{ color: '#9ca3af' }}>{dr.coded_description}</span>
                            <span style={{ color: '#9ca3af' }}>→</span>
                            <code style={{ fontWeight: 700, color: '#047857' }}>{dr.expected}</code>
                            <span style={{ color: '#9ca3af' }}>{dr.expected_description}</span>
                            <span style={{ color: '#6b7280', marginLeft: 'auto' }}>
                              {dr.count}× · {dr.coders_affected} coder{dr.coders_affected !== 1 ? 's' : ''}
                            </span>
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                  {specificity.charts_with_submissions < specificity.charts_in_scope && (
                    <div style={{ fontSize: 11, color: '#9ca3af', marginTop: 10 }}>
                      Read from {specificity.charts_with_submissions} of {specificity.charts_in_scope} charts in scope —
                      the rest predate the in-browser workflow and have no submitted codes stored.
                    </div>
                  )}
                </div>
              )}

              {d.trend.length > 1 && (
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px' }}>
                  <div style={sectionLabel}>
                    Errors Over Time — is it getting better?
                    <span style={{ fontWeight: 600, textTransform: 'none' as const, letterSpacing: 0, color: '#9ca3af', marginLeft: 8 }}>
                      — errors per graded chart, so growing practice volume does not read as decline
                    </span>
                  </div>
                  <ResponsiveContainer width="100%" height={160}>
                    <LineChart data={recent(d.trend, 12)} margin={{ left: 0, right: 16, top: 4, bottom: 4 }}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="month" tick={{ fontSize: 10 }} />
                      <YAxis tick={{ fontSize: 10 }} width={36} />
                      <Tooltip contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                      <Legend iconType="line" wrapperStyle={{ fontSize: 11 }} />
                      <Line type="monotone" dataKey="errors_per_chart" stroke="#dc2626" strokeWidth={2.5} dot={{ r: 4 }} name="Errors per chart" />
                      <Line type="monotone" dataKey="charts" stroke="#cbd5e1" strokeWidth={1.5} dot={false} name="Charts graded" />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}

              {/* The heart of it: what each code's spread means to do about it. */}
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' as const }}>
                <span style={{ fontSize: 11, fontWeight: 700, color: '#9ca3af', textTransform: 'uppercase' as const, letterSpacing: 0.5 }}>Pattern</span>
                {['', 'Team-wide', 'One chart', 'One coder', 'Scattered'].map(t => (
                  <button key={t || 'all'} onClick={() => { setErrorPattern(t); setErrorPage(1) }}
                    title={t ? `${d.pattern_counts?.[t] ?? 0} code(s)` : `${d.total_codes} codes in total`}
                    style={{ padding: '4px 11px', borderRadius: 20, fontSize: 12, fontWeight: 700, cursor: 'pointer',
                      background: errorPattern === t ? (PATTERN_META[t]?.color || '#374151') : (PATTERN_META[t]?.bg || '#f3f4f6'),
                      color: errorPattern === t ? '#fff' : (PATTERN_META[t]?.color || '#374151'),
                      border: '1px solid ' + (PATTERN_META[t]?.color || '#e5e7eb') + '40' }}>
                    {t || 'All patterns'}
                    {t && d.pattern_counts?.[t] != null && ` (${d.pattern_counts[t]})`}
                  </button>
                ))}
                <span style={{ fontSize: 11, color: '#9ca3af', marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                  <span>
                    Showing {codes.length} of {matching}
                    {d.scattered_hidden ? ' actionable codes' : ' codes'}
                  </span>
                  {/* Held back, never dropped — and the count is always shown,
                      so nothing is missing without saying so. */}
                  {d.scattered_codes > 0 && (
                    <button onClick={() => { setShowScattered(v => !v); setErrorPage(1) }}
                      title="Codes seen too few times to call a pattern — counted, but nothing to act on yet"
                      style={{ fontSize: 11, fontWeight: 700, color: '#4f46e5', background: 'none',
                               border: '1px solid #e0e7ff', borderRadius: 6, padding: '3px 10px', cursor: 'pointer' }}>
                      {showScattered ? `Hide ${d.scattered_codes} scattered` : `${d.scattered_codes} scattered hidden — show`}
                    </button>
                  )}
                </span>
              </div>

              <div style={styles.table}>
                <div style={{ ...styles.tableHeader, gridTemplateColumns: '130px 70px 80px 80px 1fr 130px' }}>
                  <span>Code</span><span>Times</span><span>Coders</span><span>Charts</span>
                  <span>What it means</span><span>Section</span>
                </div>
                {codes.map((c: any, i: number) => {
                  const meta = PATTERN_META[c.pattern] || PATTERN_META['Scattered']
                  const open = expandedCode === c.code
                  return (
                    <div key={c.code}>
                      <div className={!open ? (i % 2 === 1 ? 'pl-tr-alt' : 'pl-tr') : ''}
                        onClick={() => toggleCodeDetail(c.code)}
                        style={{ ...styles.tableRow, gridTemplateColumns: '130px 70px 80px 80px 1fr 130px', cursor: 'pointer', alignItems: 'center', background: open ? '#f5f3ff' : undefined }}>
                        <span style={{ fontWeight: 700, color: '#4f46e5' }}>{open ? '▾ ' : '▸ '}{c.code}</span>
                        <span style={{ fontWeight: 700 }}>{c.count}</span>
                        <span>{c.coders_affected}</span>
                        <span>{c.charts_affected}</span>
                        <span style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' as const }}>
                          <span style={{ fontSize: 10, fontWeight: 700, background: meta.bg, color: meta.color, padding: '2px 8px', borderRadius: 10, whiteSpace: 'nowrap' as const }}>
                            {c.pattern}
                          </span>
                          <span style={{ fontSize: 11, color: '#6b7280' }}>{c.pattern_reason}</span>
                        </span>
                        <span style={{ fontSize: 11, color: '#6b7280' }}>
                          {c.top_section}
                          {c.last_seen && <div style={{ fontSize: 10, color: '#9ca3af' }}>last {c.last_seen.slice(0, 10)}</div>}
                        </span>
                      </div>
                      {open && (
                        <div style={{ padding: '12px 16px', background: '#fafafa', borderBottom: '1px solid #ede9fe', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                          {/* What the code IS, before who missed it. A drilldown
                              that lists coders without saying what the code
                              means asks the reader to already know. */}
                          <CodeIdentity info={codeDetail[detailKey(c.code)]?.info} />
                          <div>
                            <div style={sectionLabel}>Who</div>
                            {!codeDetail[detailKey(c.code)] ? <div style={{ fontSize: 12, color: '#9ca3af' }}>Loading…</div>
                              : codeDetail[detailKey(c.code)].coders.slice(0, 8).map((x: any) => (
                                <div key={(x.emp_id || x.coder_name)} style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid #f3f4f6', fontSize: 12 }}>
                                  {coderLink(x.coder_name)}
                                  <span style={{ color: '#6b7280' }}>{x.count}× on {x.charts} chart{x.charts !== 1 ? 's' : ''}</span>
                                </div>
                              ))}
                          </div>
                          <div>
                            <div style={sectionLabel}>Where</div>
                            {!codeDetail[detailKey(c.code)] ? <div style={{ fontSize: 12, color: '#9ca3af' }}>Loading…</div>
                              : codeDetail[detailKey(c.code)].charts.slice(0, 8).map((x: any) => (
                                <div key={x.chart_number} style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid #f3f4f6', fontSize: 12 }}>
                                  <span style={{ fontWeight: 700, color: '#4f46e5', cursor: 'pointer' }}
                                    onClick={e => { e.stopPropagation(); setByChartSearch(x.chart_number); setTab('chart') }}>
                                    {x.chart_number}
                                  </span>
                                  <span style={{ color: '#6b7280' }}>{x.count}× by {x.coders} coder{x.coders !== 1 ? 's' : ''}</span>
                                </div>
                              ))}
                          </div>
                          <div style={{ gridColumn: '1 / -1', fontSize: 11, color: '#6b7280' }}>
                            Issue mix: {c.issue_breakdown.map((b: any) => `${b.type.replace(/_/g, ' ')} ${b.count}`).join(' · ')}
                            {c.specialties.length > 0 && ` · ${c.specialties.join(', ')}`}
                          </div>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
              {returned.length > codes.length && (
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 12 }}>
                  <span style={{ fontSize: 11, color: '#9ca3af' }}>{returned.length - codes.length} more</span>
                  <button onClick={() => setErrorPage(n => n + 1)} style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 14px' }}>
                    Load more
                  </button>
                </div>
              )}
            </>
          )}
        </div>
        )
      })()}

      {tab === 'batch' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {/* Under the Direct scope every row IS a direct assignment, so
              calling the column "Batch" describes nothing on screen. */}
          {/* The old copy said "close a batch after grading". Closing has
              nothing to do with it — the endpoint skips any batch with no
              scored results and includes open ones freely. It sent people to
              close batches to fix an emptiness that closing does not fix. */}
          {byBatch.length === 0 ? (
            <div style={styles.emptyState}>
              No graded {unitPlural} yet — this tab shows {unitPlural} that have at least one graded
              result, open or closed. Grade a submission to see trends over time.
            </div>
          ) : (
            <>
              <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '18px 16px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16, flexWrap: 'wrap' as const }}>
                  <div style={{ fontSize: 13, fontWeight: 700, color: '#111' }}>Pass Rate &amp; Avg Grading Score Over {unitLabel === 'Assignment' ? 'Assignments' : 'Batches'}</div>
                  {/* A trend line stops being readable long before it stops
                      being drawable. Windowed to the most recent, because the
                      question a trend answers is "where is this heading". */}
                  <button
                    title="Export this table to Excel — same rows, filters and scope"
                    onClick={() => downloadBatchAnalyticsXlsx(filters, scope)}
                    style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 12px', marginLeft: byBatch.length > TREND_WINDOWS[0] ? 8 : 'auto' }}>
                    Export to Excel
                  </button>
                  {byBatch.length > TREND_WINDOWS[0] && (
                    <div style={{ display: 'flex', gap: 4, marginLeft: 'auto', alignItems: 'center' }}>
                      <span style={{ fontSize: 11, color: '#9ca3af' }}>Show last</span>
                      {[...TREND_WINDOWS, 'all' as const].map(w => (
                        <button key={String(w)} onClick={() => setTrendWindow(w)}
                          style={{
                            fontSize: 11, fontWeight: 700, padding: '3px 9px', borderRadius: 6, cursor: 'pointer',
                            border: '1px solid ' + (trendWindow === w ? '#0f766e' : '#e5e7eb'),
                            background: trendWindow === w ? '#0f766e' : '#fff',
                            color: trendWindow === w ? '#fff' : '#6b7280',
                          }}>{w === 'all' ? 'All' : w}</button>
                      ))}
                      <span style={{ fontSize: 11, color: '#9ca3af', marginLeft: 4 }}>of {byBatch.length}</span>
                    </div>
                  )}
                </div>
                <ResponsiveContainer width="100%" height={240}>
                  <LineChart data={recent(byBatch, trendWindow).map(b => ({ ...b, label: axisLabel(b.batch_name) }))} margin={{ left: 10, right: 20, top: 8, bottom: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="label" tick={{ fontSize: 11 }} interval={tickInterval(recent(byBatch, trendWindow).length)} angle={-20} textAnchor="end" height={52} />
                    <YAxis domain={[0, 100]} tickFormatter={v => `${v}%`} tick={{ fontSize: 11 }} />
                    <Tooltip formatter={(v: any, name: any) => [`${v}%`, name === 'pass_rate' ? 'Pass Rate' : 'Avg Grading Score']} contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                    <Legend formatter={n => n === 'pass_rate' ? 'Pass Rate' : 'Avg Grading Score'} />
                    <Line type="monotone" dataKey="pass_rate" stroke="#16a34a" strokeWidth={2.5} dot={{ r: 5, fill: '#16a34a' }} activeDot={{ r: 7 }} />
                    <Line type="monotone" dataKey="avg_score" stroke="#4f46e5" strokeWidth={2.5} dot={{ r: 5, fill: '#4f46e5' }} activeDot={{ r: 7 }} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <div style={styles.table}>
                <div style={{ ...styles.tableHeader, gridTemplateColumns: '1.8fr 96px 90px 64px 64px 90px 90px 140px' }}>
                  <span>{unitLabel}</span><span>Specialty</span><span>Created</span>
                  <span>Coders</span><span>Charts</span>
                  <span>Avg Grading Score</span><span>Chart Pass Rate</span><span></span>
                </div>
                {/* Newest first here, oldest first in the chart above. A table
                    is read top-down for "what happened lately"; a trend line is
                    meaningless unless time runs left to right. */}
                {[...byBatch].reverse().map((r: any, i: number) => {
                  const pt = thresholdFor(r.specialty)
                  const belowTarget = r.avg_score < pt || r.pass_rate < PASS_RATE_TARGET
                  const lowSample = r.graded_count < LOW_SAMPLE
                  return (
                    <div key={r.batch_id} className={i % 2 === 1 ? 'pl-tr-alt' : 'pl-tr'} style={{ ...styles.tableRow, gridTemplateColumns: '1.8fr 96px 90px 64px 64px 90px 90px 140px', alignItems: 'center' }}>
                      <span style={{ fontWeight: 600, fontSize: 13, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' as const }}>
                        {r.batch_name}
                        {belowTarget && <span title={`Avg below the ${pt}% pass mark, or under ${PASS_RATE_TARGET}% of charts passing`}
                          style={{ fontSize: 10, fontWeight: 700, background: '#fef3c7', color: '#92400e', padding: '1px 7px', borderRadius: 10 }}>Below target</span>}
                        {lowSample && <span title={`Fewer than ${LOW_SAMPLE} graded charts — these percentages move a lot on one result`}
                          style={{ fontSize: 10, fontWeight: 700, background: '#f3f4f6', color: '#6b7280', padding: '1px 7px', borderRadius: 10 }}>Low sample</span>}
                      </span>
                      <span style={{ fontSize: 12, color: '#6b7280' }}>{r.specialty}</span>
                      <span style={{ fontSize: 12, color: '#6b7280' }} title={r.last_graded_at ? `Last graded ${r.last_graded_at.slice(0, 10)}` : undefined}>
                        {r.created_at ? r.created_at.slice(0, 10) : '—'}
                      </span>
                      <span>{r.coder_count}</span>
                      <span title={`${r.graded_count} graded results across ${r.chart_count} charts`}>{r.chart_count}</span>
                      <span style={{ fontWeight: 700, color: sc(r.avg_score, r.specialty) }}>{r.avg_score}%</span>
                      <span style={{ fontWeight: 700, color: rc(r.pass_rate) }}>{r.pass_rate}%</span>
                      <span style={{ display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                        {/* Every row here has graded results by definition —
                            the endpoint skips batches without them — so this
                            is never the disabled case the batch list has. */}
                        <button title="Batch performance report (PDF)"
                          onClick={async () => {
                            try { await downloadBatchReportPdf(r.batch_id) }
                            catch { toast.error(`No report could be generated for ${r.batch_name}`) }
                          }}
                          style={{ fontSize: 11, fontWeight: 700, color: '#0f766e', background: 'none', border: '1px solid #99f6e4', borderRadius: 6, padding: '4px 9px', cursor: 'pointer' }}>
                          PDF
                        </button>
                        {onOpenBatch && (
                          <button onClick={() => onOpenBatch(r.batch_id)}
                            style={{ fontSize: 11, fontWeight: 700, color: '#4f46e5', background: 'none', border: '1px solid #e0e7ff', borderRadius: 6, padding: '4px 9px', cursor: 'pointer' }}>
                            Details →
                          </button>
                        )}
                      </span>
                    </div>
                  )
                })}
              </div>
              {/* The date column and the date filter are not the same field.
                  Saying so is the fix — switching the filter to graded_at would
                  be worse, since a batch would then half-appear whenever its
                  results straddled the range boundary. */}
              <div style={{ fontSize: 11, color: '#9ca3af' }}>
                Created is when the {unitLabel.toLowerCase()} was set up, and is also what the date filter
                above narrows on — not when the work was graded. Hover a date for the last graded date.
                Chart Pass Rate is the share of graded charts that passed; the {unitLabel.toLowerCase()}
                {' '}results screen reports a per-coder pass rate instead.
              </div>
            </>
          )}
        </div>
      )}

      {tab === 'coder' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* Buttons sized to match the input so the row reads as one control
              strip rather than three items of different heights. */}
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' as const }}>
            <CoderPicker
              value={coderName}
              empId={coderEmpId}
              width={320}
              onSelect={(name, empId) => {
                setCoderName(name)
                setCoderEmpId(empId)
                if (name) fetchCoder(name, empId)
              }}
            />
            <button style={{ ...styles.primaryBtn, ...ctrlH }} onClick={loadCoderTrend} disabled={coderLoading}>
              {coderLoading ? 'Loading…' : 'Look Up'}
            </button>
            {/* Only offered when there is something to put in the report — it used
                to stay clickable with no data in range and opened a blank tab. */}
            {(coderSummary || coderTrend.length > 0) && (
              <button style={{ ...styles.outlineBtn, ...ctrlH }} onClick={async () => {
                try {
                  await downloadCoderReportPdf(loadedCoder, filters, loadedEmpId)
                } catch {
                  toast.error('No report could be generated for this coder in the selected range')
                }
              }}>
                PDF report
              </button>
            )}
            {(coderSummary || coderTrend.length > 0) && (
              <button style={{ ...styles.outlineBtn, ...ctrlH }}
                title="Excel: one row per graded chart for this coder"
                onClick={async () => {
                try { await downloadCoderPerformanceXlsx(filters, loadedCoder, loadedEmpId) }
                catch { toast.error('Could not export this coder') }
              }}>
                Export to Excel
              </button>
            )}
            {activeFilterCount > 0 && (coderSummary || coderTrend.length > 0) && (
              <span style={{ fontSize: 11, color: '#6b7280' }}>
                Figures below reflect the active filter
              </span>
            )}
          </div>

          {coderLoading ? (
            <div style={styles.emptyState}><Loader size={18} /> Loading {loadedCoder || coderName}…</div>
          ) : coderEmpty ? (
            /* Distinct from the initial prompt: we DID look, and the filter
               excluded everything. Saying so here is what stops the download
               button being the first sign of it. */
            <div style={{ ...styles.emptyState, color: '#b45309' }}>
              <div style={{ fontWeight: 700, marginBottom: 6 }}>
                No results for {loadedCoder} in the selected range
              </div>
              <div style={{ fontSize: 12 }}>
                {filters.from_date || filters.to_date
                  ? `Nothing graded between ${filters.from_date || 'the beginning'} and ${filters.to_date || 'today'}`
                  : 'This coder has no graded results'}
                {filters.specialty ? ` for ${filters.specialty}` : ''}.
                {activeFilterCount > 0 && ' Widen or clear the filter to see more.'}
              </div>
            </div>
          ) : !coderSummary && coderTrend.length === 0 ? (
            <div style={styles.emptyState}>Enter the coder's name and press Look Up to see their full performance profile — batch work and direct assignments together.</div>
          ) : (
            <>
              {/* Summary stat cards */}
              {coderSummary && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  {/* Identity, what they work on, and whether they are current.
                      "Charts Completed: 40" says nothing about whether that is
                      40 IP-DRG charts or 40 across six specialties, and nothing
                      about whether the last one was last week or last year. */}
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' as const, fontSize: 12, color: '#6b7280' }}>
                    {coderSummary.emp_id && <span style={{ fontWeight: 600 }}>Emp ID: {coderSummary.emp_id}</span>}
                    {(coderSummary.specialty_mix || []).map((m: any) => (
                      <span key={m.specialty} style={{ fontSize: 11, fontWeight: 700, background: '#f1f5f9', color: '#475569', padding: '2px 9px', borderRadius: 10 }}>
                        {m.specialty} · {m.charts} chart{m.charts !== 1 ? 's' : ''}
                      </span>
                    ))}
                    {coderSummary.last_activity && (() => {
                      const days = Math.floor((Date.now() - new Date(coderSummary.last_activity).getTime()) / 86400000)
                      const stale = days > 60
                      return (
                        <span title="Most recent graded result"
                          style={{ fontSize: 11, fontWeight: 700, marginLeft: 'auto',
                                   color: stale ? '#92400e' : '#6b7280',
                                   background: stale ? '#fef3c7' : '#f8fafc',
                                   padding: '2px 9px', borderRadius: 10 }}>
                          Last graded {coderSummary.last_activity.slice(0, 10)}
                          {stale ? ` · ${days} days ago` : ''}
                        </span>
                      )
                    })()}
                  </div>
                  <div style={{ fontSize: 11, color: '#9ca3af' }}>
                    Coder views include formal batch work and direct assignments together — team views exclude direct.
                  </div>
                  <div style={styles.statsRow}>
                    <div style={styles.statCard}>
                      <div style={styles.statValue}>{coderSummary.total_charts ?? 0}</div>
                      <div style={styles.statLabel}>Charts Completed</div>
                    </div>
                    <div style={styles.statCard}>
                      <div style={{ ...styles.statValue, color: '#16a34a' }}>{coderSummary.charts_passed ?? 0}</div>
                      <div style={styles.statLabel}>Charts Passed</div>
                    </div>
                    {coderSummary.weighted_accuracy != null && (
                      <div style={{ ...styles.statCard, background: '#fffbeb', borderLeft: '3px solid #f59e0b' }}>
                        <div style={{ ...styles.statValue, color: cc(coderSummary.weighted_accuracy, coderSummary.pass_threshold) }}>
                          {coderSummary.weighted_accuracy}%
                        </div>
                        <div style={styles.statLabel}>Grading Score</div>
                      </div>
                    )}
                    {coderSummary.cumulative_dpo?.overall_accuracy != null && (
                      <div style={{ ...styles.statCard, background: '#eef2ff', borderLeft: '3px solid #6366f1' }}>
                        <div style={{ ...styles.statValue, color: cc(coderSummary.cumulative_dpo.overall_accuracy, coderSummary.pass_threshold) }}>
                          {coderSummary.cumulative_dpo.overall_accuracy}%
                        </div>
                        <div style={styles.statLabel}>Overall accuracy (DPO)</div>
                      </div>
                    )}
                  </div>

                  {/* Accuracy breakdown */}
                  {coderSummary.cumulative_dpo && (coderSummary.cumulative_dpo.dx_accuracy != null || coderSummary.cumulative_dpo.proc_accuracy != null || coderSummary.cumulative_dpo.drg_accuracy != null) && (
                    <div style={{ background: '#f8faff', border: '1px solid #e0e7ff', borderRadius: 10, padding: '14px 18px' }}>
                      <div style={{ fontSize: 11, fontWeight: 700, color: '#6366f1', textTransform: 'uppercase' as const, letterSpacing: 0.6, marginBottom: 10 }}>
                        Element Accuracy
                        <span style={{ fontWeight: 600, textTransform: 'none' as const, letterSpacing: 0, color: '#9ca3af', marginLeft: 8 }}>
                          — batches and direct assignments in the selected date range, not all time
                        </span>
                      </div>
                      <div style={{ display: 'flex', gap: 20, flexWrap: 'wrap' as const }}>
                        {coderSummary.cumulative_dpo.dx_accuracy != null && (
                          <div style={{ textAlign: 'center' as const }}>
                            <div style={{ fontSize: 20, fontWeight: 800, color: cc(coderSummary.cumulative_dpo.dx_accuracy, coderSummary.pass_threshold) }}>{coderSummary.cumulative_dpo.dx_accuracy}%</div>
                            <div style={{ fontSize: 10, color: '#9ca3af', fontWeight: 600, textTransform: 'uppercase' as const, letterSpacing: 0.4 }}>Diagnosis accuracy</div>
                          </div>
                        )}
                        {coderSummary.cumulative_dpo.proc_accuracy != null && (
                          <div style={{ textAlign: 'center' as const }}>
                            <div style={{ fontSize: 20, fontWeight: 800, color: cc(coderSummary.cumulative_dpo.proc_accuracy, coderSummary.pass_threshold) }}>{coderSummary.cumulative_dpo.proc_accuracy}%</div>
                            <div style={{ fontSize: 10, color: '#9ca3af', fontWeight: 600, textTransform: 'uppercase' as const, letterSpacing: 0.4 }}>{coderSummary.proc_label || 'Procedure accuracy'}</div>
                          </div>
                        )}
                        {coderSummary.cumulative_dpo.drg_accuracy != null && (
                          <div style={{ textAlign: 'center' as const }}>
                            <div style={{ fontSize: 20, fontWeight: 800, color: cc(coderSummary.cumulative_dpo.drg_accuracy, coderSummary.pass_threshold) }}>{coderSummary.cumulative_dpo.drg_accuracy}%</div>
                            <div style={{ fontSize: 10, color: '#9ca3af', fontWeight: 600, textTransform: 'uppercase' as const, letterSpacing: 0.4 }}>DRG accuracy</div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Top / Bottom categories */}
                  {coderSummary.by_category?.length > 0 && (() => {
                    const cats: any[] = coderSummary.by_category
                    const pt = coderSummary.pass_threshold ?? 90
                    const weak = cats.filter((c: any) => c.avg_score < pt)
                    const splitAt = Math.min(3, Math.floor(cats.length / 2))
                    const top = cats.slice(0, splitAt)
                    const bottom = weak.length > 0 ? weak.slice(-Math.min(3, weak.length)).reverse() : []
                    return (
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                        <div style={{ background: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: 10, padding: '12px 14px' }}>
                          <div style={{ fontSize: 11, fontWeight: 700, color: '#166534', textTransform: 'uppercase' as const, letterSpacing: 0.5, marginBottom: 8 }}>Top Categories</div>
                          {top.map((c: any) => (
                            <div key={c.category} style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid #dcfce7', fontSize: 12 }}>
                              <span style={{ fontWeight: 600, color: '#111' }}>
                                {c.category}
                                {c.charts < 3 && <span title="Only one or two charts — not enough to call this a strength"
                                  style={{ marginLeft: 6, fontSize: 9, fontWeight: 700, background: '#f3f4f6', color: '#6b7280', padding: '1px 6px', borderRadius: 8 }}>thin</span>}
                              </span>
                              <span style={{ display: 'flex', gap: 8, color: '#6b7280' }}>
                                <span>{c.charts} charts</span>
                                <span style={{ fontWeight: 700, color: '#16a34a' }}>{c.avg_score}%</span>
                              </span>
                            </div>
                          ))}
                        </div>
                        <div style={{ background: bottom.length > 0 ? '#fff7ed' : '#f0fdf4', border: `1px solid ${bottom.length > 0 ? '#fed7aa' : '#bbf7d0'}`, borderRadius: 10, padding: '12px 14px' }}>
                          <div style={{ fontSize: 11, fontWeight: 700, color: bottom.length > 0 ? '#92400e' : '#166534', textTransform: 'uppercase' as const, letterSpacing: 0.5, marginBottom: 8 }}>Needs Work</div>
                          {bottom.length === 0 ? (
                            <div style={{ fontSize: 12, color: '#166534', fontWeight: 600 }}>None — every category is at or above {coderSummary.pass_threshold ?? 90}%</div>
                          ) : bottom.map((c: any) => (
                            <div key={c.category} style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid #fde68a', fontSize: 12 }}>
                              <span style={{ fontWeight: 600, color: '#111' }}>
                                {c.category}
                                {c.charts < 3 && <span title="Only one or two charts — too thin to act on"
                                  style={{ marginLeft: 6, fontSize: 9, fontWeight: 700, background: '#f3f4f6', color: '#6b7280', padding: '1px 6px', borderRadius: 8 }}>thin</span>}
                              </span>
                              <span style={{ display: 'flex', gap: 8, color: '#6b7280' }}>
                                <span>{c.charts} charts</span>
                                <span style={{ fontWeight: 700, color: cc(c.avg_score, pt) }}>{c.avg_score}%</span>
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )
                  })()}
                </div>
              )}

              {/* Score trend chart */}
              {coderTrend.length > 1 && (
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '18px 16px' }}>
                  <div style={{ fontSize: 13, fontWeight: 700, color: '#111', marginBottom: 16 }}>
                    Grading Score Trend — {coderName}
                    {coderTrend.length > 25 && <span style={{ fontWeight: 600, fontSize: 11, color: '#9ca3af', marginLeft: 8 }}>
                      most recent 25 of {coderTrend.length} — full history in the table below
                    </span>}
                  </div>
                  <ResponsiveContainer width="100%" height={200}>
                    <LineChart data={recent(coderTrend, 25).map(r => ({ ...r, label: axisLabel(r.batch_name, 14) }))} margin={{ left: 10, right: 20, top: 8, bottom: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="label" tick={{ fontSize: 11 }} interval={tickInterval(Math.min(coderTrend.length, 25))} angle={-20} textAnchor="end" height={52} />
                      <YAxis domain={[0, 100]} tickFormatter={v => `${v}%`} tick={{ fontSize: 11 }} />
                      <Tooltip formatter={(v: any) => [`${v}%`, 'Avg Grading Score']} contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                      <Line type="monotone" dataKey="avg_score" stroke="#4f46e5" strokeWidth={2.5} dot={{ r: 6, fill: '#4f46e5' }} activeDot={{ r: 8 }} name="Avg Grading Score" />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}

              {/* Batch history table */}
              {(coderSummary?.batches?.length > 0 || coderTrend.length > 0) && (() => {
                const rows: any[] = coderSummary?.batches?.length ? coderSummary.batches : coderTrend
                return (
                  <div style={styles.table}>
                    <div style={{ ...styles.tableHeader, gridTemplateColumns: '2fr 100px 100px 80px 80px 80px' }}>
                      <span>Batch</span><span>Specialty</span><span>Date</span><span>Charts</span><span>Avg Grading Score</span><span>Passed</span>
                    </div>
                    {rows.map((r: any, i: number) => {
                      const prev = rows[i - 1]
                      const delta = prev?.avg_score != null && r.avg_score != null ? round1(r.avg_score - prev.avg_score) : null
                      return (
                        <div key={r.batch_id} className={i % 2 === 1 ? 'pl-tr-alt' : 'pl-tr'} style={{ ...styles.tableRow, gridTemplateColumns: '2fr 100px 100px 80px 80px 80px' }}>
                          <span style={{ fontWeight: 600, fontSize: 13, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' as const }}>
                            {r.batch_name}
                            {/* A coder's history mixes both by design; without
                                this a run of one-off charts reads as batch work. */}
                            {r.is_direct_assignment && <span style={{ fontSize: 9, fontWeight: 700, background: '#ede9fe', color: '#7c3aed', padding: '1px 6px', borderRadius: 8 }}>Direct</span>}
                          </span>
                          <span style={{ fontSize: 12, color: '#6b7280' }}>{r.specialty || '—'}</span>
                          <span style={{ fontSize: 12, color: '#6b7280' }}>{r.created_at ? new Date(r.created_at).toLocaleDateString() : '—'}</span>
                          <span>{r.chart_count ?? r.charts ?? '—'}</span>
                          <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                            <span style={{ fontWeight: 700, color: cc(r.avg_score, coderSummary?.pass_threshold) }}>{r.avg_score != null ? `${r.avg_score}%` : '—'}</span>
                            {delta != null && <span style={{ fontSize: 11, fontWeight: 700, color: delta > 0 ? '#16a34a' : delta < 0 ? '#dc2626' : '#9ca3af' }}>{delta > 0 ? '↑' : delta < 0 ? '↓' : '→'}{Math.abs(delta)}%</span>}
                          </span>
                          <span style={{ fontWeight: 700, color: '#16a34a' }}>{r.charts_passed != null ? `${r.charts_passed}/${r.chart_count ?? r.charts ?? '?'}` : '—'}</span>
                        </div>
                      )
                    })}
                  </div>
                )
              })()}
            </>
          )}
        </div>
      )}

      {/* C: Topic Mastery */}
      {tab === 'category' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>

          {/* The specialty picker lives ABOVE the empty-state gate.
              Inside it, choosing a specialty with no data removed the picker
              along with everything else — the control that caused the empty
              state vanished with the results, so there was no way back to a
              specialty that had data short of reloading the app. */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' as const }}>
            <span style={{ fontSize: 12, fontWeight: 700, color: '#6b7280' }}>Specialty</span>
            <select value={topicSpecialty} onChange={e => { setTopicSpecialty(e.target.value); setTopicShowAll(false) }}
              style={{ ...styles.select, fontSize: 12, padding: '5px 10px', minWidth: 180 }}>
              <option value="">All specialties</option>
              {SPECIALTIES.map(sp => <option key={sp} value={sp}>{sp}</option>)}
            </select>
            {topicSpecialty && (
              <button onClick={() => { setTopicSpecialty(''); setTopicShowAll(false) }}
                style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 12px' }}>
                Show all specialties
              </button>
            )}
          </div>

          {!categoryData ? <div style={styles.emptyState}>Loading…</div> : categoryData.team.length === 0 ? (
            <div style={{ ...styles.emptyState, lineHeight: 1.7 }}>
              {topicSpecialty ? (
                <>
                  <div style={{ fontWeight: 700, color: '#b45309' }}>No graded {topicSpecialty} work in range</div>
                  <div style={{ fontSize: 12 }}>
                    Pick another specialty above, or{' '}
                    <button onClick={() => { setTopicSpecialty(''); setTopicShowAll(false) }}
                      style={{ background: 'none', border: 'none', color: '#4f46e5', cursor: 'pointer', fontWeight: 700, fontSize: 12, padding: 0 }}>
                      show all specialties
                    </button>.
                  </div>
                </>
              ) : 'No topic data yet — grade some batches first.'}
            </div>
          ) : (
            <>
              <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '18px 16px' }}>
                {/* Categories are free text entered at chart upload, so this
                    axis has no natural ceiling — 60 of them produced a chart
                    taller than three screens. Cut to the extremes, which is
                    what a "who stands out" chart is for; the full list is the
                    table directly below, which scrolls. */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 16, flexWrap: 'wrap' as const }}>
                  <div style={{ fontSize: 13, fontWeight: 700, color: '#111' }}>
                    Team Avg Grading Score by Topic
                    {categoryChartRows.length < topicRows.length && (
                      <span style={{ fontWeight: 600, fontSize: 11, color: '#9ca3af', marginLeft: 8 }}>
                        strongest and weakest {categoryChartRows.length} of {topicRows.length} — all {topicRows.length} in the table below
                      </span>
                    )}
                  </div>
                </div>
                <ResponsiveContainer width="100%" height={barHeight(categoryChartRows.length)}>
                  <BarChart data={categoryChartRows} layout="vertical" margin={{ left: 10, right: 40, top: 4, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" horizontal={false} />
                    <XAxis type="number" domain={[0, 100]} tickFormatter={v => `${v}%`} tick={{ fontSize: 11 }} />
                    <YAxis type="category" dataKey="category" tick={{ fontSize: 11 }} width={140} />
                    <Tooltip formatter={(v: any) => [`${v}%`]} contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                    <Bar dataKey="avg_score" name="Avg Grading Score" radius={[0, 4, 4, 0]}>
                      {categoryChartRows.map((entry: any, i: number) => {
                        // Each topic against its OWN pass mark; a fixed default
                        // colours a 90-threshold topic as if it were an 80.
                        const c = cc(entry.avg_score, entry.pass_threshold)
                        return <Cell key={i} fill={c === '#16a34a' ? '#22c55e' : c === '#d97706' ? '#f59e0b' : '#ef4444'} />
                      })}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' as const }}>
                <SearchBox width={240}
                  placeholder={`Search topics (${(categoryData.team || []).length} total)…`}
                  value={topicSearch}
                  onChange={v => { setTopicSearch(v); setTopicShowAll(false) }} />
                <span style={{ fontSize: 11, color: '#9ca3af' }}>
                  Showing {visibleTopics.length} of {topicRows.length}
                  {topicSpecialty ? ` in ${topicSpecialty}` : ''} · weakest first
                </span>
              </div>
              {/* Clickable topic rows with drill-through */}
              <div style={styles.table}>
                <div style={{ ...styles.tableHeader, gridTemplateColumns: '2fr 80px 80px 90px 110px' }}>
                  <span>Topic</span><span>Attempts</span><span>Pass Mark</span>
                  <span>Avg Grading Score</span><span>Chart Pass Rate</span>
                </div>
                {visibleTopics.length === 0 && (
                  /* Search box stays put — same reason as the specialty picker. */
                  <div style={{ ...styles.emptyState, padding: '16px 0' }}>
                    No topics match "{topicSearch.trim()}"
                  </div>
                )}
                {visibleTopics.map((cat: any, i: number) => {
                  const isExp = expandedCategory === cat.category
                  const catCharts = byChart.filter((c: any) => c.category === cat.category).sort((a: any, b: any) => a.avg_score - b.avg_score)
                  const catCoders = categoryData.coder_category.filter((r: any) => r.category === cat.category).sort((a: any, b: any) => a.avg_score - b.avg_score)
                  return (
                    <div key={cat.category}>
                      <div className={!isExp ? (i % 2 === 1 ? 'pl-tr-alt' : 'pl-tr') : ''} style={{ ...styles.tableRow, gridTemplateColumns: '2fr 80px 80px 90px 110px', cursor: 'pointer', background: isExp ? '#f5f3ff' : undefined, alignItems: 'center' }}
                        onClick={() => setExpandedCategory(isExp ? null : cat.category)}>
                        <span style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' as const }}>
                          {cat.category} <span style={{ fontSize: 11, color: '#9ca3af' }}>{isExp ? '▲' : '▼'}</span>
                          {/* Topic names are free text and repeat across
                              specialties — "Sepsis" exists in IP-DRG and SDS,
                              graded against different pass marks. */}
                          {(cat.specialties || []).map((sp: string) => (
                            <span key={sp} style={{ fontSize: 9, fontWeight: 700, background: '#f1f5f9', color: '#475569', padding: '1px 6px', borderRadius: 8 }}>{sp}</span>
                          ))}
                        </span>
                        <span>
                          {cat.attempt_count}
                          {cat.attempt_count < LOW_SAMPLE && <span title={`Fewer than ${LOW_SAMPLE} attempts — these percentages move a lot on one result`}
                            style={{ marginLeft: 5, fontSize: 9, fontWeight: 700, background: '#f3f4f6', color: '#6b7280', padding: '1px 5px', borderRadius: 8 }}>thin</span>}
                        </span>
                        <span style={{ color: '#6b7280' }} title={cat.pass_threshold == null ? 'This topic spans specialties with different pass marks' : undefined}>
                          {cat.pass_threshold != null ? `${cat.pass_threshold}%` : 'mixed'}
                        </span>
                        <span style={{ fontWeight: 700, color: cc(cat.avg_score, cat.pass_threshold) }}>{cat.avg_score}%</span>
                        <span style={{ fontWeight: 700, color: rc(cat.pass_rate) }}>{cat.pass_rate}%</span>
                      </div>
                      {isExp && (
                        <div style={{ padding: '12px 16px', background: '#fafafa', borderBottom: '1px solid #ede9fe', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                          <div>
                            <div style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase' as const, letterSpacing: 0.4, marginBottom: 8 }}>Weak charts in this topic</div>
                            {catCharts.length === 0 ? <div style={{ fontSize: 12, color: '#9ca3af' }}>No chart data yet</div> : <>
                            {catCharts.slice(0, 6).map((c: any) => (
                              <div key={c.chart_number} style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid #f3f4f6', fontSize: 12 }}>
                                <span style={{ fontWeight: 700, color: '#4f46e5', cursor: 'pointer' }} onClick={e => { e.stopPropagation(); setExpandedChart(c.chart_number); setTab('chart') }}>{c.chart_number}</span>
                                <span style={{ color: '#6b7280' }}>{c.attempt_count} attempts</span>
                                <span style={{ fontWeight: 700, color: sc(c.avg_score, c.specialty) }}>{c.avg_score}%</span>
                              </div>
                            ))}
                            {catCharts.length > 6 && (
                              <div style={{ fontSize: 11, color: '#6b7280', marginTop: 4 }}>
                                + {catCharts.length - 6} more chart{catCharts.length - 6 !== 1 ? 's' : ''} — see By Chart
                              </div>
                            )}
                            </>}
                          </div>
                          <div>
                            <div style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase' as const, letterSpacing: 0.4, marginBottom: 8 }}>Coders by performance</div>
                            {catCoders.length === 0 ? <div style={{ fontSize: 12, color: '#9ca3af' }}>No coder data yet</div> : (
                              <>
                                {catCoders.slice(0, 10).map((c: any) => (
                                  <div key={c.coder_name} style={{ display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '1px solid #f3f4f6', fontSize: 12 }}>
                                    {coderLink(c.coder_name)}
                                    <span style={{ color: '#6b7280' }}>{c.attempt_count} charts</span>
                                    <span style={{ fontWeight: 700, color: sc(c.avg_score, c.specialty) }}>{c.avg_score}%</span>
                                  </div>
                                ))}
                                {catCoders.length > 10 && (
                                  <div style={{ fontSize: 11, color: '#6b7280', marginTop: 4 }}>
                                    + {catCoders.length - 10} more coders — use Coder Matrix for full view
                                  </div>
                                )}
                              </>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>

              {topicRows.length > visibleTopics.length && (
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span style={{ fontSize: 12, color: '#6b7280' }}>
                    {topicRows.length - visibleTopics.length} more topic{topicRows.length - visibleTopics.length !== 1 ? 's' : ''} not shown
                  </span>
                  <button onClick={() => setTopicShowAll(true)}
                    style={{ fontSize: 12, color: '#4f46e5', background: 'none', border: '1px solid #e5e7eb', borderRadius: 6, padding: '4px 12px', cursor: 'pointer', fontWeight: 600 }}>
                    Show all {topicRows.length}
                  </button>
                </div>
              )}

              {categoryData.coder_scope_note && (
                <div style={{ fontSize: 11, color: '#6b7280', background: '#f9fafb', border: '1px solid #e5e7eb', borderRadius: 8, padding: '8px 14px' }}>
                  ℹ️ {categoryData.coder_scope_note}
                </div>
              )}
              {categoryData.coder_category.length > 0 && (() => {
                // Keyed on emp_id, not the typed name — "Asha R" and "asha  r"
                // were two rows for one person, each holding half their work.
                const idOf = (r: any) => r.emp_id || r.coder_name
                const nameOf: Record<string, string> = {}
                categoryData.coder_category.forEach((r: any) => { nameOf[idOf(r)] = r.coder_name })
                const allCoders = Array.from(new Set(categoryData.coder_category.map(idOf))) as string[]
                // Columns were every topic that exists. Rows were paged and
                // searchable; columns grew without limit, so 60 topics meant a
                // 60-column table scrolled sideways forever. Weakest first,
                // since that is what a planning view is read for.
                const HEATMAP_COLS = 12
                const allCats = topicRows.map((r: any) => r.category)
                const cats = heatmapShowAllCols ? allCats : allCats.slice(0, HEATMAP_COLS)
                const cellMap: Record<string, Record<string, any>> = {}
                categoryData.coder_category.forEach((r: any) => {
                  if (!cellMap[idOf(r)]) cellMap[idOf(r)] = {}
                  cellMap[idOf(r)][r.category] = r
                })
                const filteredCoders = heatmapCoderSearch.trim()
                  ? allCoders.filter(id => (nameOf[id] || id).toLowerCase().includes(heatmapCoderSearch.toLowerCase()))
                  : allCoders
                const sortedCoders = [...filteredCoders].sort((a, b) => {
                  const dir = heatmapSort.dir === 'asc' ? 1 : -1
                  if (heatmapSort.col === 'coder') return (nameOf[a] || a).localeCompare(nameOf[b] || b) * dir
                  const sa = cellMap[a]?.[heatmapSort.col]?.avg_score ?? -1
                  const sb = cellMap[b]?.[heatmapSort.col]?.avg_score ?? -1
                  return (sa - sb) * dir
                })
                const visibleCoders = sortedCoders.slice(0, heatmapPage * CODER_PAGE)
                const hiddenCount = sortedCoders.length - visibleCoders.length
                return (
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10, flexWrap: 'wrap' as const, gap: 8 }}>
                      <div style={{ fontSize: 13, fontWeight: 700, color: '#111' }}>
                        Coder × Topic Heatmap
                        {cats.length < allCats.length && (
                          <span style={{ fontWeight: 600, fontSize: 11, color: '#9ca3af', marginLeft: 8 }}>
                            weakest {cats.length} of {allCats.length} topics
                            <button onClick={() => setHeatmapShowAllCols(true)}
                              style={{ marginLeft: 6, fontSize: 11, color: '#4f46e5', background: 'none', border: 'none', cursor: 'pointer', fontWeight: 700, padding: 0 }}>
                              show all
                            </button>
                          </span>
                        )}
                      </div>
                      <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                        {allCoders.length > CODER_PAGE && (
                          <SearchBox width={200}
                            placeholder={`Search coders (${allCoders.length} total)…`}
                            value={heatmapCoderSearch}
                            onChange={v => { setHeatmapCoderSearch(v); setHeatmapPage(1) }} />
                        )}
                        <span style={{ fontSize: 11, color: '#9ca3af' }}>Showing {visibleCoders.length} of {filteredCoders.length}</span>
                        <button
                          title="Excel: every coder against every topic, not just the columns shown"
                          onClick={() => downloadTopicHeatmapXlsx(filters, scope)}
                          style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 12px' }}>
                          Export to Excel
                        </button>
                      </div>
                    </div>
                    <div style={{ overflowX: 'auto' }}>
                      <table style={{ borderCollapse: 'collapse', fontSize: 12, minWidth: '100%' }}>
                        <thead>
                          <tr>
                            <th onClick={() => toggleSort('coder', heatmapSort, setHeatmapSort)} style={{ textAlign: 'left', padding: '6px 10px', background: '#f9fafb', borderBottom: '1px solid #e5e7eb', whiteSpace: 'nowrap' as const, cursor: 'pointer', userSelect: 'none' as const }}>
                              Coder{sortIcon('coder', heatmapSort)}
                            </th>
                            {cats.map((c: string) => (
                              <th key={c} onClick={() => toggleSort(c, heatmapSort, setHeatmapSort)} style={{ padding: '6px 8px', background: '#f9fafb', borderBottom: '1px solid #e5e7eb', whiteSpace: 'nowrap' as const, textAlign: 'center', fontWeight: 600, cursor: 'pointer', userSelect: 'none' as const }}>
                                {c}{sortIcon(c, heatmapSort)}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {visibleCoders.map((coder: string, i: number) => (
                            <tr key={coder} style={{ background: i % 2 === 0 ? '#fff' : '#fafafa' }}>
                              <td style={{ padding: '6px 10px', fontWeight: 600, borderBottom: '1px solid #f3f4f6', whiteSpace: 'nowrap' as const }}>{coderLink(nameOf[coder] || coder)}</td>
                              {cats.map((cat: string) => {
                                const cell = cellMap[coder]?.[cat]
                                const score = cell?.avg_score
                                // cc() against the topic's own pass mark. sc()
                                // with no specialty fell through to IP's 80, so
                                // an SDS cell at 85 showed green against a bar
                                // of 90.
                                const _sc = cc(score, cell?.pass_threshold)
                                const bg = score == null ? 'transparent' : _sc === '#16a34a' ? '#dcfce7' : _sc === '#d97706' ? '#fef3c7' : '#fee2e2'
                                const color = score == null ? '#d1d5db' : _sc === '#16a34a' ? '#166534' : _sc === '#d97706' ? '#92400e' : '#991b1b'
                                return (
                                  <td key={cat} style={{ padding: '6px 8px', textAlign: 'center', background: bg, color, fontWeight: 700, borderBottom: '1px solid #f3f4f6', borderLeft: '1px solid #f3f4f6' }}>
                                    {score != null ? `${score}%` : '—'}
                                  </td>
                                )
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {hiddenCount > 0 && (
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 12, marginTop: 10 }}>
                        <span style={{ fontSize: 12, color: '#6b7280' }}>{hiddenCount} more coder{hiddenCount !== 1 ? 's' : ''}</span>
                        <button onClick={() => setHeatmapPage(n => n + 1)} style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 14px' }}>
                          Load more
                        </button>
                      </div>
                    )}
                    <div style={{ fontSize: 11, color: '#9ca3af', marginTop: 8 }}>Green ≥{ipThreshold}% · Yellow {Math.round(ipThreshold * 0.75)}–{ipThreshold - 1}% · Red &lt;{Math.round(ipThreshold * 0.75)}% · — no data</div>
                  </div>
                )
              })()}
            </>
          )}
        </div>
      )}

      {/* D: Chart Signals */}
      {tab === 'teaching' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {teachingData.length === 0 ? <div style={styles.emptyState}>No chart grading data yet.</div> : (() => {
            const labels = Object.keys(TEACHING_LABEL_META)
            const filterOptions = ['All', ...labels]
            const q = chartValueSearch.trim().toLowerCase()
            const filtered = (teachingFilter === 'All' ? teachingData : teachingData.filter((c: any) => c.teaching_label === teachingFilter))
              .filter((c: any) => !q
                || c.chart_number.toLowerCase().includes(q)
                || (c.category || '').toLowerCase().includes(q))
              .slice()
              .sort((a: any, b: any) => {
                if (chartValueSort === 'score_asc') return a.avg_score - b.avg_score
                if (chartValueSort === 'score_desc') return b.avg_score - a.avg_score
                return b.attempt_count - a.attempt_count  // attempts_desc
              })
            const grouped: Record<string, any[]> = {}
            teachingData.forEach((c: any) => {
              if (!grouped[c.teaching_label]) grouped[c.teaching_label] = []
              grouped[c.teaching_label].push(c)
            })
            const summaryData = labels.map(l => ({ label: l, count: grouped[l]?.length || 0 })).filter(d => d.count > 0)
            return (
              <>
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '18px 16px' }}>
                  <div style={{ fontSize: 13, fontWeight: 700, color: '#111', marginBottom: 16 }}>Signal Distribution</div>
                  <ResponsiveContainer width="100%" height={200}>
                    <BarChart data={summaryData} margin={{ left: 10, right: 20, top: 4, bottom: 4 }}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                      <Tooltip contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                      <Bar dataKey="count" name="Charts" radius={[4, 4, 0, 0]}>
                        {summaryData.map((entry: any, i: number) => <Cell key={i} fill={TEACHING_LABEL_META[entry.label]?.color || '#6b7280'} />)}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                {/* One toolbar, each control labelled with the job it does.
                    Three unlabelled rows of pills all looked like tabs, so it
                    was never obvious which was navigation and which was a
                    filter — they are visually identical and behave differently. */}
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' as const }}>
                    <span style={{ fontSize: 11, fontWeight: 700, color: '#9ca3af', textTransform: 'uppercase' as const, letterSpacing: 0.5, width: 52 }}>Signal</span>
                    {filterOptions.map(opt => (
                      <button key={opt} onClick={() => { setTeachingFilter(opt); setChartValuePage(1) }}
                        title={TEACHING_LABEL_META[opt]?.desc}
                        style={{ padding: '4px 11px', borderRadius: 20, fontSize: 12, fontWeight: 600, cursor: 'pointer',
                          background: teachingFilter === opt ? '#4f46e5' : '#f3f4f6',
                          color: teachingFilter === opt ? '#fff' : '#374151',
                          border: teachingFilter === opt ? '1px solid #4f46e5' : '1px solid #e5e7eb' }}>
                        {opt}{opt !== 'All' && grouped[opt] ? ` (${grouped[opt].length})` : ''}
                      </button>
                    ))}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' as const }}>
                    <span style={{ fontSize: 11, fontWeight: 700, color: '#9ca3af', textTransform: 'uppercase' as const, letterSpacing: 0.5, width: 52 }}>Sort</span>
                    {[
                      { key: 'score_asc', label: 'Most problematic' },
                      { key: 'attempts_desc', label: 'Most attempted' },
                      { key: 'score_desc', label: 'Highest scoring' },
                    ].map(opt => (
                      <button key={opt.key} onClick={() => { setChartValueSort(opt.key as any); setChartValuePage(1) }}
                        style={{ fontSize: 12, padding: '4px 11px', borderRadius: 20, cursor: 'pointer', fontWeight: 600, border: '1px solid',
                          background: chartValueSort === opt.key ? '#4f46e5' : '#fff',
                          color: chartValueSort === opt.key ? '#fff' : '#6b7280',
                          borderColor: chartValueSort === opt.key ? '#4f46e5' : '#e5e7eb' }}>
                        {opt.label}
                      </button>
                    ))}
                    {/* At 2000 charts, scanning cards is not a way to find one. */}
                    <span style={{ marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                      <SearchBox placeholder="Find a chart or topic…"
                        value={chartValueSearch}
                        onChange={v => { setChartValueSearch(v); setChartValuePage(1) }} />
                      {/* One undo for the strip. "All" resets the signal chips
                          and clearing the box resets the search, but sort had
                          no way back to its default at all — every option was
                          a selection, none of them was "none". */}
                      {(teachingFilter !== 'All' || chartValueSort !== 'score_asc' || chartValueSearch.trim()) && (
                        <button
                          title="Clear signal, sort and search on this tab"
                          onClick={() => {
                            setTeachingFilter('All')
                            setChartValueSort('score_asc')
                            setChartValueSearch('')
                            setChartValuePage(1)
                          }}
                          style={{ fontSize: 12, fontWeight: 700, color: '#dc2626', background: 'none',
                                   border: '1px solid #fecaca', borderRadius: 6, padding: '5px 11px', cursor: 'pointer' }}>
                          Reset
                        </button>
                      )}
                      <button
                        title="Excel: every chart with its signal — the curriculum-planning sheet"
                        onClick={() => downloadChartSignalsXlsx(filters, scope)}
                        style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 12px' }}>
                        Export to Excel
                      </button>
                    </span>
                  </div>
                </div>
                {filtered.length === 0 ? (
                  <div style={styles.emptyState}>No charts in this category.</div>
                ) : (
                  <>
                    <div style={{ fontSize: 12, color: '#9ca3af' }}>
                      Showing {Math.min(chartValuePage * CHART_VALUE_PAGE, filtered.length)} of {filtered.length} charts
                      {chartValueSearch.trim() ? ` matching "${chartValueSearch.trim()}"` : ''}
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 10 }}>
                      {filtered.slice(0, chartValuePage * CHART_VALUE_PAGE).map((c: any, i: number) => {
                        const meta = TEACHING_LABEL_META[c.teaching_label] || { color: '#374151', bg: '#f9fafb', desc: '' }
                        return (
                          <div key={i} style={{ background: meta.bg, border: `1px solid ${meta.color}30`, borderRadius: 8, padding: '12px 14px' }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 6 }}>
                              <span style={{ fontWeight: 700, fontSize: 13, color: '#111' }}>{c.chart_number}</span>
                              <span style={{ fontSize: 11, fontWeight: 700, color: meta.color, background: '#fff', border: `1px solid ${meta.color}40`, borderRadius: 10, padding: '2px 8px' }}>{c.teaching_label}</span>
                            </div>
                            <div style={{ fontSize: 12, color: '#6b7280', marginBottom: 6 }}>{c.specialty} · {c.category}</div>
                            <div style={{ display: 'flex', gap: 12, fontSize: 12 }}>
                              <span><b style={{ color: '#111' }}>{c.attempt_count}</b> attempts</span>
                              <span title={c.pass_threshold ? `Pass mark ${c.pass_threshold}%` : undefined}>
                                <b style={{ color: cc(c.avg_score, c.pass_threshold) }}>{c.avg_score}%</b> avg
                              </span>
                              <span><b style={{ color: rc(c.pass_rate) }}>{c.pass_rate}%</b> pass</span>
                            </div>
                            {c.error_variety > 0 && <div style={{ fontSize: 11, color: '#6b7280', marginTop: 4 }}>{c.error_variety} distinct error type{c.error_variety > 1 ? 's' : ''}</div>}
                            {/* What the chart teaches, not just that it is
                                worth teaching with. Absent when the errors on
                                it share no theme, which is a real answer. */}
                            {c.focus && (
                              <div style={{ fontSize: 11, color: '#0f766e', marginTop: 3 }}>
                                <span style={{ color: '#9ca3af' }}>{c.focus.kind}:</span>{' '}
                                <strong>{c.focus.label}</strong> ({c.focus.count})
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </div>
                    {filtered.length > chartValuePage * CHART_VALUE_PAGE && (
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 12, paddingTop: 4 }}>
                        <span style={{ fontSize: 11, color: '#9ca3af' }}>
                          {filtered.length - chartValuePage * CHART_VALUE_PAGE} more
                        </span>
                        <button onClick={() => setChartValuePage(n => n + 1)}
                          style={{ ...styles.outlineBtn, fontSize: 12, padding: '6px 14px' }}>
                          Load more
                        </button>
                      </div>
                    )}
                  </>
                )}
              </>
            )
          })()}
        </div>
      )}

      {/* E: Coder Matrix */}
      {tab === 'matrix' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {/* Toolbar ABOVE the empty-state gate. Search runs on the server
              now, so it can legitimately return no coders — and inside the
              gate it would have removed the box that caused the empty result,
              leaving no way back. Same trap as the Topic Mastery picker. */}
          {matrixData && (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap' as const, gap: 8 }}>
                <div style={{ fontSize: 13, color: '#6b7280' }}>
                  Cross-batch performance grid — each cell is a coder's avg score for that batch, coloured against
                  that batch's own pass mark.
                  <div style={{ fontSize: 11, color: '#9ca3af', marginTop: 2 }}>
                    {matrixData.scope_note || 'Closed formal batches only.'}
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' as const }}>
                  {/* The column axis. Choosing it is the point: a batch is an
                      event and a specialty is a bucket, so they cannot share
                      one row of headers. */}
                  <span style={{ fontSize: 11, fontWeight: 700, color: '#9ca3af', textTransform: 'uppercase' as const, letterSpacing: 0.5 }}>Rows</span>
                  <div style={{ display: 'flex', border: '1px solid #e5e7eb', borderRadius: 8, overflow: 'hidden' }}>
                    {([['recent', 'Recent'], ['name', 'A–Z']] as const).map(([k, label]) => (
                      <button key={k} onClick={() => { setMatrixSortMode(k); setMatrixPage(1) }}
                        title={k === 'recent'
                          ? 'Most recently graded coders first — the first screenful is people who have been working'
                          : 'Alphabetical by coder name'}
                        style={{ padding: '5px 12px', border: 'none', cursor: 'pointer', fontSize: 12, fontWeight: 700,
                                 borderRight: k === 'name' ? 'none' : '1px solid #e5e7eb',
                                 background: matrixSortMode === k ? '#0f766e' : '#fff',
                                 color: matrixSortMode === k ? '#fff' : '#6b7280' }}>
                        {label}
                      </button>
                    ))}
                  </div>
                  <span style={{ fontSize: 11, fontWeight: 700, color: '#9ca3af', textTransform: 'uppercase' as const, letterSpacing: 0.5 }}>Columns</span>
                  <div style={{ display: 'flex', border: '1px solid #e5e7eb', borderRadius: 8, overflow: 'hidden' }}>
                    {([['specialty', 'Specialty'], ['batch', 'Batch']] as const).map(([k, label]) => (
                      <button key={k} onClick={() => { setMatrixGroupBy(k); setMatrixPage(1) }}
                        title={k === 'batch'
                          ? 'Closed formal batches — each column a finished set. Readable for the last dozen or so.'
                          : 'One column per specialty — bounded, and the only axis direct assignments fit on'}
                        style={{ padding: '5px 14px', border: 'none', cursor: 'pointer', fontSize: 12, fontWeight: 700,
                                 borderRight: k === 'batch' ? 'none' : '1px solid #e5e7eb',
                                 background: matrixGroupBy === k ? '#0f766e' : '#fff',
                                 color: matrixGroupBy === k ? '#fff' : '#6b7280' }}>
                        {label}
                      </button>
                    ))}
                  </div>
                  {/* Only batch columns need a window; specialties are bounded
                      at ten and always fit.

                      About fourteen columns fit a laptop viewport, so 25 is
                      already two screens of sideways scrolling and a year of
                      weekly batches would be four. There is deliberately no
                      "All": it would render an 18,000px table nobody can read,
                      and offering it would repeat the "Show all" trap one
                      control over. Past 25, the date range is the right tool —
                      a period, not a count. */}
                  {matrixGroupBy === 'batch' && (matrixData.batches?.length ?? 0) > 5 && (
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                      <span style={{ fontSize: 11, color: '#9ca3af' }}>Latest</span>
                      {([5, 10, 25] as const).map(w => (
                        <button key={w} onClick={() => setMatrixColWindow(w)}
                          style={{ fontSize: 11, fontWeight: 700, padding: '3px 9px', borderRadius: 6, cursor: 'pointer',
                                   border: '1px solid ' + (matrixColWindow === w ? '#0f766e' : '#e5e7eb'),
                                   background: matrixColWindow === w ? '#0f766e' : '#fff',
                                   color: matrixColWindow === w ? '#fff' : '#6b7280' }}>
                          {w}
                        </button>
                      ))}
                    </span>
                  )}
                  {/* Finding who needs attention in a thousand rows is not a
                      scrolling job. */}
                  <button onClick={() => { setMatrixBelowOnly(v => !v); setMatrixPage(1) }}
                    style={{ fontSize: 12, fontWeight: 700, padding: '5px 12px', borderRadius: 20, cursor: 'pointer',
                             border: '1px solid ' + (matrixBelowOnly ? '#dc2626' : '#e5e7eb'),
                             background: matrixBelowOnly ? '#dc2626' : '#fff',
                             color: matrixBelowOnly ? '#fff' : '#6b7280' }}>
                    Below target only
                  </button>
                </div>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                  <SearchBox width={240}
                    placeholder="Find a coder by name or emp ID…"
                    value={matrixCoderSearch}
                    onChange={v => { setMatrixCoderSearch(v); setMatrixPage(1) }} />
                  <button
                    title="Excel: the whole grid — every coder against every column, ignoring the on-screen paging"
                    onClick={() => downloadCoderMatrixXlsx(filters, scope, matrixGroupBy,
                                                           { search: matrixCoderSearch, belowOnly: matrixBelowOnly })}
                    style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 12px' }}>
                    Export to Excel
                  </button>
                </span>
              </div>
          )}

          {!matrixData ? <div style={styles.emptyState}>Loading…</div> : matrixData.coders.length === 0 ? (
            <div style={{ ...styles.emptyState, lineHeight: 1.7 }}>
              {matrixCoderSearch.trim() || matrixBelowOnly ? (
                <>
                  <div style={{ fontWeight: 700, color: '#b45309' }}>
                    No coders match{matrixCoderSearch.trim() ? ` "${matrixCoderSearch.trim()}"` : ''}
                    {matrixBelowOnly ? ' below target' : ''}
                  </div>
                  <button onClick={() => { setMatrixCoderSearch(''); setMatrixBelowOnly(false); setMatrixPage(1) }}
                    style={{ background: 'none', border: 'none', color: '#4f46e5', cursor: 'pointer', fontWeight: 700, fontSize: 12, padding: 0 }}>
                    Clear search and filters
                  </button>
                </>
              ) : 'No closed batch results yet — close a batch to see the coder matrix.'}
            </div>
          ) : (
            <>
              {(() => {
                /**
                 * Identity and display name, tolerant of either payload shape.
                 *
                 * This tab briefly showed emp IDs with no scores: the UI had
                 * switched to keying rows on coder_id while a browser still
                 * held the previous bundle, so it matched cells by name
                 * against an id and found none. Nothing was wrong with either
                 * side on its own — they simply had to ship together.
                 *
                 * Cells carry coder_name, so the name is derivable from the
                 * data itself and the separate map is only a shortcut. Matching
                 * on either key removes the lockstep requirement entirely.
                 */
                const cellId = (c: any) => c.coder_id ?? c.coder_name
                const nameFromCells: Record<string, string> = {}
                matrixData.cells.forEach((c: any) => { nameFromCells[cellId(c)] = c.coder_name })
                const nameOfCoder = (cid: string) =>
                  matrixData.coder_names?.[cid] || nameFromCells[cid] || cid
                // Search, below-target and paging all ran on the server, so
                // what arrives IS the page. Filtering again here would only
                // hide rows the server already decided to send.
                const searched = matrixData.coders
                const filteredCoders = searched
                // Newest columns first when capped: a wide grid is read for
                // what happened lately, not for what happened first.
                const allBatchCols = matrixData.batches
                // Specialties are bounded (ten, ever) so they all show.
                const batchCols = matrixGroupBy === 'specialty'
                  ? allBatchCols
                  : allBatchCols.slice(-matrixColWindow)
                const weightedOverall = new Map<string, number>()
                for (const coder of filteredCoders) {
                  const cells = matrixData.cells.filter((c: any) => cellId(c) === coder && c.avg_score != null)
                  const totalCharts = cells.reduce((s: number, c: any) => s + c.chart_count, 0)
                  const scoreSum = cells.reduce((s: number, c: any) => s + c.score_sum, 0)
                  weightedOverall.set(coder, totalCharts > 0 ? scoreSum / totalCharts : -1)
                }
                const sortedMatrixCoders = [...filteredCoders].sort((a: string, b: string) => {
                  const dir = matrixSort.dir === 'asc' ? 1 : -1
                  if (matrixSort.col === 'coder') return nameOfCoder(a).localeCompare(nameOfCoder(b)) * dir
                  if (matrixSort.col === 'overall') {
                    return ((weightedOverall.get(a) ?? -1) - (weightedOverall.get(b) ?? -1)) * dir
                  }
                  const batchId = Number(matrixSort.col)
                  const sa = matrixData.cells.find((c: any) => cellId(c) === a && c.batch_id === batchId)?.avg_score ?? -1
                  const sb = matrixData.cells.find((c: any) => cellId(c) === b && c.batch_id === batchId)?.avg_score ?? -1
                  return (sa - sb) * dir
                })
                const visibleCoders = sortedMatrixCoders
                const hiddenCount = (matrixData.total_coders ?? visibleCoders.length) - visibleCoders.length
                return (
                  <>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                      <span style={{ fontSize: 12, color: '#9ca3af' }}>
                        Showing {visibleCoders.length} of {matrixData.total_coders ?? visibleCoders.length} coders
                        {matrixBelowOnly ? ' below target' : ''}
                        {batchCols.length < allBatchCols.length && (
                          <>
                            {' · latest '}{batchCols.length} of {allBatchCols.length} batches
                            {allBatchCols.length > 25 && (
                              <span style={{ color: '#b45309' }}>
                                {' — set a date range above to see a specific period'}
                              </span>
                            )}
                          </>
                        )}
                      </span>
                    </div>
                    <div style={{ overflowX: 'auto' }}>
                      <table style={{ borderCollapse: 'collapse', fontSize: 12, minWidth: '100%' }}>
                        <thead>
                          <tr>
                            <th onClick={() => toggleSort('coder', matrixSort, setMatrixSort)} style={{ textAlign: 'left', padding: '7px 12px', background: '#f9fafb', borderBottom: '2px solid #e5e7eb', whiteSpace: 'nowrap' as const, fontWeight: 700, color: '#374151', cursor: 'pointer', userSelect: 'none' as const }}>
                              Coder{sortIcon('coder', matrixSort)}
                            </th>
                            {batchCols.map((b: any) => (
                              /* The aggregated direct column is styled apart
                                 so it is not read as just another batch. */
                              <th key={b.id} onClick={() => toggleSort(String(b.id), matrixSort, setMatrixSort)}
                                title={[
                                  b.specialty,
                                  b.pass_threshold ? `pass mark ${b.pass_threshold}%` : null,
                                  b.rostered_coders
                                    ? `${b.graded_coders} of ${b.rostered_coders} coders graded`
                                    : null,
                                ].filter(Boolean).join(' · ')}
                                style={{ padding: '7px 10px', background: '#f9fafb', borderBottom: '2px solid #e5e7eb', whiteSpace: 'nowrap' as const, textAlign: 'center', fontWeight: 600, color: '#374151', minWidth: 80, cursor: 'pointer', userSelect: 'none' as const }}>
                                <div>{b.name.length > 14 ? b.name.slice(0, 14) + '…' : b.name}</div>
                                {/* Specialty on every batch column, so two
                                    columns are never compared without their
                                    different pass marks being visible. */}
                                <div style={{ fontSize: 10, fontWeight: 400, color: '#9ca3af' }}>
                                  {matrixGroupBy === 'batch'
                                    ? `${b.specialty}${b.pass_threshold ? ` · ${b.pass_threshold}%` : ''}`
                                    : (b.pass_threshold ? `pass mark ${b.pass_threshold}%` : '')}
                                  {sortIcon(String(b.id), matrixSort)}
                                </div>
                                {/* Partly graded columns are flagged: a blank
                                    cell there means "not graded", not "scored
                                    nothing", and the two look identical. */}
                                {b.rostered_coders > 0 && b.graded_coders < b.rostered_coders && (
                                  <div style={{ fontSize: 9, fontWeight: 700, color: '#b45309' }}>
                                    {b.graded_coders}/{b.rostered_coders} graded
                                  </div>
                                )}
                              </th>
                            ))}
                            <th onClick={() => toggleSort('overall', matrixSort, setMatrixSort)} style={{ padding: '7px 10px', background: '#f1f5f9', borderBottom: '2px solid #e5e7eb', textAlign: 'center', fontWeight: 700, color: '#374151', minWidth: 70, cursor: 'pointer', userSelect: 'none' as const }}>
                              Overall{sortIcon('overall', matrixSort)}
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {visibleCoders.map((coder: string, i: number) => {
                            const coderCells = matrixData.cells.filter((c: any) => cellId(c) === coder)
                            const scoredCells = coderCells.filter((c: any) => c.avg_score != null)
                            const totalCharts = scoredCells.reduce((s: number, c: any) => s + c.chart_count, 0)
                            const scoreSum = scoredCells.reduce((s: number, c: any) => s + c.score_sum, 0)
                            const overall = totalCharts > 0 ? Math.round(scoreSum / totalCharts) : null
                            const cellMap: Record<number, any> = {}
                            coderCells.forEach((c: any) => { cellMap[c.batch_id] = c })
                            return (
                              <tr key={coder} style={{ background: i % 2 === 0 ? '#fff' : '#fafafa' }}>
                                {/* Sticky, so the name stays visible once the
                                    batch columns push the grid sideways. */}
                                <td style={{ padding: '7px 12px', fontWeight: 600, borderBottom: '1px solid #f3f4f6', whiteSpace: 'nowrap' as const,
                                             position: 'sticky', left: 0, zIndex: 1, background: i % 2 === 0 ? '#fff' : '#fafafa' }}>
                                  {coderLink(nameOfCoder(coder))}
                                  <div style={{ fontSize: 10, fontWeight: 400, color: '#9ca3af' }}>
                                    {matrixData.coder_emp_ids?.[coder] && matrixData.coder_emp_ids[coder] !== nameOfCoder(coder)
                                      ? matrixData.coder_emp_ids[coder] : ''}
                                    {matrixData.coder_last_activity?.[coder] &&
                                      ` · ${matrixData.coder_last_activity[coder].slice(0, 10)}`}
                                  </div>
                                </td>
                                {batchCols.map((b: any) => {
                                  const cell = cellMap[b.id]
                                  const score = cell?.avg_score
                                  // Against THIS batch's pass mark. A flat 80
                                  // showed an SDS batch green at 82 when its
                                  // bar is 90, and did the same for Surgery
                                  // and ED Single Path.
                                  const _c = cc(score, b.pass_threshold)
                                  const bg = score == null ? 'transparent' : _c === '#16a34a' ? '#dcfce7' : _c === '#d97706' ? '#fef3c7' : '#fee2e2'
                                  const color = score == null ? '#d1d5db' : _c === '#16a34a' ? '#166534' : _c === '#d97706' ? '#92400e' : '#991b1b'
                                  return (
                                    <td key={b.id}
                                      title={cell ? `${cell.charts_passed}/${cell.chart_count} charts passed (${cell.pass_rate}%) · pass mark ${b.pass_threshold ?? '—'}%` : undefined}
                                      style={{ padding: '7px 10px', textAlign: 'center', background: bg, color, fontWeight: 700, borderBottom: '1px solid #f3f4f6', borderLeft: '1px solid #f3f4f6' }}>
                                      {score != null ? (
                                        <div>
                                          <div>{score}%</div>
                                          {cell?.chart_count != null && <div style={{ fontSize: 10, fontWeight: 400, color: '#6b7280' }}>{cell.chart_count} charts</div>}
                                        </div>
                                      ) : '—'}
                                    </td>
                                  )
                                })}
                                {/* Overall spans whatever specialties this
                                    coder worked in, so it is coloured against
                                    a single mark only when they all agree. */}
                                {(() => {
                                  const marks = new Set(coderCells.map((c: any) =>
                                    matrixData.batches.find((bb: any) => bb.id === c.batch_id)?.pass_threshold).filter(Boolean))
                                  const oc = marks.size === 1 ? cc(overall, [...marks][0] as number) : cc(overall, undefined)
                                  const obg = overall == null ? 'transparent' : oc === '#16a34a' ? '#bbf7d0' : oc === '#d97706' ? '#fde68a' : '#fecaca'
                                  const ofg = overall == null ? '#d1d5db' : oc === '#16a34a' ? '#14532d' : oc === '#d97706' ? '#78350f' : '#7f1d1d'
                                  return (
                                <td title={marks.size > 1 ? 'Spans specialties with different pass marks' : undefined}
                                  style={{ padding: '7px 10px', textAlign: 'center', background: obg, color: ofg, fontWeight: 800, borderBottom: '1px solid #f3f4f6', borderLeft: '2px solid #e5e7eb' }}>
                                  {overall != null ? `${overall}%` : '—'}
                                </td>
                                  )
                                })()}
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                    {hiddenCount > 0 && (
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 12 }}>
                        <span style={{ fontSize: 12, color: '#6b7280' }}>{hiddenCount} more coder{hiddenCount !== 1 ? 's' : ''}</span>
                        <button onClick={() => setMatrixPage(n => n + 1)} style={{ ...styles.outlineBtn, fontSize: 12, padding: '5px 14px' }}>
                          Load more
                        </button>
                      </div>
                    )}
                    <div style={{ fontSize: 11, color: '#9ca3af' }}>
                      Each cell is coloured against its own column's pass mark — green at or above it,
                      amber within 25% below, red under that. A dash means not graded, which is not the
                      same as a low score. Hover a column header for its pass mark and grading coverage.
                    </div>
                  </>
                )
              })()}
            </>
          )}
        </div>
      )}
      {/* E/M MDM tab */}
      {tab === 'em_mdm' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            {/* E/M level direction.
                "42 level errors" is not actionable. Upcoding is what payers
                audit for and what people are trained to spot; downcoding is
                revenue quietly left on the table with nobody watching. Two
                teams with the same count and opposite directions have
                opposite problems. */}
            {emLevels?.team?.total > 0 && (
              <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px' }}>
                <div style={sectionLabel}>
                  E/M Level Direction
                  <span style={{ fontWeight: 600, textTransform: 'none' as const, letterSpacing: 0, color: '#9ca3af', marginLeft: 8 }}>
                    — from {emLevels.code_pairs_examined} coded procedure lines
                  </span>
                </div>
                <div style={{ display: 'flex', gap: 22, alignItems: 'baseline', marginBottom: 12, flexWrap: 'wrap' as const }}>
                  <span><strong style={{ fontSize: 26, color: '#b45309' }}>{emLevels.team.upward}</strong>
                    <span style={{ fontSize: 12, color: '#6b7280' }}> coded above the key</span></span>
                  <span><strong style={{ fontSize: 26, color: '#0f766e' }}>{emLevels.team.downward}</strong>
                    <span style={{ fontSize: 12, color: '#6b7280' }}> coded below</span></span>
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap' as const, gap: 8, marginBottom: 10 }}>
                  {Object.entries(emLevels.labels).map(([key, label]: any) => (
                    emLevels.team[key] > 0 ? (
                      <span key={key} style={{ fontSize: 12, background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 10, padding: '4px 11px', color: '#334155' }}>
                        {label} <strong>{emLevels.team[key]}</strong>
                      </span>
                    ) : null
                  ))}
                </div>
                {emLevels.by_coder.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column' as const, gap: 4 }}>
                    {emLevels.by_coder.slice(0, 6).map((c: any) => (
                      <div key={c.coder_id} style={{ display: 'flex', gap: 10, fontSize: 12, alignItems: 'baseline' }}>
                        <span style={{ flex: 1, color: '#111' }}>{c.coder_name}</span>
                        <span style={{ color: '#6b7280' }}>{c.total} level error{c.total !== 1 ? 's' : ''}</span>
                        {/* A lean is a habit; erring both ways equally is a
                            precision problem, and naming it a lean would
                            send a trainer to fix a bias that is not there. */}
                        {c.lean && (
                          <span style={{ fontSize: 11, fontWeight: 700, color: c.lean === 'up' ? '#b45309' : '#0f766e' }}>
                            leans {c.lean === 'up' ? 'high' : 'low'}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

          {/* Which reasoning element drives the level errors.
              Two different questions, and a trainer needs both: how often each
              element is misread at all, and — of the charts where the LEVEL
              was wrong — which element moved. They diverge because two of three
              components decide the level, so an element can be misread often
              and rarely change the answer. */}
          {emBreakdown?.elements?.length > 0 && (
            <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px' }}>
              <div style={sectionLabel}>Where The Reasoning Goes Wrong</div>
              <div style={{ display: 'flex', flexDirection: 'column' as const, gap: 8, marginBottom: 14 }}>
                {emBreakdown.elements.map((e: any) => (
                  <div key={e.key}>
                    <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, fontSize: 12 }}>
                      <span style={{ width: 92, fontWeight: 700, color: '#111' }}>{e.element}</span>
                      <span style={{ color: '#b45309' }}>{e.over} overstated</span>
                      <span style={{ color: '#0f766e' }}>{e.under} understated</span>
                      <span style={{ marginLeft: 'auto', color: '#6b7280' }}>
                        {e.error_rate}% of {e.judged} judged
                      </span>
                      {/* A habit, as against erring both ways — which is a
                          precision problem and needs a different fix. */}
                      {e.lean && (
                        <span style={{ fontSize: 11, fontWeight: 700, color: e.lean === 'over' ? '#b45309' : '#0f766e' }}>
                          leans {e.lean}
                        </span>
                      )}
                    </div>
                    <div style={{ height: 4, background: '#f1f5f9', borderRadius: 99, marginTop: 3 }}>
                      <div style={{ height: '100%', width: `${e.error_rate}%`, background: '#7c3aed', borderRadius: 99, opacity: 0.7 }} />
                    </div>
                  </div>
                ))}
              </div>

              {emBreakdown.attribution?.level_errors > 0 && (
                <>
                  <div style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase' as const, letterSpacing: 0.4, marginBottom: 6 }}>
                    What drove the {emBreakdown.attribution.level_errors} wrong level{emBreakdown.attribution.level_errors !== 1 ? 's' : ''}
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap' as const, gap: 8 }}>
                    {emBreakdown.attribution.elements.map((r: any) => (
                      <span key={r.key} style={{ fontSize: 12, background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 10, padding: '4px 11px', color: '#334155' }}>
                        {r.element} <strong>{r.share}%</strong>
                      </span>
                    ))}
                    {/* All three elements right and the code still wrong: a
                        sound case, the wrong level picked from it. A different
                        lesson, and invisible if only attribution were shown. */}
                    {emBreakdown.attribution.reasoning_sound > 0 && (
                      <span style={{ fontSize: 12, background: '#fffbeb', border: '1px solid #fde68a', borderRadius: 10, padding: '4px 11px', color: '#92400e' }}>
                        Reasoning sound, level still wrong <strong>{emBreakdown.attribution.reasoning_sound_share}%</strong>
                      </span>
                    )}
                  </div>
                  <div style={{ fontSize: 11, color: '#9ca3af', marginTop: 8 }}>
                    Shares are of the wrong-level charts and need not total 100 —
                    two elements can be wrong on one chart, and one wrong element
                    often moves nothing, because two of three decide the level.
                  </div>
                </>
              )}
            </div>
          )}

          {/* Batch selector — all batches by default */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' as const }}>
            <span style={{ fontSize: 13, fontWeight: 600, color: '#374151' }}>E/M &amp; ED Profee:</span>
            <select
              style={{ ...styles.input, width: 340, fontSize: 13 }}
              value={emBatchId ?? ''}
              onChange={e => { setEmBatchId(e.target.value ? Number(e.target.value) : null); setEmBreakdown(null) }}
            >
              {/* All batches is the default. A batch is a drilldown, not the
                  only way in. */}
              <option value="">All batches — cumulative</option>
              {byBatch.filter((b: any) => (b.specialty || '').toUpperCase().includes('E/M') || (b.specialty || '').toUpperCase().includes('ED PROFEE')).map((b: any) => (
                <option key={b.batch_id || b.id} value={b.batch_id || b.id}>{b.batch_name || b.name} ({b.specialty})</option>
              ))}
            </select>
            <button onClick={() => {
              setEmLoading(true)
              const req = emBatchId ? getBatchEMBreakdown(emBatchId) : getEMMdmCumulative(filters)
              req.then(setEmBreakdown).catch(() => {}).finally(() => setEmLoading(false))
            }} style={{ ...styles.outlineBtn, fontSize: 12 }}>Refresh</button>
            {emBreakdown?.specialties?.length > 0 && (
              <span style={{ fontSize: 11, color: '#6b7280' }}>
                {emBreakdown.specialties.join(' · ')}
                {emBreakdown.pass_threshold ? ` · pass mark ${emBreakdown.pass_threshold}%` : ''}
              </span>
            )}
          </div>

          {/* Only when there is genuinely nothing on screen. It used to sit
              above four populated tiles, telling a trainer to pick a batch to
              see figures they were already looking at — the cumulative view
              across all batches is a real answer, not an empty state. */}
          {!emBatchId && !emBreakdown?.has_data && (
            <div style={styles.emptyState}>Select an E/M or ED Profee batch above to see MDM component analytics.</div>
          )}

          {emBatchId && emLoading && <div style={styles.center}><Loader size={20} /></div>}

          {emBatchId && !emLoading && emBreakdown && !emBreakdown.has_data && (
            <div style={styles.emptyState}>
              {emBatchId ? 'No submitted E/M results in this batch yet.' : 'No submitted E/M or ED Profee results yet.'}
            </div>
          )}

          {!emLoading && emBreakdown?.has_data && (() => {
            const t = emBreakdown.team
            // A bar cannot say NA — a missing value would draw as an empty
            // column and read as zero. The three MDM components are charted
            // only when some chart was actually graded on MDM; E/M level
            // always applies.
            const componentData = [
              ...(t.mdm_charts > 0 ? [
                { name: 'COPA', pct: t.copa_pct, fill: '#7c3aed' },
                { name: 'Data Review', pct: t.dr_pct, fill: '#0891b2' },
                { name: 'Risk', pct: t.risk_pct, fill: '#dc2626' },
              ] : []),
              { name: 'E/M Level', pct: t.em_level_pct, fill: '#059669' },
            ]
            return (
              <>
                {emBreakdown.weakest_component && (
                  <div style={{ background: '#fff7ed', border: '1px solid #fed7aa', borderRadius: 10, padding: '11px 14px', fontSize: 12.5, color: '#92400e', lineHeight: 1.5 }}>
                    <strong>Weakest reasoning component: {emBreakdown.weakest_component.component}</strong>
                    {' '}at {emBreakdown.weakest_component.match_pct}% match, against
                    {' '}{emBreakdown.weakest_component.strongest} at {emBreakdown.weakest_component.strongest_pct}%.
                    {' '}A session on {emBreakdown.weakest_component.component} moves the number the
                    other two already show is movable.
                  </div>
                )}

                {/* Team KPI tiles */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 10 }}>
                  {[
                    // Against the configured E/M pass mark, not a fixed 80.
                    { label: 'Avg Total Score', value: `${t.avg_total}%`,
                      color: cc(t.avg_total, emBreakdown.pass_threshold) },
                    // Points out of the line's own weight, shown as a share of
                    // it. The raw figure read as a percentage — "58 pts" out of
                    // 70 looks like 58% and is really 83% — and the module's
                    // rule is that a rate ships its denominator.
                    // Averages of the CHART scores, not of the points. Charts
                    // do not share a denominator — a preventive chart scores
                    // coding out of 100 and a time-levelled one out of 70 —
                    // so averaging points gives a figure belonging to no chart.
                    { label: 'Coding Score', value: t.coding_score == null ? 'NA' : `${t.coding_score}%`,
                      color: '#7c3aed', sub: `average of ${t.chart_count} chart scores` },
                    { label: 'Reasoning Score', value: t.reasoning_score == null ? 'NA' : `${t.reasoning_score}%`,
                      color: '#0891b2',
                      sub: t.reasoning_charts
                        ? `${t.reasoning_charts} of ${t.chart_count} charts are graded on reasoning`
                        : 'no chart here is graded on reasoning' },
                    { label: 'Right level, weak reasoning', value: `${t.right_code_wrong_reasoning_count}`,
                      color: t.right_code_wrong_reasoning_count > 0 ? '#f59e0b' : '#9ca3af',
                      sub: 'correct code, under half the reasoning marks' },
                    // Does the coder's own reasoning support the level they
                    // chose? Counted only over charts where all three elements
                    // were stated and the code carries an MDM level — a blank
                    // is not a consistent answer. Direction matters more than
                    // the count: above is upcoding drift, below is undercoding.
                    ...(emBreakdown.mdm_judged > 0 ? [{
                      label: 'MDM Consistency',
                      value: `${Math.round(emBreakdown.mdm_consistent / emBreakdown.mdm_judged * 100)}%`,
                      color: '#0f766e',
                      sub: `${emBreakdown.mdm_above} above · ${emBreakdown.mdm_below} below · of ${emBreakdown.mdm_judged}`,
                    }] : []),
                  ].map(tile => (
                    // The basis of each figure lives in the hover, not under
                    // it. A rate still has to ship its denominator, but eight
                    // tiles each carrying a line of prose stopped reading as a
                    // summary — which is the one job this row has.
                    <div key={tile.label}
                         title={tile.sub ? `${tile.label} — ${tile.sub}` : tile.label}
                         style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px', textAlign: 'center', cursor: tile.sub ? 'help' : 'default' }}>
                      <div style={{ fontSize: 22, fontWeight: 800, color: tile.color }}>{tile.value}</div>
                      <div style={{ fontSize: 12, color: '#6b7280', marginTop: 4 }}>{tile.label}</div>
                    </div>
                  ))}
                </div>

                {/* MDM Component accuracy bar chart */}
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, padding: '16px 20px' }}>
                  <div style={{ fontSize: 14, fontWeight: 700, color: '#111', marginBottom: 16 }}>MDM Component Level Accuracy — % of charts where derived level matched answer key</div>
                  {/* An empty axis reads as "everyone scored zero". Preventive
                      and time-levelled charts are not graded on MDM at all, so
                      when none of the batch was, say that instead of drawing
                      a grid with nothing in it. */}
                  {t.mdm_charts === 0 ? (
                    <div style={{ ...styles.emptyState, margin: 0 }}>
                      No chart here is graded on medical decision making —
                      {' '}these are preventive or time-levelled visits, which are
                      {' '}scored on the code, diagnoses and procedures only.
                    </div>
                  ) : (
                  <ResponsiveContainer width="100%" height={200}>
                    <BarChart data={componentData} margin={{ top: 0, right: 20, left: 0, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} />
                      <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                      <YAxis domain={[0, 100]} tickFormatter={v => `${v}%`} tick={{ fontSize: 11 }} width={40} />
                      <Tooltip formatter={(v: any) => [`${v}%`, 'Match Rate']} />
                      <Bar dataKey="pct" isAnimationActive={false} radius={[4, 4, 0, 0]}>
                        {componentData.map((entry, i) => (
                          <Cell key={i} fill={entry.fill} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                  )}
                </div>

                {/* Per-coder table */}
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 10, overflow: 'hidden' }}>
                  <div style={{ padding: '12px 16px', borderBottom: '1px solid #e5e7eb', fontSize: 14, fontWeight: 700, color: '#111' }}>Per-Coder MDM Breakdown</div>
                  <div style={{ overflowX: 'auto' }}>
                    <table style={{ borderCollapse: 'collapse', fontSize: 12, width: '100%' }}>
                      <thead>
                        <tr style={{ background: '#f9fafb' }}>
                          {['Coder', 'Charts', 'Total %', 'Coding', 'Reasoning', 'COPA', 'Data Review', 'Risk', 'E/M Level', 'Right level, weak reasoning'].map(h => (
                            <th key={h} style={{ padding: '8px 10px', textAlign: h === 'Coder' ? 'left' : 'center', fontWeight: 700, color: '#374151', borderBottom: '2px solid #e5e7eb', whiteSpace: 'nowrap' as const, fontSize: 11 }}>{h}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {emBreakdown.coders.map((c: any, i: number) => (
                          <tr key={c.coder_id || c.coder_name} style={{ background: i % 2 === 0 ? '#fff' : '#fafafa' }}>
                            {/* Clicks through to the coder's full profile —
                                this table is a dead end otherwise. */}
                            <td style={{ padding: '7px 10px', fontWeight: 600, borderBottom: '1px solid #f3f4f6', whiteSpace: 'nowrap' as const }}>
                              {coderLink(c.coder_name)}
                              {c.emp_id && c.emp_id !== c.coder_name && (
                                <div style={{ fontSize: 10, fontWeight: 400, color: '#9ca3af' }}>{c.emp_id}</div>
                              )}
                            </td>
                            <td style={{ padding: '7px 10px', textAlign: 'center', borderBottom: '1px solid #f3f4f6', color: '#6b7280' }}>{c.chart_count}</td>
                            <td style={{ padding: '7px 10px', textAlign: 'center', borderBottom: '1px solid #f3f4f6', fontWeight: 700, color: c.avg_total >= 80 ? '#059669' : '#dc2626' }}>{c.avg_total}%</td>
                            <td style={{ padding: '7px 10px', textAlign: 'center', borderBottom: '1px solid #f3f4f6', color: '#7c3aed', fontWeight: 600 }}
                                title="average of this coder's chart scores">
                              {c.coding_score == null ? 'NA' : `${c.coding_score}%`}
                            </td>
                            <td style={{ padding: '7px 10px', textAlign: 'center', borderBottom: '1px solid #f3f4f6', color: '#0891b2', fontWeight: 600 }}
                                title={`over ${c.reasoning_charts} chart(s) with a reasoning line`}>
                              {c.reasoning_score == null ? 'NA' : `${c.reasoning_score}%`}
                            </td>
                            {/* NA where the element was never judged — a coder
                                whose charts were all preventive has no COPA
                                record, and 100% or 0% would both invent one. */}
                            {[c.copa_pct, c.dr_pct, c.risk_pct, c.em_level_pct].map((pct, j) => (
                              <td key={j} style={{ padding: '7px 10px', textAlign: 'center', borderBottom: '1px solid #f3f4f6', fontWeight: 600, color: pct == null ? '#9ca3af' : pct >= 80 ? '#059669' : pct >= 60 ? '#d97706' : '#dc2626' }}
                                  title={j < 3 && pct != null ? `over ${c.mdm_charts} chart(s) graded on MDM` : undefined}>
                                {pct == null ? 'NA' : `${pct}%`}
                              </td>
                            ))}
                            <td style={{ padding: '7px 10px', textAlign: 'center', borderBottom: '1px solid #f3f4f6', fontWeight: 700, color: c.right_code_wrong_reasoning_count > 0 ? '#f59e0b' : '#9ca3af' }}>
                              {c.right_code_wrong_reasoning_count > 0 ? `⚠ ${c.right_code_wrong_reasoning_count}` : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div style={{ padding: '8px 16px', fontSize: 11, color: '#9ca3af', borderTop: '1px solid #f3f4f6' }}>
                    RCWR = Right Code, Wrong Reasoning (E/M level correct but reasoning accuracy &lt;50%) · Match % = derived MDM level matched answer key
                  </div>
                </div>
              </>
            )
          })()}
        </div>
      )}

    </div>
  )
}
