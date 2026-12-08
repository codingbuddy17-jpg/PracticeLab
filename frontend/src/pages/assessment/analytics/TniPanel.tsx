import { useMemo, useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { LineChart, Line, XAxis, YAxis, Tooltip, Legend, ReferenceLine, ResponsiveContainer, CartesianGrid } from 'recharts'
import { usePagination } from '../../../components/Paginator'
import { inputStyle, topicRagBg, topicRagColor, TOPIC_AMBER, TOPIC_GREEN } from './helpers'

/**
 * Training Need Identification for one batch. Everything here is computed once
 * server-side (services/assessment_tni.py) and the PDF and Excel read the same
 * build, so the screen never re-judges a topic. Trainer only.
 */

const s: Record<string, React.CSSProperties> = {
  h: { fontSize: 13, fontWeight: 800, color: '#111', marginBottom: 4 },
  sub: { fontSize: 11, color: '#6b7280', marginBottom: 10 },
  section: { fontSize: 12, fontWeight: 800, color: '#374151', margin: '18px 0 8px' },
  card: { border: '1px solid #e5e7eb', borderRadius: 10, background: '#fff', marginBottom: 8 },
  cardHead: { display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', cursor: 'pointer', background: 'none', border: 'none', width: '100%', textAlign: 'left' },
  pill: { display: 'inline-flex', alignItems: 'center', gap: 4, borderRadius: 20, padding: '2px 10px', fontSize: 11, fontWeight: 700, whiteSpace: 'nowrap' },
  muted: { fontSize: 11, color: '#6b7280' },
  body: { padding: '0 14px 12px 34px', fontSize: 12, color: '#374151' },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: 12 },
  th: { textAlign: 'left', padding: '6px 8px', fontSize: 10, fontWeight: 800, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 0.3, borderBottom: '1px solid #e5e7eb', whiteSpace: 'nowrap' },
  td: { padding: '6px 8px', borderBottom: '1px solid #f3f4f6', verticalAlign: 'top' },
  link: { background: 'none', border: 'none', color: '#7c3aed', cursor: 'pointer', fontSize: 12, fontWeight: 700, padding: 0 },
}

const BAND_LABEL: Record<string, string> = {
  red: 'Red', amber: 'Amber', green: 'Green',
}
const BAND_STYLE: Record<string, React.CSSProperties> = {
  red: { background: '#fee2e2', color: '#991b1b' },
  amber: { background: '#fef3c7', color: '#92400e' },
  green: { background: '#dcfce7', color: '#166534' },
}
const LIMITED_STYLE: React.CSSProperties = { background: '#f3f4f6', color: '#6b7280' }
const GAP_STYLE: Record<string, React.CSSProperties> = {
  check_questions: { background: '#ede9fe', color: '#5b21b6' },
  group: { background: '#fee2e2', color: '#991b1b' },
  individual: { background: '#e0f2fe', color: '#075985' },
  watch: { background: '#f3f4f6', color: '#374151' },
  recheck: { background: '#f3f4f6', color: '#374151' },
}
const FLAG_LABEL: Record<string, string> = {
  misleading: 'Misleading', skipped: 'Often skipped', very_hard: 'Very hard', strong_miss: 'Strong coders miss it',
}
const LINE_COLOURS = ['#dc2626', '#d97706', '#7c3aed', '#0891b2', '#4b5563']
const TOPIC_CARDS = 10
const NAME_SEARCH_AT = 12

function BandPill({ band }: { band: string | null }) {
  if (!band) return null
  return <span style={{ ...s.pill, ...BAND_STYLE[band] }}>{BAND_LABEL[band]}</span>
}

/** Thin evidence is a tag beside the band, never a band of its own. */
function LimitedTag({ t }: { t: any }) {
  if (!t.limited) return null
  return <span style={{ ...s.pill, ...LIMITED_STYLE, fontWeight: 600 }}>Limited data · {t.limited_text}</span>
}

export function TniPanel({ tni }: { tni: any }) {
  const [showAllCards, setShowAllCards] = useState(false)
  const [open, setOpen] = useState<string | null>(null)

  const topics: any[] = tni?.topics || []
  const needs = useMemo(() => topics.filter(t => t.band === 'red' || t.band === 'amber'), [topics])
  const green = useMemo(() => topics.filter(t => t.band === 'green'), [topics])
  const cards = showAllCards ? needs : needs.slice(0, TOPIC_CARDS)
  const sum = tni?.summary || {}
  const ev = tni?.evidence || {}

  return (
    <div style={{ marginTop: 20, marginBottom: 20 }}>
      <div style={s.h}>Training Need Identification (TNI)</div>
      <div style={s.sub}>
        Topic accuracy in RAG bands: green {TOPIC_GREEN}% and above, amber {TOPIC_AMBER}–{TOPIC_GREEN}%, red below {TOPIC_AMBER}%.
        Every answered topic is banded from this batch's answers; one with fewer than {ev.min_answers ?? 5} answers
        or {ev.min_questions ?? 2} questions is tagged limited data — re-check it on the next paper before planning training.
        These are coaching bands, not the pass mark each paper was graded against.
      </div>

      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 12 }}>
        <span style={{ ...s.pill, ...BAND_STYLE.red }}>{sum.red ?? 0} red</span>
        <span style={{ ...s.pill, ...BAND_STYLE.amber }}>{sum.amber ?? 0} amber</span>
        <span style={{ ...s.pill, ...BAND_STYLE.green }}>{sum.green ?? 0} green</span>
        {sum.limited > 0 && <span style={{ ...s.pill, ...LIMITED_STYLE }}>{sum.limited} on limited data</span>}
        {sum.check_questions > 0 && (
          <span style={{ ...s.pill, ...GAP_STYLE.check_questions }}>{sum.check_questions} to check before teaching</span>
        )}
      </div>

      <div style={s.section}>Topics needing training</div>
      {needs.length === 0
        ? <div style={{ fontSize: 12, color: '#9ca3af' }}>None — every answered topic is at {TOPIC_GREEN}% or above.</div>
        : cards.map(t => (
          <TopicCard key={t.topic_key} t={t} open={open === t.topic_key}
            onToggle={() => setOpen(open === t.topic_key ? null : t.topic_key)} />
        ))}
      {needs.length > TOPIC_CARDS && (
        <button style={s.link} onClick={() => setShowAllCards(!showAllCards)}>
          {showAllCards ? `Show the weakest ${TOPIC_CARDS} only` : `Show all ${needs.length} topics needing training`}
        </button>
      )}

      {green.length > 0 && (
        <>
          <div style={s.section}>Strong topics</div>
          <ChipList items={green} band="green" />
        </>
      )}

      {(tni?.papers || []).length > 1 && <ProgressGrid tni={tni} />}

      <CoderActions actions={tni?.coder_actions || []} questions={tni?.questions || {}} />
    </div>
  )
}

function ChipList({ items, band }: { items: any[]; band: string }) {
  return (
    <div style={{ maxHeight: 120, overflowY: 'auto' }}>
      {items.map(t => (
        <span key={t.topic_key}
          title={`${t.correct} of ${t.total} answers correct across ${t.questions} question(s)${t.limited ? ' — limited data, re-check on the next paper' : ''}`}
          style={{ ...s.pill, ...BAND_STYLE[band], margin: '3px 4px 3px 0' }}>
          {t.topic} <span style={{ opacity: 0.7 }}>{t.accuracy_pct != null ? `${t.accuracy_pct}%` : 'NA'} · {t.total}{t.limited ? ' · limited data' : ''}</span>
        </span>
      ))}
    </div>
  )
}

function TopicCard({ t, open, onToggle }: { t: any; open: boolean; onToggle: () => void }) {
  const [who, setWho] = useState('')
  const weak: any[] = t.weak_coders || []
  const q = who.trim().toLowerCase()
  const shownWeak = q ? weak.filter(w => `${w.coder_name} ${w.employee_id || ''}`.toLowerCase().includes(q)) : weak
  const cm = t.chart_matches
  return (
    <div style={s.card}>
      <button style={s.cardHead} onClick={onToggle}>
        <span style={{ color: '#7c3aed' }}>{open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</span>
        <span style={{ fontWeight: 800, fontSize: 13, color: '#111' }}>{t.topic}</span>
        <BandPill band={t.band} />
        <LimitedTag t={t} />
        <span style={{ fontWeight: 800, fontSize: 13, color: topicRagColor(t.accuracy_pct) }}>{t.accuracy_pct}%</span>
        <span style={s.muted}>{t.correct}/{t.total} answers · {t.questions} question{t.questions !== 1 ? 's' : ''}</span>
        {t.gap && <span style={{ ...s.pill, ...GAP_STYLE[t.gap] }}>{t.gap_text}</span>}
        {cm && <span style={{ ...s.muted, marginLeft: 'auto' }}>{cm.total} matching chart{cm.total !== 1 ? 's' : ''} in Chart Library</span>}
      </button>
      {open && (
        <div style={s.body}>
          {t.insights?.length > 0 && (
            <ul style={{ margin: '0 0 10px', paddingLeft: 18 }}>
              {t.insights.map((x: string, i: number) => <li key={i} style={{ marginBottom: 4 }}>{x}</li>)}
            </ul>
          )}
          {t.spellings?.length > 1 && (
            <div style={{ ...s.muted, marginBottom: 8 }}>Counted together: {t.spellings.map((x: string) => `"${x}"`).join(', ')}</div>
          )}

          {t.missed_questions?.length > 0 && (
            <>
              <div style={{ fontWeight: 700, margin: '8px 0 4px' }}>Most-missed questions</div>
              <QuestionTable rows={t.missed_questions} />
            </>
          )}
          {t.suspect_questions?.length > 0 && (
            <>
              <div style={{ fontWeight: 700, margin: '10px 0 4px', color: '#5b21b6' }}>Questions to check before teaching</div>
              <QuestionTable rows={t.suspect_questions} />
            </>
          )}

          <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap', margin: '10px 0' }}>
            <SplitTable title="By question type" split={t.by_type} />
            <SplitTable title="By difficulty" split={t.by_difficulty} />
          </div>

          {cm && (
            <div style={{ ...s.muted, marginBottom: 8 }}>
              Chart Library: {cm.total} active chart{cm.total !== 1 ? 's' : ''} whose category contains "{t.topic}"
              ({Object.entries(cm.by_specialty).map(([k, v]) => `${k} ${v}`).join(', ')}) — what a batch filter of this topic would draw on.
            </div>
          )}

          {weak.length > 0 && (
            <>
              <div style={{ fontWeight: 700, margin: '8px 0 4px' }}>
                Coders below {TOPIC_AMBER}% here ({weak.length} of {t.coders_in_topic} with 2+ answers)
              </div>
              {weak.length > NAME_SEARCH_AT && (
                <input style={{ ...inputStyle, maxWidth: 240, marginBottom: 6 }} placeholder="Find a coder…"
                  value={who} onChange={e => setWho(e.target.value)} />
              )}
              <div style={{ maxHeight: 200, overflowY: 'auto' }}>
                {shownWeak.map((w, i) => (
                  <span key={i} style={{ ...s.pill, background: '#f3f4f6', color: '#374151', margin: '2px 4px 2px 0' }}>
                    {w.coder_name}{w.employee_id ? ` (${w.employee_id})` : ''}
                    <span style={{ color: topicRagColor(w.accuracy_pct) }}>{w.correct}/{w.total}</span>
                  </span>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  )
}

function QuestionTable({ rows }: { rows: any[] }) {
  return (
    <table style={s.table}>
      <thead>
        <tr>
          <th style={s.th}>Question</th><th style={s.th}>% correct</th>
          <th style={s.th}>Wrong answer most chosen</th><th style={s.th}>Correct answer</th><th style={s.th}>Flags</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(r => (
          <tr key={r.ref}>
            <td style={s.td}>{r.question_text}<div style={s.muted}>{r.question_id} · {r.question_type} · {r.difficulty}</div></td>
            <td style={{ ...s.td, fontWeight: 800, color: topicRagColor(r.accuracy_pct), whiteSpace: 'nowrap' }}>
              {r.accuracy_pct}%<div style={s.muted}>{r.correct}/{r.answers}</div>
            </td>
            <td style={s.td}>
              {r.top_wrong ? <>{r.top_wrong.text}<div style={s.muted}>{r.top_wrong.count} of {r.wrong_count} wrong answers</div></> : '—'}
            </td>
            <td style={s.td}>{r.key_text}</td>
            <td style={s.td}>{(r.flags || []).map((f: string) => FLAG_LABEL[f] || f).join(', ') || '—'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function SplitTable({ title, split }: { title: string; split: Record<string, any> }) {
  const rows = Object.entries(split || {})
  if (rows.length === 0) return null
  return (
    <div>
      <div style={{ fontWeight: 700, marginBottom: 4 }}>{title}</div>
      <table style={{ ...s.table, width: 'auto' }}>
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k}>
              <td style={s.td}>{k}</td>
              <td style={{ ...s.td, fontWeight: 800, color: topicRagColor(v.accuracy_pct) }}>{v.accuracy_pct}%</td>
              <td style={{ ...s.td, ...s.muted }}>{v.correct}/{v.total}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const GRID_CAP = 20

function ProgressGrid({ tni }: { tni: any }) {
  const [all, setAll] = useState(false)
  const papers: any[] = tni.papers
  // Topics that appear on at least two papers are the ones progress can speak to.
  const rows: any[] = useMemo(
    () => (tni.topics || []).filter((t: any) => (t.progress || []).filter((p: any) => p.total > 0).length >= 2),
    [tni])
  const shown = all ? rows : rows.slice(0, GRID_CAP)
  // A line needs two papers with enough answers; a limited cell is in the
  // grid below but measures no trend.
  const lineTopics = useMemo(
    () => rows.filter((t: any) => (t.band === 'red' || t.band === 'amber')
      && t.progress.filter((c: any) => c.total > 0 && !c.limited).length >= 2).slice(0, 5),
    [rows])
  const lineData = useMemo(() => papers.map((p: any, i: number) => {
    const d: any = { paper: p.name }
    for (const t of lineTopics) {
      const c = t.progress[i]
      d[t.topic] = c && c.total > 0 && !c.limited ? c.accuracy_pct : null
    }
    return d
  }), [papers, lineTopics, tni])

  if (rows.length === 0) {
    return (
      <>
        <div style={s.section}>Progress across this batch's papers</div>
        <div style={{ fontSize: 12, color: '#9ca3af' }}>No topic appears on more than one paper yet, so there is nothing to compare.</div>
      </>
    )
  }
  return (
    <>
      <div style={s.section}>Progress across this batch's papers</div>
      <div style={s.sub}>
        Each paper in date order; the change is from the topic's previous paper with enough answers. A cell with
        fewer than {tni.evidence?.min_cell_answers ?? 3} answers is coloured but marked limited, and no change is measured from it.
      </div>
      {lineTopics.length > 0 && (
        <div style={{ height: 220, marginBottom: 12 }}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={lineData} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#f3f4f6" />
              <XAxis dataKey="paper" tick={{ fontSize: 11 }} />
              <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} unit="%" />
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <ReferenceLine y={TOPIC_GREEN} stroke="#16a34a" strokeDasharray="4 4" />
              <ReferenceLine y={TOPIC_AMBER} stroke="#dc2626" strokeDasharray="4 4" />
              {lineTopics.map((t: any, i: number) => (
                <Line key={t.topic_key} type="linear" dataKey={t.topic} stroke={LINE_COLOURS[i]}
                  strokeWidth={2} connectNulls isAnimationActive={false} />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
      <div style={{ overflowX: 'auto', maxHeight: 420, overflowY: 'auto' }}>
        <table style={s.table}>
          <thead>
            <tr>
              <th style={s.th}>Topic</th>
              {papers.map((p: any) => (
                <th key={p.id} style={s.th} title={p.generated_at ? new Date(p.generated_at).toLocaleDateString() : ''}>{p.name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((t: any) => (
              <tr key={t.topic_key}>
                <td style={{ ...s.td, fontWeight: 700, whiteSpace: 'nowrap' }}>{t.topic}</td>
                {t.progress.map((c: any) => {
                  const banded = !!c.band
                  return (
                    <td key={c.paper}
                      title={c.total ? `${c.correct} of ${c.total} correct${c.limited ? ' — limited data' : ''}` : 'Not on this paper'}
                      style={{ ...s.td, textAlign: 'center', background: banded ? topicRagBg(c.accuracy_pct) : '#f9fafb',
                        color: banded ? topicRagColor(c.accuracy_pct) : '#9ca3af', fontWeight: 700 }}>
                      {c.total ? `${c.accuracy_pct}%` : '—'}
                      {c.limited && <div style={{ fontSize: 10, fontWeight: 600, color: '#6b7280' }}>limited · n={c.total}</div>}
                      {c.change != null && c.change !== 0 && (
                        <div style={{ fontSize: 10, color: c.change > 0 ? '#16a34a' : '#dc2626' }}>
                          {c.change > 0 ? `↑${c.change}` : `↓${Math.abs(c.change)}`}
                        </div>
                      )}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > GRID_CAP && (
        <button style={{ ...s.link, marginTop: 6 }} onClick={() => setAll(!all)}>
          {all ? `Show the first ${GRID_CAP} only` : `Show all ${rows.length} topics`}
        </button>
      )}
    </>
  )
}

function CoderActions({ actions, questions }: { actions: any[]; questions: Record<string, any> }) {
  const [q, setQ] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const withActions = useMemo(() => actions.filter(a => a.topics.length > 0), [actions])
  const needle = q.trim().toLowerCase()
  const filtered = useMemo(
    () => needle ? withActions.filter(a => `${a.coder_name} ${a.employee_id || ''}`.toLowerCase().includes(needle)) : withActions,
    [withActions, needle])
  const { pageData, Paginator } = usePagination(filtered, 15)

  return (
    <>
      <div style={s.section}>Per-coder action list</div>
      <div style={s.sub}>
        Each coder's three weakest topics (2+ answers, below {TOPIC_GREEN}%), weakest coders first, with the questions they
        missed and what they chose. For trainers — this list is not shown to coders.
      </div>
      {withActions.length === 0
        ? <div style={{ fontSize: 12, color: '#9ca3af' }}>No coder has a topic below {TOPIC_GREEN}% with enough answers.</div>
        : (
          <>
            {withActions.length > NAME_SEARCH_AT && (
              <input style={{ ...inputStyle, maxWidth: 260, marginBottom: 8 }} placeholder="Find a coder…"
                value={q} onChange={e => setQ(e.target.value)} />
            )}
            <table style={s.table}>
              <thead>
                <tr><th style={s.th}>Coder</th><th style={s.th}>Overall</th><th style={s.th}>Weakest topics</th></tr>
              </thead>
              <tbody>
                {pageData.map(a => {
                  const k = `${a.employee_id || ''}|${a.coder_name}`
                  const isOpen = open === k
                  return (
                    <tr key={k}>
                      <td style={{ ...s.td, whiteSpace: 'nowrap' }}>
                        <button style={{ ...s.link, color: '#111' }} onClick={() => setOpen(isOpen ? null : k)}>
                          {isOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />} {a.coder_name}
                        </button>
                        {a.employee_id && <div style={s.muted}>{a.employee_id}</div>}
                      </td>
                      <td style={{ ...s.td, fontWeight: 800, color: topicRagColor(a.accuracy_pct) }}>
                        {a.accuracy_pct != null ? `${a.accuracy_pct}%` : 'NA'}<div style={s.muted}>{a.answers} answers</div>
                      </td>
                      <td style={s.td}>
                        {a.topics.map((t: any) => (
                          <div key={t.topic} style={{ marginBottom: isOpen ? 8 : 2 }}>
                            <span style={{ fontWeight: 700 }}>{t.topic}</span>{' '}
                            <span style={{ fontWeight: 800, color: topicRagColor(t.accuracy_pct) }}>{t.accuracy_pct}%</span>{' '}
                            <span style={s.muted}>({t.correct}/{t.total})</span>
                            {t.first_pct != null && (
                              <span style={{ ...s.muted, marginLeft: 6 }}>first paper {t.first_pct}% → latest {t.latest_pct}%</span>
                            )}
                            {isOpen && t.missed.map((m: any, i: number) => (
                              <div key={i} style={{ margin: '3px 0 0 12px', fontSize: 11 }}>
                                <div>{questions[m.ref]?.question_text}</div>
                                <div style={{ color: '#991b1b' }}>Chose: {m.chose}{m.times > 1 ? ` · missed ${m.times}×` : ''}</div>
                                <div style={{ color: '#166534' }}>Answer: {questions[m.ref]?.key_text}</div>
                              </div>
                            ))}
                          </div>
                        ))}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            <Paginator />
          </>
        )}
    </>
  )
}
