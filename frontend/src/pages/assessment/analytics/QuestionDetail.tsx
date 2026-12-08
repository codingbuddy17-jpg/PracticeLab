import { useState } from 'react'
import toast from 'react-hot-toast'
import { CheckCircle, XCircle, MinusCircle } from 'lucide-react'
import { changeAssessmentQuestion, QuestionPerson, QuestionSummaryRow } from '../../../api'
import { getPassphrase, rememberPassphrase, forgetPassphrase } from '../../../api/assessmentAuth'
import { errorMessage } from '../../../api/errors'
import { inputStyle } from './helpers'

/**
 * One question of one assessment, opened from the drill-down: who answered it
 * right, who answered it wrong and with what, who left it blank — and, for a
 * question that turns out to be wrong, the one place its key is corrected or
 * the question voided for everyone who sat it.
 *
 * Options are shown and chosen by TEXT: every coder saw them in a different
 * order, so a letter means nothing outside one paper.
 */

const trainerName = () => localStorage.getItem('trainer_name')?.trim() || 'Trainer'

export const VOIDED_BADGE = { fontSize: 10, fontWeight: 800, color: '#6b7280', background: '#f3f4f6',
                              borderRadius: 20, padding: '2px 8px' } as const
export const REKEY_BADGE = { fontSize: 10, fontWeight: 800, color: '#7c3aed', background: '#ede9fe',
                             borderRadius: 20, padding: '2px 8px' } as const

function People({ title, icon, people, colour, choice }: {
  title: string; icon: any; people: QuestionPerson[]; colour: string; choice?: boolean
}) {
  return (
    <div style={{ flex: 1, minWidth: 200 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 700, color: colour, marginBottom: 6 }}>
        {icon} {title} ({people.length})
      </div>
      {people.length === 0
        ? <div style={{ fontSize: 12, color: '#9ca3af' }}>No one</div>
        : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 3, maxHeight: 220, overflowY: 'auto' }}>
            {people.map(p => (
              <div key={p.session_id} style={{ fontSize: 12, color: '#374151' }}>
                <strong>{p.coder_name}</strong>
                {p.employee_id && <span style={{ color: '#9ca3af' }}> · {p.employee_id}</span>}
                {choice && <div style={{ fontSize: 11, color: '#9a3412', paddingLeft: 8 }}>chose: {p.chose}</div>}
                {p.corrected && <span style={{ ...REKEY_BADGE, marginLeft: 6 }}>CORRECTED</span>}
              </div>
            ))}
          </div>
        )}
    </div>
  )
}

export function QuestionDetail({ assessmentId, q, onChanged }: {
  assessmentId: number; q: QuestionSummaryRow; onChanged: () => void
}) {
  const [mode, setMode] = useState<'' | 'rekey' | 'void' | 'unvoid'>('')
  const [newKey, setNewKey] = useState('')
  const [reason, setReason] = useState('')
  const [bank, setBank] = useState(false)
  const [saving, setSaving] = useState(false)
  // Viewing is open; CHANGING a question moves scores, so it needs the
  // passphrase — asked here only when this tab has not already proved it.
  const [pass, setPass] = useState('')
  // Each list scrolls inside a fixed height, so the page never grows with the
  // batch; past a handful of names, a search finds one person across all three.
  const [who, setWho] = useState('')
  const everyone = q.correct_by.length + q.wrong_by.length + q.skipped_by.length
  const match = (p: QuestionPerson) => !who.trim() ||
    `${p.coder_name} ${p.employee_id || ''}`.toLowerCase().includes(who.trim().toLowerCase())

  async function apply() {
    if (!mode) return
    if (reason.trim().length < 5) { toast.error('Enter a reason before changing the question.'); return }
    if (mode === 'rekey' && !newKey) { toast.error('Choose the correct answer.'); return }
    const what = mode === 'rekey'
      ? `Change the correct answer to "${newKey}"`
      : mode === 'void' ? 'Void this question so it counts for no one' : 'Restore this question so it counts again'
    if (!window.confirm(`${what} on every paper of this assessment?\n\nSubmitted papers are re-graded now, and the change is recorded in the audit log with your name.`)) return
    const passphrase = getPassphrase() || pass.trim()
    if (!passphrase) { toast.error('Enter the trainer passphrase.'); return }
    setSaving(true)
    try {
      const out = await changeAssessmentQuestion(assessmentId, q.question_id, {
        action: mode, reason: reason.trim(), trainer_name: trainerName(),
        correct_text: mode === 'rekey' ? newKey : undefined, update_bank: bank,
      }, passphrase)
      if (pass.trim()) rememberPassphrase(pass.trim())
      setPass('')
      toast.success(`${out.scores_changed} score${out.scores_changed === 1 ? '' : 's'} changed` +
        (out.pass_fail_changed ? `, ${out.pass_fail_changed} pass/fail result${out.pass_fail_changed === 1 ? '' : 's'} changed` : ''))
      if (out.bank) toast(out.bank)
      setMode(''); setReason(''); setNewKey(''); setBank(false)
      onChanged()
    } catch (e: any) {
      if (e?.response?.status === 403) forgetPassphrase()
      toast.error(errorMessage(e, 'Could not change the question'))
    } finally { setSaving(false) }
  }

  const ready = !!mode && reason.trim().length >= 5 && (mode !== 'rekey' || !!newKey) && !saving
    && (!!getPassphrase() || !!pass.trim())
  const choice = (m: typeof mode, label: string) => (
    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 600, color: '#374151', cursor: 'pointer' }}>
      <input type="radio" checked={mode === m} onChange={() => setMode(m)} /> {label}
    </label>
  )

  return (
    <div style={{ padding: '14px 16px', background: '#fafafa', borderTop: '1px solid #f3f4f6' }}>
      <div style={{ fontSize: 12, color: '#374151', marginBottom: 10 }}>
        Correct answer: <strong style={{ color: '#15803d' }}>{q.correct_text || '—'}</strong>
        {q.voided && <span style={{ ...VOIDED_BADGE, marginLeft: 8 }}>VOIDED · NOT SCORED</span>}
      </div>

      {/* A voided question is not tallied, so its counts would all read 0 — as if nobody answered. */}
      {q.options.length > 0 && !q.voided && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginBottom: 14 }}>
          {q.options.map(o => {
            const pct = q.total ? Math.round(o.count / q.total * 100) : 0
            return (
              <div key={o.text} style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12 }}>
                <div style={{ width: 120, height: 6, background: '#e5e7eb', borderRadius: 3, flexShrink: 0 }}>
                  <div style={{ width: `${pct}%`, height: '100%', borderRadius: 3, background: o.is_key ? '#16a34a' : '#f97316' }} />
                </div>
                <span style={{ width: 70, flexShrink: 0, color: '#6b7280' }}>{o.count} ({pct}%)</span>
                <span style={{ color: o.is_key ? '#15803d' : '#374151', fontWeight: o.is_key ? 700 : 400 }}>{o.text}</span>
              </div>
            )
          })}
        </div>
      )}

      {!q.voided && everyone > 12 && (
        <input value={who} onChange={e => setWho(e.target.value)} placeholder={`Find a coder among ${everyone}`}
          style={{ ...inputStyle, width: 260, marginBottom: 10 }} />
      )}
      {!q.voided && (
        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginBottom: 14 }}>
          <People title="Answered correctly" icon={<CheckCircle size={13} />} people={q.correct_by.filter(match)} colour="#15803d" />
          <People title="Answered wrong" icon={<XCircle size={13} />} people={q.wrong_by.filter(match)} colour="#dc2626" choice />
          <People title="Not answered" icon={<MinusCircle size={13} />} people={q.skipped_by.filter(match)} colour="#6b7280" />
        </div>
      )}

      {q.rekey_history.length > 0 && (
        <div style={{ fontSize: 11, color: '#6b21a8', marginBottom: 12 }}>
          {q.rekey_history.map((h, i) => (
            <div key={i}>Key changed from "{h.from}" to "{h.to}" by {h.by} on {new Date(h.at).toLocaleDateString()}: {h.reason}</div>
          ))}
        </div>
      )}

      <div style={{ borderTop: '1px dashed #e5e7eb', paddingTop: 12 }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: '#374151', marginBottom: 8 }}>Is this question wrong?</div>
        <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', marginBottom: 8 }}>
          {!q.voided && choice('rekey', 'Correct the answer key')}
          {!q.voided && choice('void', 'Void the question')}
          {q.voided && choice('unvoid', 'Restore the question')}
        </div>
        {mode === 'rekey' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginBottom: 8, paddingLeft: 4 }}>
            {q.options.filter(o => !o.is_key).map(o => (
              <label key={o.text} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, cursor: 'pointer' }}>
                <input type="radio" checked={newKey === o.text} onChange={() => setNewKey(o.text)} /> {o.text}
              </label>
            ))}
          </div>
        )}
        {mode && (
          <>
            <textarea value={reason} onChange={e => setReason(e.target.value)} rows={2}
              placeholder={mode === 'void' ? 'e.g. Two options are defensible under OCG I.C.9.a.3' : 'e.g. Key was wrong per OCG Section II.C'}
              style={{ ...inputStyle, width: '100%', fontFamily: 'inherit', resize: 'vertical', boxSizing: 'border-box' }} />
            {!getPassphrase() && (
              <input type="password" autoComplete="current-password" value={pass} onChange={e => setPass(e.target.value)}
                placeholder="Trainer passphrase (required to change scores)"
                style={{ ...inputStyle, width: 300, marginTop: 8 }} />
            )}
            <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginTop: 8, flexWrap: 'wrap' }}>
              {mode !== 'unvoid' && (
                <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, color: '#374151' }}>
                  <input type="checkbox" checked={bank} onChange={e => setBank(e.target.checked)} />
                  {mode === 'rekey' ? 'Also correct it in the question bank' : 'Also retire it in the question bank'}
                </label>
              )}
              <button disabled={!ready} onClick={apply}
                style={{ padding: '7px 14px', borderRadius: 8, border: 'none', fontSize: 12, fontWeight: 700,
                         background: ready ? '#7c3aed' : '#e5e7eb', color: ready ? '#fff' : '#9ca3af',
                         cursor: ready ? 'pointer' : 'not-allowed' }}>
                {saving ? 'Saving…' : 'Apply to every paper'}
              </button>
              <span style={{ fontSize: 11, color: '#9ca3af' }}>
                {mode === 'void'
                  ? 'Leaves every score and total; answers are kept so it can be restored.'
                  : 'Submitted papers are re-graded now; anyone still sitting is graded on the new key.'}
              </span>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
