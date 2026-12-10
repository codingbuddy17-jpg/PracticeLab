import { useState, useEffect, useCallback } from 'react'
import { DescribedCodes } from '../../components/DescribedCodes'
import { Loader, Download, Copy, Check, ChevronDown, ChevronRight } from 'lucide-react'
import toast from 'react-hot-toast'
import { getBatchResults, downloadBatchResultsExcel, getBatchInsights, setBatchScoring } from '../../api'
import { InsightsPanel } from './InsightsPanel'
import { GradingFeedback } from '../../components/GradingFeedback'
import { reviewScoreColor } from '../../theme'
import styles from './styles'

export function ResultsView({ batchId }: any) {
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [expanded, setExpanded] = useState<string | null>(null)
  const [expandedChart, setExpandedChart] = useState<string | null>(null)
  const [insights, setInsights] = useState<any>(null)
  const [showInsights, setShowInsights] = useState(false)
  const [copied, setCopied] = useState(false)

  const reload = useCallback(() => {
    getBatchResults(batchId).then(setData).catch(() => {}).finally(() => setLoading(false))
  }, [batchId])

  useEffect(() => { reload() }, [reload])

  // Two switches (user, 2026-12): code accuracy (DPO) in this batch's
  // reports, on by default; and, only while that is on, whether CODERS see
  // theirs. Nothing is re-graded either way — the figures are always recorded.
  async function setDpo(reports: boolean, coders: boolean) {
    try {
      await setBatchScoring(batchId, true, reports && coders, reports)
      toast.success('Code accuracy (DPO) setting saved')
      reload()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'Could not change the DPO setting')
    }
  }

  if (loading) return <div style={styles.center}><Loader size={24} /></div>
  if (!data) return <div style={styles.center}>No results yet</div>

  const { batch_summary: bs, coder_summaries, dpo_shown, dpo_to_coders, dpo_supported, dpo_reports } = data

  // The per-chart DPO column only earns its width when the batch is scored on
  // DPO and at least one chart actually carries a figure — a specialty that
  // does not compute it would otherwise get a column of dashes.
  const showChartDpo = !!dpo_shown && (coder_summaries || []).some(
    (c: any) => (c.charts || []).some((ch: any) => ch.dpo_overall_accuracy != null))
  const chartCols = showChartDpo ? '100px 1fr 90px 110px 70px' : '100px 1fr 100px 70px'

  // The batch DPO figures, and the elements that applied, in reading order.
  const bdpo = dpo_shown ? bs.dpo : null
  const dpoElements: [string, string][] = ([['em', 'E/M code'], ['dx', 'Dx'], ['poa', 'POA'],
    ['proc', 'Procedure'], ['drg', 'DRG']] as [string, string][])
    .filter(([k]) => bdpo && bdpo[`${k}_total`])
  const showCoderDpo = !!bdpo
  const coderCols = showCoderDpo ? '2fr 80px 120px 140px 80px' : '2fr 80px 120px 80px'

  function copySummary() {
    const lines = [
      `Batch: ${data.batch_name}`,
      `Coders: ${bs.total_coders}  Passed: ${bs.passed}  Failed: ${bs.failed}`,
      `Average Score: ${bs.avg_score}%` + (bdpo?.overall_accuracy != null ? `  Code Accuracy (DPO): ${bdpo.overall_accuracy}%` : ''),
    ]
    if (bs.top_missed_codes?.length) {
      lines.push(`Top Missed: ${bs.top_missed_codes.map((m: any) => `${m.code} (${m.count}×)`).join(', ')}`)
    }
    navigator.clipboard.writeText(lines.join('\n')).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    })
  }

  function AccBadge({ val, label }: { val: number | null | undefined; label: string }) {
    if (val == null) return null
    const color = val >= 90 ? '#16a34a' : val >= 80 ? '#d97706' : '#dc2626'
    return (
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', minWidth: 70 }}>
        <div style={{ fontSize: 18, fontWeight: 800, color }}>{val}%</div>
        <div style={{ fontSize: 10, color: '#6b7280', fontWeight: 600, textTransform: 'uppercase', letterSpacing: 0.4 }}>{label}</div>
      </div>
    )
  }

  const scoreColor = (v: number) => v >= 90 ? '#16a34a' : v >= 80 ? '#d97706' : '#dc2626'
  const gradingMetricStyle = {
    background: '#fffbeb',
    borderLeft: '3px solid #f59e0b',
  }
  const accuracyMetricStyle = {
    background: '#eef2ff',
    borderLeft: '3px solid #6366f1',
  }

  function pfBadge(pf: string | null | undefined) {
    if (!pf || pf === 'PENDING') return { label: pf || '—', color: '#6b7280', bg: '#f3f4f6' }
    if (pf === 'PASS') return { label: 'PASS', color: '#16a34a', bg: '#f0fdf4' }
    return { label: 'FAIL', color: '#dc2626', bg: '#fef2f2' }
  }

  return (
    <div style={styles.section}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20, flexWrap: 'wrap', gap: 10 }}>
        <span style={styles.sectionTitle}>{data.batch_name} — Results</span>
        <div style={{ display: 'flex', gap: 8 }}>
          <button style={{ ...styles.outlineBtn, color: '#4f46e5', borderColor: '#a5b4fc' }}
            onClick={() => {
              if (insights) { setShowInsights(s => !s) }
              else { getBatchInsights(batchId).then(ins => { setInsights(ins); setShowInsights(true) }).catch(() => toast.error('Failed to load insights')) }
            }}>
            ✦ {showInsights ? 'Hide Insights' : 'View Insights'}
          </button>
          <button style={styles.outlineBtn} onClick={copySummary} title="Copy batch summary to clipboard">
            {copied ? <><Check size={15} /> Copied!</> : <><Copy size={15} /> Copy Summary</>}
          </button>
          <button style={styles.outlineBtn} title="Download per-coder scores, pass/fail, and feedback detail as Excel (.xlsx)"
            onClick={() => downloadBatchResultsExcel(batchId)}><Download size={15} /> Export to Excel</button>
        </div>
      </div>

      {/* The figures are already recorded; the batch is simply not showing
          them. Offering it here is the only place a trainer would look — the
          switch lived on the create form and could not be reached again, and
          the Scoring Config screen has a similarly named setting that governs
          the specialty defaults rather than this batch. */}
      {dpo_supported && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap',
                      background: '#faf5ff', border: '1px solid #e9d5ff', borderRadius: 8,
                      padding: '8px 14px', marginBottom: 12, fontSize: 13, color: '#6b21a8' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
            <input type="checkbox" checked={!!dpo_reports}
              onChange={e => setDpo(e.target.checked, !!dpo_to_coders)} />
            Code accuracy (DPO) in results and reports
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: dpo_reports ? 'pointer' : 'default',
                          opacity: dpo_reports ? 1 : 0.5 }}>
            <input type="checkbox" checked={!!dpo_to_coders} disabled={!dpo_reports}
              onChange={e => setDpo(true, e.target.checked)} />
            Show to coders
          </label>
        </div>
      )}

      {showInsights && insights?.has_data && <InsightsPanel insights={insights} batchId={batchId} onClose={() => setShowInsights(false)} />}

      <div style={styles.statsRow}>
        <div style={styles.statCard}><div style={styles.statValue}>{bs.total_coders}</div><div style={styles.statLabel}>Coders</div></div>
        <div style={{ ...styles.statCard, background: '#fffbeb', borderLeft: '3px solid #f59e0b' }}><div style={styles.statValue}>{bs.avg_score}%</div><div style={styles.statLabel}>Average Score</div></div>
        <div style={styles.statCard}><div style={{ ...styles.statValue, color: '#16a34a' }}>{bs.passed}</div><div style={styles.statLabel}>Passed</div></div>
        <div style={styles.statCard}><div style={{ ...styles.statValue, color: '#dc2626' }}>{bs.failed}</div><div style={styles.statLabel}>Failed</div></div>
        {bdpo?.overall_accuracy != null && (
          <div style={{ ...styles.statCard, background: '#eef2ff', borderLeft: '3px solid #6366f1' }}><div style={styles.statValue}>{bdpo.overall_accuracy}%</div><div style={styles.statLabel}>Code Accuracy (DPO)</div></div>
        )}
      </div>
      {dpoElements.length > 0 && (
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '-8px 0 18px' }}>
          {dpoElements.map(([k, label]) => (
            <div key={k} style={{ background: '#f5f7ff', border: '1px solid #e0e7ff', borderRadius: 8, padding: '6px 14px', textAlign: 'center', minWidth: 84 }}>
              <div style={{ fontSize: 15, fontWeight: 800, color: '#3730a3' }}>{bdpo[`${k}_accuracy`] == null ? 'NA' : `${bdpo[`${k}_accuracy`]}%`}</div>
              <div style={{ fontSize: 10, color: '#6b7280', fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.4 }}>{label}</div>
            </div>
          ))}
        </div>
      )}

      {/* Error breakdown panel */}
      {(bs.error_type_counts && Object.keys(bs.error_type_counts).length > 0) && (() => {
        const ERROR_META: Record<string, { label: string; bg: string; color: string }> = {
          'Missed':         { label: 'Missed Code',      bg: '#fee2e2', color: '#dc2626' },
          'Wrong_Code':     { label: 'Wrong Code',       bg: '#fef3c7', color: '#d97706' },
          'Wrong_POA':      { label: 'Wrong POA',        bg: '#fef9c3', color: '#a16207' },
          'Wrong_Modifier': { label: 'Wrong Modifier',   bg: '#ede9fe', color: '#7c3aed' },
          'Over_coded':     { label: 'Over-coded',       bg: '#dbeafe', color: '#2563eb' },
        }
        return (
          <div style={{ background: '#f9fafb', border: '1px solid #e5e7eb', borderRadius: 10, padding: '14px 16px', marginBottom: 20 }}>
            <div style={{ fontSize: 12, fontWeight: 700, color: '#374151', marginBottom: 10 }}>Error Breakdown — This Batch</div>
            <div style={{ display: 'flex', flexWrap: 'wrap' as const, gap: 8, marginBottom: bs.top_missed_codes?.length ? 12 : 0 }}>
              {Object.entries(bs.error_type_counts).sort((a, b) => (b[1] as number) - (a[1] as number)).map(([type, count]: [string, any]) => {
                const meta = ERROR_META[type] || { label: type, bg: '#f3f4f6', color: '#6b7280' }
                return (
                  <span key={type} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, background: meta.bg, color: meta.color, border: `1px solid ${meta.color}30`, borderRadius: 20, padding: '4px 12px', fontSize: 12, fontWeight: 700 }}>
                    {meta.label} <span style={{ fontWeight: 400, opacity: 0.8 }}>{count}×</span>
                  </span>
                )
              })}
            </div>
            {bs.top_missed_codes?.length > 0 && (
              <div>
                <div style={{ fontSize: 11, fontWeight: 700, color: '#9ca3af', textTransform: 'uppercase' as const, letterSpacing: 0.5, marginBottom: 6 }}>Top missed codes</div>
                <div style={{ display: 'flex', flexWrap: 'wrap' as const, gap: 6 }}>
                  <DescribedCodes codes={bs.top_missed_codes.map((m: any) => m.code)}>{describe => bs.top_missed_codes.map((m: any) => (
                    <span key={m.code} title={describe(m.code) || undefined} style={{ background: '#fee2e2', color: '#dc2626', border: '1px solid #fecaca', borderRadius: 20, padding: '3px 10px', fontSize: 12, fontWeight: 700, cursor: describe(m.code) ? 'help' : undefined }}>
                      {m.code} <span style={{ fontWeight: 400, opacity: 0.7 }}>({m.count}×)</span>
                    </span>
                  ))}</DescribedCodes>
                </div>
              </div>
            )}
          </div>
        )
      })()}

      {/* Coder summary table */}
      <div style={styles.table}>
        <div style={{ ...styles.tableHeader, gridTemplateColumns: coderCols }}>
          <span>Coder</span>
          <span style={{ textAlign: 'center' }}>Charts</span>
          <span style={{ textAlign: 'center' }}>Average Score</span>
          {showCoderDpo && <span style={{ textAlign: 'center' }}>Code Accuracy (DPO)</span>}
          <span style={{ textAlign: 'center' }}>Result</span>
        </div>

        {coder_summaries.map((c: any, i: number) => {
          const isOpen = expanded === c.coder_name
          return (
            <div key={c.coder_name}>
              {/* Coder row */}
              <div
                className={i % 2 === 1 ? 'pl-tr-alt' : 'pl-tr'}
                style={{ ...styles.tableRow, cursor: 'pointer', gridTemplateColumns: coderCols, alignItems: 'center' }}
                onClick={() => { setExpanded(isOpen ? null : c.coder_name); setExpandedChart(null) }}
              >
                <span style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
                  {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                  {c.coder_name}
                </span>
                <span style={{ textAlign: 'center', color: '#374151' }}>{c.chart_count}</span>
                <span style={{ textAlign: 'center', fontWeight: 700, color: c.avg_total == null ? '#6b7280' : scoreColor(c.avg_total) }}>{c.avg_total == null ? '—' : `${c.avg_total}%`}</span>
                {showCoderDpo && <span style={{ textAlign: 'center', fontWeight: 700, color: '#3730a3' }}>{c.cumulative_dpo?.overall_accuracy == null ? 'NA' : `${c.cumulative_dpo.overall_accuracy}%`}</span>}
                <span style={{ textAlign: 'center' }}>
                  {(() => { const b = pfBadge(c.pass_fail); return <span style={{ fontWeight: 700, color: b.color, background: b.bg, padding: '2px 8px', borderRadius: 10, fontSize: 12 }}>{b.label}</span> })()}
                </span>
              </div>

              {/* Expanded: cumulative panel + per-chart rows */}
              {isOpen && (
                <div style={styles.chartDetail}>
                  {/* Cumulative summary */}
                  <div style={{ background: '#f8faff', border: '1px solid #e0e7ff', borderRadius: 10, marginBottom: 12, overflow: 'hidden' }}>
                    {/* Header bar */}
                    <div style={{ background: '#ede9fe', padding: '7px 18px', display: 'flex', gap: 24 }}>
                      <span style={{ fontSize: 11, fontWeight: 700, color: '#6366f1', textTransform: 'uppercase' as const, letterSpacing: 0.7 }}>Cumulative — This Batch</span>
                      {dpo_shown && c.cumulative_dpo && <span style={{ fontSize: 11, fontWeight: 700, color: '#a78bfa', textTransform: 'uppercase' as const, letterSpacing: 0.7, marginLeft: 'auto' }}>Accuracy (DPO)</span>}
                    </div>
                    {/* One wrapping grid rather than two flex groups.
                        The left group was flex:'0 0 auto', so it could not
                        shrink, and the four accuracy tiles beside it were left
                        to absorb every narrowing — with labels as long as
                        "Overall accuracy (DPO)" the row ran off the right edge
                        instead of reflowing. auto-fit lets the tiles wrap onto
                        a second line, and the 1px gap over a tinted background
                        draws the dividers the borders used to. */}
                    <div style={{
                      display: 'grid',
                      gridTemplateColumns: 'repeat(auto-fit, minmax(128px, 1fr))',
                      gap: 1, background: '#e0e7ff',
                    }}>
                      {[
                        { value: String(c.charts_scored ?? c.chart_count), label: 'Charts Graded', color: '#374151', bg: '#f8faff' },
                        { value: c.avg_total == null ? '—' : `${c.avg_total}%`, label: 'Average Score', color: c.avg_total == null ? '#6b7280' : scoreColor(c.avg_total), extra: gradingMetricStyle },
                        ...(dpo_shown && c.cumulative_dpo ? [
                          c.cumulative_dpo.overall_accuracy != null ? { value: `${c.cumulative_dpo.overall_accuracy}%`, label: 'Code accuracy (DPO)', color: scoreColor(c.cumulative_dpo.overall_accuracy), extra: accuracyMetricStyle } : null,
                          ...dpoElements.filter(([k]) => c.cumulative_dpo[`${k}_total`] > 0).map(([k, label]) => ({
                            value: c.cumulative_dpo[`${k}_accuracy`] == null ? 'NA' : `${c.cumulative_dpo[`${k}_accuracy`]}%`,
                            label, color: scoreColor(c.cumulative_dpo[`${k}_accuracy`] ?? 0), extra: accuracyMetricStyle })),
                        ] : []),
                      ].filter(Boolean).map((s: any, si) => (
                        <div key={si} style={{
                          textAlign: 'center' as const, padding: '14px 10px',
                          background: '#f8faff', minWidth: 0,
                          borderRight: '1px solid #e0e7ff',
                          borderBottom: '1px solid #e0e7ff',
                          ...(s.extra || {}),
                          ...(s.bg ? { background: s.bg } : {}),
                        }}>
                          <div style={{ fontSize: 23, fontWeight: 800, color: s.color, lineHeight: 1.1 }}>{s.value}</div>
                          {/* Wraps instead of forcing the tile wider. The
                              letter-spacing went with it — on a two-word label
                              in a narrow tile it buys nothing and costs room. */}
                          <div style={{ fontSize: 10, color: '#9ca3af', fontWeight: 600,
                                        textTransform: 'uppercase' as const, marginTop: 6,
                                        lineHeight: 1.3, wordBreak: 'break-word' as const }}>{s.label}</div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Per-chart header */}
                  {/* This column showed total_score under the heading
                      "Accuracy", which is the weighted score and not an
                      accuracy figure at all. DPO accuracy was already in the
                      per-chart payload and simply never rendered — the two
                      numbers answer different questions and now sit side by
                      side, which is how they read on the coder summary above. */}
                  <div style={{ display: 'grid', gridTemplateColumns: chartCols, gap: 8, padding: '8px 12px', fontSize: 11, fontWeight: 700, color: '#9ca3af', textTransform: 'uppercase', letterSpacing: 0.5, borderBottom: '1px solid #f0f0f0' }}>
                    <span>Chart</span>
                    <span>Category</span>
                    <span style={{ textAlign: 'center' }}>Score</span>
                    {showChartDpo && <span style={{ textAlign: 'center' }}>Accuracy (DPO)</span>}
                    <span style={{ textAlign: 'center' }}>Result</span>
                  </div>

                  {c.charts.map((ch: any, ci: number) => {
                    const chartKey = `${c.coder_name}:${ch.chart_number}`
                    const chartOpen = expandedChart === chartKey
                    return (
                      <div key={ch.chart_number}>
                        <div
                          className={ci % 2 === 1 ? 'pl-tr-alt' : 'pl-tr'}
                          style={{ display: 'grid', gridTemplateColumns: chartCols, gap: 8, padding: '10px 12px', alignItems: 'center', cursor: ch.feedback?.length ? 'pointer' : 'default' }}
                          onClick={() => ch.feedback?.length && setExpandedChart(chartOpen ? null : chartKey)}
                        >
                          <span style={{ display: 'flex', alignItems: 'center', gap: 5, fontWeight: 600, fontSize: 13 }}>
                            {ch.feedback?.length > 0 && (chartOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />)}
                            {ch.chart_number}
                          </span>
                          <span style={{ fontSize: 13, color: '#374151' }}>
                            {ch.category || '—'}
                            {ch.specialty && <span style={{ ...styles.badge, marginLeft: 6, fontSize: 10, padding: '1px 6px' }}>{ch.specialty}</span>}
                          </span>
                          <span style={{ textAlign: 'center', fontWeight: 700, fontSize: 13, color: reviewScoreColor(ch.total_score) }}>
                            {ch.total_score != null ? `${ch.total_score}%` : '—'}
                            {ch.drg_flag && !ch.drg_reviewed && <span title="DRG review pending" style={{ marginLeft: 4, fontSize: 10, color: '#d97706' }}>⏳</span>}
                            {ch.drg_reviewed && ch.drg_reviewed_by && (
                              <span title={`DRG reviewed by ${ch.drg_reviewed_by}${ch.drg_reviewed_at ? ' on ' + new Date(ch.drg_reviewed_at).toLocaleDateString() : ''}`} style={{ marginLeft: 4, fontSize: 10, color: '#6b7280', cursor: 'help' }}>✓DRG</span>
                            )}
                          </span>
                          {showChartDpo && (
                            <span style={{ textAlign: 'center', fontWeight: 700, fontSize: 13,
                              color: ch.dpo_overall_accuracy != null ? scoreColor(ch.dpo_overall_accuracy) : '#d1d5db' }}>
                              {/* Blank rather than 0% where this chart carries no
                                  DPO figure — a specialty that does not compute it
                                  has not scored zero. */}
                              {ch.dpo_overall_accuracy != null ? `${ch.dpo_overall_accuracy}%` : '—'}
                            </span>
                          )}
                          <span style={{ textAlign: 'center' }}>
                            {(() => { const b = pfBadge(ch.pass_fail); return <span style={{ fontWeight: 700, fontSize: 12, color: b.color }}>{b.label}</span> })()}
                          </span>
                        </div>

                        {/* Feedback detail */}
                        {chartOpen && ch.feedback?.length > 0 && (
                          // The same grouped renderer the review screens fall
                          // back to, so a finding reads the same everywhere.
                          <div style={{ margin: '0 12px 8px 24px' }}>
                            <GradingFeedback feedback={ch.feedback}
                              sdxKey={ch.sdx_answer_key || []}
                              pdxKey={ch.pdx_answer_key ? [{ code: ch.pdx_answer_key }] : []} />
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
