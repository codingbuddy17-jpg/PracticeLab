import { useCallback, useEffect, useState } from 'react'
import { History } from 'lucide-react'
import api from '../api/client'

/**
 * Everything done to a batch's access: devices released, codes reissued,
 * people added late, and joins through the link (including refused ones).
 * Newest first, paged from the server and scrolling inside its own height,
 * because on a batch of hundreds this list is long.
 */
export interface SessionEventRow {
  id: number; action: string; actor: string | null; person: string | null
  emp_id: string | null; details: string | null; at: string | null
}

const LABEL: Record<string, { text: string; colour: string }> = {
  release: { text: 'Device released', colour: '#c2410c' },
  reissue: { text: 'New code', colour: '#4f46e5' },
  reactivate: { text: 'Reactivated', colour: '#0d9488' },
  add: { text: 'Added late', colour: '#059669' },
  join: { text: 'Joined via link', colour: '#0369a1' },
  'join-again': { text: 'Joined again', colour: '#b45309' },
  'join-refused': { text: 'Join refused', colour: '#dc2626' },
  'join-open': { text: 'Joining opened', colour: '#6b7280' },
  'join-close': { text: 'Joining closed', colour: '#6b7280' },
  'delete-sessions': { text: 'Codes deleted', colour: '#dc2626' },
  drg_decision: { text: 'DRG decision', colour: '#7c3aed' },
  rescore: { text: 'Re-scored', colour: '#0f766e' },
  'results-release': { text: 'Results released', colour: '#047857' },
  'results-withdraw': { text: 'Results withdrawn', colour: '#b91c1c' },
}

const PAGE = 20

export function SessionActivity({ url, reloadKey }: { url: string; reloadKey?: unknown }) {
  const [open, setOpen] = useState(false)
  const [rows, setRows] = useState<SessionEventRow[]>([])
  const [total, setTotal] = useState(0)

  const load = useCallback(async (offset: number) => {
    const { data } = await api.get(url, { params: { limit: PAGE, offset } })
    setTotal(data.total)
    setRows(prev => offset === 0 ? data.events : [...prev, ...data.events])
  }, [url])

  // The count is shown closed, so it loads once; the rows load when opened.
  useEffect(() => { load(0).catch(() => {}) }, [load, reloadKey])

  if (total === 0) return null
  return (
    <div style={{ marginTop: 10 }}>
      <button onClick={() => setOpen(o => !o)}
        style={{ display: 'inline-flex', alignItems: 'center', gap: 5, background: 'none', border: 'none',
                 cursor: 'pointer', color: '#6b7280', fontSize: 12, fontWeight: 600, padding: 0 }}>
        <History size={13} /> {open ? 'Hide' : 'Show'} access activity ({total})
      </button>
      {open && (
        <div style={{ marginTop: 8, maxHeight: 280, overflowY: 'auto', border: '1px solid #f3f4f6', borderRadius: 8 }}>
          {rows.map(r => {
            const l = LABEL[r.action] || { text: r.action, colour: '#374151' }
            return (
              <div key={r.id} style={{ display: 'flex', gap: 10, alignItems: 'baseline', padding: '6px 10px',
                                       borderBottom: '1px solid #f9fafb', fontSize: 12 }}>
                <span style={{ width: 150, flexShrink: 0, color: '#9ca3af', whiteSpace: 'nowrap' }}>
                  {r.at ? new Date(r.at).toLocaleString() : ''}
                </span>
                <span style={{ width: 110, flexShrink: 0, fontWeight: 700, color: l.colour }}>{l.text}</span>
                <span style={{ flex: 1, minWidth: 0, color: '#374151' }}>
                  <strong>{r.person || '—'}</strong>{r.emp_id ? ` · ${r.emp_id}` : ''}
                  {r.details && <span style={{ color: '#6b7280' }}> — {r.details}</span>}
                </span>
                <span style={{ flexShrink: 0, color: '#9ca3af' }}>{r.actor}</span>
              </div>
            )
          })}
          {rows.length < total && (
            <button onClick={() => load(rows.length)}
              style={{ width: '100%', padding: 8, background: '#f9fafb', border: 'none', cursor: 'pointer',
                       fontSize: 12, color: '#4f46e5', fontWeight: 600 }}>
              Show more ({total - rows.length} older)
            </button>
          )}
        </div>
      )}
    </div>
  )
}
