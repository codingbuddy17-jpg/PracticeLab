import { AlertTriangle } from 'lucide-react'
import type { AnswerKeyImpact } from '../api'

/**
 * What saving a changed answer key will rewrite, shown BEFORE saving.
 *
 * Shared by the IP/OP key editor and the E/M key screen, because both now
 * re-grade the work already scored on the key (E/M from CR-013-Dec) and a
 * trainer should read the same warning in both places.
 */
export function KeyImpactNotice({ impact, regradeClosed, onRegradeClosed }: {
  impact: AnswerKeyImpact | null
  regradeClosed: boolean
  onRegradeClosed: (v: boolean) => void
}) {
  if (!impact || impact.total_results === 0) return null
  return (
    <div style={{
      background: impact.blocked ? '#fef2f2' : '#fffbeb',
      border: `1px solid ${impact.blocked ? '#fecaca' : '#fde68a'}`,
      borderRadius: 8, padding: '10px 12px', marginBottom: 14, fontSize: 12.5,
      color: impact.blocked ? '#991b1b' : '#92400e',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 700, marginBottom: 4 }}>
        <AlertTriangle size={14} /> This key has already graded work
      </div>
      <div>
        <strong>{impact.total_results}</strong> result(s) across{' '}
        <strong>{impact.batches.length}</strong> batch(es),{' '}
        <strong>{impact.coders_affected}</strong> coder(s). Saving re-grades them
        and the new scores flow straight into reports and analytics.
      </div>
      {impact.drg_decisions_preserved > 0 && (
        <div style={{ marginTop: 4 }}>
          {impact.drg_decisions_preserved} trainer DRG decision(s) will be preserved.
        </div>
      )}
      {impact.released_to_coders > 0 && (
        <div style={{ marginTop: 4 }}>
          ⚠️ {impact.released_to_coders} result(s) were already visible to coders — their score may change.
        </div>
      )}
      {impact.closed_batches > 0 && (
        <label style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 8, cursor: 'pointer', fontWeight: 600 }}>
          <input type="checkbox" checked={regradeClosed} onChange={e => onRegradeClosed(e.target.checked)} />
          Also re-grade {impact.closed_batches} closed batch(es) — rewrites closed history
        </label>
      )}
    </div>
  )
}
