import { AlertTriangle, CheckCircle, Circle, Flag } from 'lucide-react'
import { REVIEW_STATUS } from '../theme'

/**
 * The pieces every working session is built from — the coder's PracticeLab
 * session and the auditor's audit session.
 *
 * Both screens have the same shape (a chart list with progress, the work,
 * a check before submitting, a submitted card) and were built as two copies
 * that drifted: different status icons for the same state, "Edit" on one and
 * "Open" on the other, a saved-and-exit card on one only. One copy here.
 *
 * What stays per module, deliberately: each module's own accent and button
 * colours (the user's choice, 2026-11-19), the work area itself (coding from
 * blank against correcting a claim), and the submit rule — an auditor must
 * give every section a verdict, because "no changes" is itself the finding
 * being scored, while a coder may submit with charts left after a confirm.
 */

export type ChartProgress = 'complete' | 'partial' | 'empty'

/** One icon per state, the same on both screens and in both places on each. */
export function ProgressIcon({ state, size = 14 }: { state: ChartProgress; size?: number }) {
  if (state === 'complete') return <CheckCircle size={size} color={REVIEW_STATUS.correct.color} />
  if (state === 'partial') return <AlertTriangle size={size} color="#d97706" />
  return <Circle size={size} color="#d1d5db" />
}

/** "x of y done" with a bar. `extra` sits on the right (findings, percent). */
export function SessionProgress({ done, total, noun, extra, accent }: {
  done: number; total: number; noun: string; extra?: string; accent: string
}) {
  const pct = total ? Math.round((done / total) * 100) : 0
  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: '#6b7280', marginBottom: 4 }}>
        <span>{done} of {total} {noun}</span>
        <span style={{ fontWeight: 700, color: pct === 100 ? REVIEW_STATUS.correct.color : '#374151' }}>{extra ?? `${pct}%`}</span>
      </div>
      <div style={{ height: 5, background: '#e5e7eb', borderRadius: 3, overflow: 'hidden' }}>
        <div style={{ width: `${pct}%`, height: '100%', borderRadius: 3, transition: 'width 0.3s',
                      background: pct === 100 ? REVIEW_STATUS.correct.color : accent }} />
      </div>
    </div>
  )
}

/** A chart in the left-hand list. */
export function ChartListItem({ state, number, sub, count, flagged, active, accent, onClick }: {
  state: ChartProgress; number: string; sub?: string | null; count?: number
  flagged?: boolean; active: boolean; accent: string; onClick: () => void
}) {
  return (
    <button onClick={onClick} style={{
      display: 'block', width: '100%', padding: '9px 12px', border: 'none', cursor: 'pointer',
      textAlign: 'left', borderRadius: 0, background: active ? '#fff' : 'transparent',
      borderLeft: `3px solid ${active ? accent : 'transparent'}`,
      boxShadow: active ? '0 1px 4px rgba(0,0,0,0.06)' : 'none',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        <ProgressIcon state={state} size={13} />
        <span style={{ fontWeight: active ? 700 : 600, fontSize: 13, flex: 1 }}>{number}</span>
        {flagged && <Flag size={12} color="#d97706" />}
        {!!count && <span style={{ fontSize: 11, color: '#9ca3af' }}>{count}</span>}
      </div>
      {sub && (
        <div style={{ fontSize: 11, color: '#6b7280', marginTop: 2, paddingLeft: 19,
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{sub}</div>
      )}
    </button>
  )
}

/** The chart's flag control. Optional on both modules and never scored. */
export function FlagButton({ flagged, onToggle }: { flagged: boolean; onToggle: () => void }) {
  return (
    <button onClick={onToggle} title="Mark this chart to come back to — not scored"
      style={{ flexShrink: 0, display: 'flex', alignItems: 'center', gap: 6, padding: '7px 12px', borderRadius: 8,
               border: `1.5px solid ${flagged ? '#f59e0b' : '#d1d5db'}`, background: flagged ? '#fef9c3' : '#fff',
               cursor: 'pointer', fontSize: 13, fontWeight: 600, color: flagged ? '#b45309' : '#6b7280', whiteSpace: 'nowrap' }}>
      <Flag size={14} /> {flagged ? 'Flagged' : 'Flag'}
    </button>
  )
}

/** One chart on the "Review before submit" list. */
export function PreSubmitRow({ state, number, detail, badges, problem, accent, onOpen }: {
  state: ChartProgress; number: string; detail?: string | null; badges?: any
  problem?: string | null; accent: string; onOpen: () => void
}) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '12px 16px', borderRadius: 10,
                  background: problem ? '#fffafa' : '#fff', border: `1px solid ${problem ? '#fecaca' : '#e5e7eb'}` }}>
      <ProgressIcon state={state} size={16} />
      <span style={{ fontWeight: 700, fontSize: 14 }}>{number}</span>
      <span style={{ fontSize: 13, color: '#6b7280', flex: 1 }}>{detail}</span>
      {badges}
      {problem && <span style={{ fontSize: 11.5, color: '#dc2626', fontWeight: 600, maxWidth: 260, textAlign: 'right' }}>{problem}</span>}
      <button onClick={onOpen} style={{ fontSize: 12, fontWeight: 600, color: accent, background: 'none', border: 'none', cursor: 'pointer' }}>Open</button>
    </div>
  )
}

const card = { background: '#fff', borderRadius: 16, padding: 28, display: 'flex', flexDirection: 'column' as const,
               alignItems: 'center', boxShadow: '0 4px 20px rgba(0,0,0,0.08)' }
const center = { display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '100vh',
                 fontFamily: 'system-ui, sans-serif', background: '#f9fafb' }

/** Shown after "Save & exit": nothing is submitted, here is how to come back. */
export function SavedExitCard({ token, what, accent, onBack }: {
  token: string; what: string; accent: string; onBack: () => void
}) {
  return (
    <div style={center}>
      <div style={{ ...card, maxWidth: 480, textAlign: 'center', gap: 14 }}>
        <CheckCircle size={34} color={REVIEW_STATUS.correct.color} />
        <div style={{ fontWeight: 700, fontSize: 17 }}>Your work is saved</div>
        <div style={{ fontSize: 13, color: '#6b7280', lineHeight: 1.6 }}>
          Nothing has been submitted yet. Open the same link again to carry on from
          where you stopped — every {what} will still be there.
        </div>
        <div style={{ background: '#f8fafc', border: '1px solid #e5e7eb', borderRadius: 8, padding: '10px 14px' }}>
          <div style={{ fontSize: 11, color: '#9ca3af', marginBottom: 3 }}>Your access code</div>
          <div style={{ fontFamily: 'monospace', fontSize: 15, fontWeight: 700, color: '#111' }}>{token}</div>
        </div>
        <button onClick={onBack} style={{ padding: '9px 18px', borderRadius: 8, border: '1px solid #e5e7eb',
          background: '#fff', color: accent, fontWeight: 700, fontSize: 13, cursor: 'pointer' }}>
          Back to my charts
        </button>
      </div>
    </div>
  )
}

/** The moment after submitting, results or not. `children` carries results. */
export function SubmittedCard({ title, name, withheld, maxWidth = 480, children }: {
  title: string; name: string; withheld: boolean; maxWidth?: number; children?: any
}) {
  return (
    <div style={center}>
      <div style={{ ...card, maxWidth, width: '100%', gap: 16 }}>
        <CheckCircle size={38} color={REVIEW_STATUS.correct.color} />
        <div style={{ fontWeight: 800, fontSize: 20 }}>{title}</div>
        <div style={{ fontSize: 13, color: '#6b7280' }}>Thank you, {name}.</div>
        {withheld ? (
          <div style={{ fontSize: 13, color: '#6b7280', textAlign: 'center', lineHeight: 1.6 }}>
            Your trainer will review your work and share your results.
          </div>
        ) : children}
        <div style={{ fontSize: 12, color: '#9ca3af' }}>You may now close this window.</div>
      </div>
    </div>
  )
}
