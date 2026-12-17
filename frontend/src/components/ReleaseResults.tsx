import { useState } from 'react'
import toast from 'react-hot-toast'
import { CheckCircle, Send } from 'lucide-react'

/**
 * Release results after the event, or withdraw them — one control for the
 * three modules. Always available once anyone has submitted: people who are
 * absent must not hold back everyone else, and whoever submits later sees
 * their results on submitting.
 */
export interface ReleaseState {
  /** Results shown on submit, chosen when the codes or paper were made. */
  on_submit: boolean
  released_at: string | null
  released_by: string | null
  submitted: number
  not_submitted: number
}

const btn = {
  display: 'inline-flex', alignItems: 'center', gap: 5, padding: '6px 11px', borderRadius: 8,
  background: '#fff', fontSize: 12, fontWeight: 600, cursor: 'pointer',
} as const

export function ReleaseResults({ state, people, sees, onRelease, onWithdraw }: {
  state: ReleaseState
  /** "coder" or "auditor", for the wording. */
  people: string
  /** What each person sees, for the confirmation: "their score and …". */
  sees: string
  onRelease: () => Promise<unknown>
  onWithdraw: () => Promise<unknown>
}) {
  const [busy, setBusy] = useState(false)

  async function run(fn: () => Promise<unknown>, ok: string, fail: string) {
    setBusy(true)
    try { await fn(); toast.success(ok) }
    catch { toast.error(fail) }
    finally { setBusy(false) }
  }

  function release() {
    const head = state.not_submitted > 0
      ? `Release results to the ${state.submitted} who ${state.submitted === 1 ? 'has' : 'have'} submitted?\n\n` +
        `${state.not_submitted} ${state.not_submitted === 1 ? 'has' : 'have'} not submitted yet. ` +
        'They will see theirs when they submit — and anyone who has seen their results can share them with someone still to submit.'
      : `Release results to all ${state.submitted}?`
    if (!window.confirm(`${head}\n\nEach ${people} sees ${sees}. Withdraw hides them again.`)) return
    run(onRelease, 'Results released', 'Could not release results')
  }

  function withdraw() {
    if (!window.confirm(`Withdraw results? Every ${people} stops seeing them at once.`)) return
    run(onWithdraw, 'Results withdrawn', 'Could not withdraw results')
  }

  if (state.released_at || state.on_submit) {
    return (
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
        <span title={state.released_at ? `Released by ${state.released_by || 'Trainer'}`
                                       : 'Released on submit, set when the codes were made'}
          style={{ ...btn, cursor: 'default', background: '#ecfdf5', border: '1px solid #86efac',
                   color: '#047857', fontWeight: 700 }}>
          <CheckCircle size={13} />
          {state.released_at
            ? `Released ${new Date(state.released_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}`
            : 'Released on submit'}
        </span>
        <button style={{ ...btn, color: '#b91c1c', border: '1px solid #fca5a5' }}
          onClick={withdraw} disabled={busy}>Withdraw</button>
      </span>
    )
  }
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      <button style={{ ...btn, color: '#7c3aed', border: '1px solid #c4b5fd',
                       opacity: busy || state.submitted === 0 ? 0.55 : 1 }}
        onClick={release} disabled={busy || state.submitted === 0}
        title={state.submitted === 0 ? 'Nobody has submitted yet' : `Each ${people} sees ${sees}`}>
        <Send size={13} /> Release results
      </button>
      <span style={{ fontSize: 11, color: '#6b7280', whiteSpace: 'nowrap' }}>
        {state.submitted} submitted · {state.not_submitted} not yet
      </span>
    </span>
  )
}
