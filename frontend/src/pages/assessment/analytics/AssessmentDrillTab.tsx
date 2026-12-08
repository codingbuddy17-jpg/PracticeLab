import { useState, useEffect, useMemo } from 'react'
import toast from 'react-hot-toast'
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Cell } from 'recharts'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { getAssessmentAnalyticsByAssessment, getAssessmentQuestionSummary, listAssessmentHistory, QuestionSummaryRow } from '../../../api'
import { errorMessage } from '../../../api/errors'
import { QuestionDetail, VOIDED_BADGE, REKEY_BADGE } from './QuestionDetail'
import { scoreColor, bandColor, fmt, fmtTime, KpiCard, Panel, DiffBadge, PassBadge, LoadingSpinner, EmptyState, rateColor, inputStyle, topicRagColor } from './helpers'
import { usePagination } from '../../../components/Paginator'

export function AssessmentDrillTab() {
  const [assessments, setAssessments] = useState<any[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(false)
  const [listLoading, setListLoading] = useState(true)
  const [assessmentQuery, setAssessmentQuery] = useState('')
  // Bumped after a question's key is corrected, so the figures reload.
  const [reloadKey, setReloadKey] = useState(0)

  const filteredAssessments = useMemo(() => {
    const q = assessmentQuery.trim().toLowerCase()
    if (!q) return assessments.slice(0, 150)
    return assessments
      .filter((a: any) => [
        a.assessment_name,
        a.batch_name,
        a.config_name,
        a.generated_by,
        a.generated_at ? new Date(a.generated_at).toLocaleDateString() : '',
      ].some(v => String(v || '').toLowerCase().includes(q)))
      .slice(0, 150)
  }, [assessments, assessmentQuery])

  useEffect(() => {
    listAssessmentHistory()
      .then(setAssessments)
      .catch(() => toast.error('Failed to load assessments'))
      .finally(() => setListLoading(false))
  }, [])

  useEffect(() => {
    if (selectedId == null) return
    // A reload after a key change keeps the screen in place rather than
    // blanking it, so the trainer stays on the question they just changed.
    if (!reloadKey) { setLoading(true); setData(null) }
    getAssessmentAnalyticsByAssessment(selectedId)
      .then(setData)
      .catch(() => toast.error('Failed to load assessment analytics'))
      .finally(() => setLoading(false))
  }, [selectedId, reloadKey])

  return (
    <div>
      <Panel>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
          <label style={{ fontSize: 13, fontWeight: 700, color: '#374151' }}>Select Assessment:</label>
          <input
            style={{ ...inputStyle, minWidth: 240 }}
            placeholder="Search assessment, batch, trainer"
            value={assessmentQuery}
            onChange={(e) => setAssessmentQuery(e.target.value)}
          />
          {listLoading ? (
            <span style={{ fontSize: 13, color: '#9ca3af' }}>Loading…</span>
          ) : (
            <select
              style={{ padding: '8px 14px', borderRadius: 10, border: '1px solid #e5e7eb', fontSize: 13, background: 'white', cursor: 'pointer', minWidth: 300 }}
              value={selectedId ?? ''}
              onChange={(e) => { setReloadKey(0); setSelectedId(e.target.value ? Number(e.target.value) : null) }}
            >
              <option value="">— Choose an assessment —</option>
              {filteredAssessments.map((a: any) => (
                <option key={a.id} value={a.id}>
                  {a.assessment_name} · {a.batch_name || 'Ungrouped'} · {a.generated_at ? new Date(a.generated_at).toLocaleDateString() : '—'}
                </option>
              ))}
            </select>
          )}
          {!listLoading && assessments.length > filteredAssessments.length && (
            <span style={{ fontSize: 12, color: '#9ca3af' }}>Showing {filteredAssessments.length} of {assessments.length}</span>
          )}
        </div>
      </Panel>

      {loading && <LoadingSpinner />}
      {!loading && selectedId && !data && <EmptyState message="No data found for this assessment." />}
      {!loading && !selectedId && <EmptyState message="Select an assessment above to see detailed analytics." />}
      {data && !loading && <AssessmentDrillContent data={data} onChanged={() => setReloadKey(k => k + 1)} />}
    </div>
  )
}

function CoderResultsTable({ rows, passThreshold }: { rows: any[]; passThreshold?: number }) {
  const [query, setQuery] = useState('')
  const [sortBy, setSortBy] = useState<'score' | 'name' | 'emp' | 'time'>('score')
  const filteredRows = useMemo(() => {
    const q = query.trim().toLowerCase()
    const visible = q
      ? rows.filter((row: any) => [row.coder_name, row.employee_id].some(v => String(v || '').toLowerCase().includes(q)))
      : rows
    return [...visible].sort((a: any, b: any) => {
      if (sortBy === 'name') return String(a.coder_name || '').localeCompare(String(b.coder_name || ''))
      if (sortBy === 'emp') return String(a.employee_id || '').localeCompare(String(b.employee_id || ''))
      if (sortBy === 'time') return (a.time_taken_seconds ?? Number.MAX_SAFE_INTEGER) - (b.time_taken_seconds ?? Number.MAX_SAFE_INTEGER)
      return (b.score_pct ?? -1) - (a.score_pct ?? -1)
    })
  }, [rows, query, sortBy])
  const { pageData, Paginator } = usePagination(filteredRows, 15)
  return (
    <>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', marginBottom: 12 }}>
        <input
          style={{ ...inputStyle, minWidth: 240 }}
          placeholder="Search coder or employee ID"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select
          value={sortBy}
          onChange={(e) => setSortBy(e.target.value as any)}
          style={{ ...inputStyle, minWidth: 150 }}
        >
          <option value="score">Sort by score</option>
          <option value="name">Sort by coder</option>
          <option value="emp">Sort by emp ID</option>
          <option value="time">Sort by time</option>
        </select>
        <span style={{ fontSize: 12, color: '#9ca3af' }}>{filteredRows.length} coders</span>
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
          <thead>
            <tr style={{ borderBottom: '2px solid #e5e7eb' }}>
              {['Coder', 'Emp ID', 'Score', 'Correct', 'Time', 'Pass/Fail', 'Auto-submit'].map(h => (
                <th key={h} style={{ textAlign: 'left', padding: '8px 12px', color: '#6b7280', fontWeight: 700, fontSize: 11, textTransform: 'uppercase', letterSpacing: 0.4 }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pageData.map((row: any, i: number) => (
              <tr key={i} style={{ borderBottom: '1px solid #f3f4f6' }}>
                <td style={{ padding: '9px 12px', fontWeight: 600 }}>{row.coder_name}</td>
                <td style={{ padding: '9px 12px', color: '#6b7280' }}>{row.employee_id || '—'}</td>
                <td style={{ padding: '9px 12px', fontWeight: 800, color: scoreColor(row.score_pct, passThreshold) }}>{fmt(row.score_pct)}</td>
                <td style={{ padding: '9px 12px', color: '#374151' }}>{row.correct_count}/{row.total_questions}</td>
                <td style={{ padding: '9px 12px', color: '#6b7280' }}>{fmtTime(row.time_taken_seconds)}</td>
                <td style={{ padding: '9px 12px' }}><PassBadge pf={row.pass_fail} /></td>
                <td style={{ padding: '9px 12px' }}>
                  {row.auto_submitted && (
                    <span style={{ fontSize: 11, background: '#fef3c7', color: '#92400e', padding: '2px 8px', borderRadius: 20, fontWeight: 700 }}>Auto</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {filteredRows.length === 0 && <EmptyState message="No coders match the current search." />}
      </div>
      <Paginator />
    </>
  )
}

function QuestionAccuracyTable({ rows, assessmentId, onChanged }: {
  rows: any[]; assessmentId: number; onChanged: () => void
}) {
  const [query, setQuery] = useState('')
  // Who answered what, loaded once on the first question opened.
  const [openId, setOpenId] = useState<string | null>(null)
  const [summary, setSummary] = useState<Record<string, QuestionSummaryRow> | null>(null)
  const [summaryLoading, setSummaryLoading] = useState(false)

  async function loadSummary() {
    setSummaryLoading(true)
    try {
      const qs = await getAssessmentQuestionSummary(assessmentId)
      setSummary(Object.fromEntries(qs.map(q => [q.question_id, q])))
    } catch (e) {
      toast.error(errorMessage(e, 'Could not load who answered what'))
    } finally { setSummaryLoading(false) }
  }

  function toggle(qid: string) {
    const next = openId === qid ? null : qid
    setOpenId(next)
    if (next && !summary && !summaryLoading) loadSummary()
  }

  function changed() {
    setSummary(null)
    loadSummary()
    onChanged()
  }
  const [topic, setTopic] = useState('')
  const [difficulty, setDifficulty] = useState('')
  const [missedOnly, setMissedOnly] = useState(false)
  const topics = useMemo(() => Array.from(new Set(rows.map((r: any) => r.topic || 'Unknown'))).sort(), [rows])
  const difficulties = useMemo(() => Array.from(new Set(rows.map((r: any) => r.difficulty || 'Unknown'))).sort(), [rows])
  const filteredRows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return rows.filter((row: any) => {
      const searchMatch = !q || [row.question_id, row.question_text, row.topic].some(v => String(v || '').toLowerCase().includes(q))
      const topicMatch = !topic || (row.topic || 'Unknown') === topic
      const diffMatch = !difficulty || (row.difficulty || 'Unknown') === difficulty
      const missedMatch = !missedOnly || row.accuracy_pct == null || row.accuracy_pct < 100
      return searchMatch && topicMatch && diffMatch && missedMatch
    })
  }, [rows, query, topic, difficulty, missedOnly])
  const { pageData, Paginator } = usePagination(filteredRows, 20)
  return (
    <>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', marginBottom: 12 }}>
        <input
          style={{ ...inputStyle, minWidth: 260 }}
          placeholder="Search question, text, topic"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select value={topic} onChange={(e) => setTopic(e.target.value)} style={{ ...inputStyle, minWidth: 160 }}>
          <option value="">All topics</option>
          {topics.map(t => <option key={t} value={t}>{t}</option>)}
        </select>
        <select value={difficulty} onChange={(e) => setDifficulty(e.target.value)} style={{ ...inputStyle, minWidth: 150 }}>
          <option value="">All difficulty</option>
          {difficulties.map(d => <option key={d} value={d}>{d}</option>)}
        </select>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, color: '#374151', fontWeight: 700 }}>
          <input type="checkbox" checked={missedOnly} onChange={(e) => setMissedOnly(e.target.checked)} />
          Missed only
        </label>
        <span style={{ fontSize: 12, color: '#9ca3af' }}>{filteredRows.length} questions</span>
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
          <thead>
            <tr style={{ borderBottom: '2px solid #e5e7eb' }}>
              {['Question', 'Topic', 'Difficulty', 'Accuracy', 'Responses'].map(h => (
                <th key={h} style={{ textAlign: 'left', padding: '8px 12px', color: '#6b7280', fontWeight: 700, fontSize: 11, textTransform: 'uppercase', letterSpacing: 0.4 }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pageData.map((q: any) => [
              <tr key={q.question_id} onClick={() => toggle(q.question_id)}
                style={{ borderBottom: '1px solid #f3f4f6', cursor: 'pointer', background: openId === q.question_id ? '#faf5ff' : undefined }}>
                <td style={{ padding: '9px 12px', minWidth: 320 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600, color: '#111', fontSize: 12 }}>
                    {openId === q.question_id ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                    {q.question_id}
                    {q.voided && <span style={VOIDED_BADGE}>VOIDED</span>}
                    {q.key_corrected && <span style={REKEY_BADGE}>KEY CORRECTED</span>}
                  </div>
                  <div style={{ color: '#6b7280', fontSize: 11, marginTop: 2, lineHeight: 1.4, paddingLeft: 19 }}>{q.question_text}</div>
                </td>
                <td style={{ padding: '9px 12px', color: '#374151', fontSize: 12 }}>{q.topic}</td>
                <td style={{ padding: '9px 12px' }}><DiffBadge diff={q.difficulty} /></td>
                <td style={{ padding: '9px 12px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <div style={{ width: 70, height: 6, background: '#f3f4f6', borderRadius: 3 }}>
                      {q.accuracy_pct != null && (
                        <div style={{ height: '100%', borderRadius: 3, width: `${Math.min(q.accuracy_pct, 100)}%`, background: scoreColor(q.accuracy_pct) }} />
                      )}
                    </div>
                    <span style={{ fontWeight: 700, color: scoreColor(q.accuracy_pct), fontSize: 12 }}>
                      {q.accuracy_pct != null ? `${q.accuracy_pct}%` : '—'}
                    </span>
                  </div>
                </td>
                <td style={{ padding: '9px 12px', color: '#6b7280', fontSize: 12 }}>{q.correct}/{q.total}</td>
              </tr>,
              openId === q.question_id && (
                <tr key={`${q.question_id}-detail`}>
                  <td colSpan={5} style={{ padding: 0 }}>
                    {summary && summary[q.question_id] ? (
                      <QuestionDetail assessmentId={assessmentId} q={summary[q.question_id]} onChanged={changed} />
                    ) : (
                      <div style={{ padding: '12px 16px', fontSize: 12, color: '#9ca3af' }}>Loading…</div>
                    )}
                  </td>
                </tr>
              ),
            ])}
          </tbody>
        </table>
        {filteredRows.length === 0 && <EmptyState message="No questions match the current filters." />}
      </div>
      <Paginator />
    </>
  )
}

function AssessmentDrillContent({ data, onChanged }: { data: any; onChanged: () => void }) {
  const statusCounts = data.status_counts || {}
  return (
    <div>
      <Panel>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <div style={{ fontSize: 18, fontWeight: 800, color: '#111', marginBottom: 4 }}>{data.assessment_name}</div>
            <div style={{ fontSize: 13, color: '#6b7280' }}>
              Generated by <strong>{data.generated_by}</strong> &nbsp;·&nbsp;
              {data.generated_at ? new Date(data.generated_at).toLocaleDateString() : '—'} &nbsp;·&nbsp;
              {data.total_questions} questions &nbsp;·&nbsp; {data.duration_minutes}min time limit
            </div>
          </div>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <div style={{ fontSize: 12, background: 'rgba(124,58,237,0.1)', borderRadius: 8, padding: '6px 12px', color: '#7c3aed', fontWeight: 700 }}>
              {data.total_submitted}/{data.total_sessions} submitted
            </div>
            {['pending', 'in_progress', 'expired'].map((status) => (
              statusCounts[status] ? (
                <div key={status} style={{ fontSize: 12, background: '#f9fafb', borderRadius: 8, padding: '6px 12px', color: '#6b7280', fontWeight: 700 }}>
                  {status.replace('_', ' ')}: {statusCounts[status]}
                </div>
              ) : null
            ))}
          </div>
        </div>
      </Panel>

      <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', marginBottom: 22 }}>
        <KpiCard label="Avg Score" value={fmt(data.avg_score)} color={scoreColor(data.avg_score, data.pass_threshold)} />
        <KpiCard label="Pass Rate" value={fmt(data.pass_rate)} color={rateColor(data.pass_rate)} sub={`${data.passed_count ?? '—'}/${data.total_submitted ?? 0} passed`} />
        <KpiCard label="Min Score" value={fmt(data.min_score)} color={scoreColor(data.min_score, data.pass_threshold)} />
        <KpiCard label="Max Score" value={fmt(data.max_score)} color={scoreColor(data.max_score, data.pass_threshold)} />
        <KpiCard label="Completion" value={fmt(data.completion_rate)} sub={`${data.total_submitted}/${data.total_sessions} submitted`} />
        <KpiCard label="Auto-submits" value={fmt(data.auto_submit_rate)} color={data.auto_submit_rate > 20 ? '#d97706' : undefined} sub={`${data.auto_submitted_count ?? 0}/${data.total_submitted ?? 0}`} />
      </div>

      {data.score_distribution && (
        <Panel title="Score Distribution">
          <ResponsiveContainer width="100%" height={200}>
            <BarChart data={data.score_distribution} margin={{ top: 5, right: 20, left: 0, bottom: 5 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(0,0,0,0.06)" />
              <XAxis dataKey="band" tick={{ fontSize: 12 }} />
              <YAxis tick={{ fontSize: 12 }} allowDecimals={false} />
              <Tooltip formatter={(v: any) => [v, 'Coders']} />
              <Bar dataKey="count" radius={[4, 4, 0, 0]}>
                {(data.score_distribution as any[]).map((entry: any, i: number) => (
                  <Cell key={i} fill={bandColor(entry.band)} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </Panel>
      )}

      {data.coder_rows && data.coder_rows.length > 0 && (
        <Panel title="Coder Results">
          <CoderResultsTable rows={data.coder_rows} passThreshold={data.pass_threshold} />
        </Panel>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        {data.topic_breakdown && data.topic_breakdown.length > 0 && (
          <Panel title="Accuracy by Topic">
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {(data.topic_breakdown as any[]).map((t: any, i: number) => (
                <div key={i}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 3 }}>
                    <span style={{ fontWeight: 600, color: '#374151' }}>{t.topic}</span>
                    <span style={{ color: topicRagColor(t.avg_accuracy), fontWeight: 700 }}>
                      {t.avg_accuracy != null ? `${t.avg_accuracy}%` : '—'} ({t.correct ?? 0}/{t.total ?? 0})
                    </span>
                  </div>
                  <div style={{ height: 7, background: '#f3f4f6', borderRadius: 4 }}>
                    {t.avg_accuracy != null && (
                      <div style={{ height: '100%', borderRadius: 4, width: `${Math.min(t.avg_accuracy, 100)}%`, background: topicRagColor(t.avg_accuracy), transition: 'width 0.5s' }} />
                    )}
                  </div>
                </div>
              ))}
            </div>
          </Panel>
        )}

        {data.difficulty_calibration && (
          <Panel title="Difficulty Calibration">
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {(data.difficulty_calibration as any[]).map((d: any, i: number) => (
                <div key={i} style={{ background: 'rgba(249,250,251,0.8)', borderRadius: 10, padding: '12px 14px', border: '1px solid #f3f4f6' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <DiffBadge diff={d.difficulty} />
                    <span style={{ fontSize: 11, color: '#9ca3af' }}>{d.question_count} questions</span>
                  </div>
                  <div style={{ display: 'flex', gap: 16, marginTop: 8 }}>
                    <div>
                      <div style={{ fontSize: 10, color: '#9ca3af', fontWeight: 600 }}>EXPECTED</div>
                      <div style={{ fontSize: 16, fontWeight: 800, color: '#6b7280' }}>{d.expected_accuracy}%</div>
                    </div>
                    <div>
                      <div style={{ fontSize: 10, color: '#9ca3af', fontWeight: 600 }}>ACTUAL</div>
                      <div style={{ fontSize: 16, fontWeight: 800, color: scoreColor(d.actual_accuracy) }}>
                        {d.actual_accuracy != null ? `${d.actual_accuracy}%` : '—'}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </Panel>
        )}
      </div>

      {data.question_accuracy && data.question_accuracy.length > 0 && (
        <Panel title="Question Accuracy (Most-Missed First)">
          <div style={{ fontSize: 12, color: '#6b7280', marginBottom: 10 }}>
            Open a question to see who answered it right or wrong, and to correct its key or void it.
          </div>
          <QuestionAccuracyTable rows={data.question_accuracy} assessmentId={data.assessment_id} onChanged={onChanged} />
        </Panel>
      )}
    </div>
  )
}
