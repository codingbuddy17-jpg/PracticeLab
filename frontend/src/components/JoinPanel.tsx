import { useCallback, useEffect, useState } from 'react'
import { Copy, Link2, RefreshCw, X } from 'lucide-react'
import toast from 'react-hot-toast'
import { closeJoining, getJoinStatus, JoinModule, JoinStatus, openJoining } from '../api/joinApi'

/**
 * The trainer's switch for the join link on one batch. An add-on: codes are
 * issued and work exactly as before, and handing them out by hand is the
 * fallback whenever the link has trouble.
 */
export function JoinPanel({ module, batchId, trainer, batchOpen = true, reloadKey }: {
  module: JoinModule; batchId: number; trainer: string; batchOpen?: boolean; reloadKey?: unknown
}) {
  const [st, setSt] = useState<JoinStatus | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    getJoinStatus(module, batchId).then(setSt).catch(() => {})
  }, [module, batchId])
  useEffect(() => { load() }, [load, reloadKey])
  // While open, the counts are the point: people are joining as the trainer watches.
  useEffect(() => {
    if (!st?.open) return
    const t = setInterval(load, 20000)
    return () => clearInterval(t)
  }, [st?.open, load])

  async function act(kind: 'open' | 'renew' | 'close') {
    if (kind === 'renew' && !window.confirm('Issue a new link and PIN? The current link and PIN stop working at once.')) return
    if (kind === 'close' && !window.confirm('Close joining? The link and PIN stop working; access codes are unaffected.')) return
    setBusy(true)
    try {
      setSt(kind === 'close' ? await closeJoining(module, batchId, trainer) : await openJoining(module, batchId, trainer))
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'Could not change joining')
    } finally { setBusy(false) }
  }

  if (!st) return null
  const link = st.link_code ? `${window.location.origin}/join/${st.link_code}` : ''
  const btn = { display: 'inline-flex', alignItems: 'center', gap: 5, padding: '5px 11px', borderRadius: 7,
                fontSize: 12, fontWeight: 700, cursor: 'pointer', border: '1px solid #e5e7eb', background: '#fff' }
  const stat = (n: number, label: string, colour = '#374151') => (
    <span style={{ fontSize: 12, color: '#6b7280' }}><strong style={{ color: colour }}>{n}</strong> {label}</span>
  )

  return (
    <div style={{ border: '1px solid #e0e7ff', background: st.open ? '#f5f7ff' : '#fafafa', borderRadius: 10,
                  padding: '10px 14px', margin: '10px 0' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
        <Link2 size={14} color="#4f46e5" />
        <span style={{ fontWeight: 700, fontSize: 13, color: '#374151' }}>Join link</span>
        {!st.open && (
          <>
            <span style={{ fontSize: 12, color: '#9ca3af' }}>
              Off. People with an employee ID can fetch their own code with a PIN; codes themselves do not change.
            </span>
            <button style={{ ...btn, color: '#4f46e5', marginLeft: 'auto', opacity: batchOpen ? 1 : 0.5,
                             cursor: batchOpen ? 'pointer' : 'not-allowed' }}
              disabled={busy || !batchOpen} title={batchOpen ? undefined : 'Reopen the batch first'}
              onClick={() => act('open')}>
              Open joining
            </button>
          </>
        )}
        {st.open && (
          <>
            <code style={{ fontSize: 12, background: '#fff', border: '1px solid #e0e7ff', borderRadius: 6, padding: '3px 8px', color: '#4338ca' }}>{link}</code>
            <button style={{ ...btn, padding: '3px 8px', color: '#6b7280' }} title="Copy link"
              onClick={() => { navigator.clipboard?.writeText(link); toast.success('Link copied') }}>
              <Copy size={12} />
            </button>
            <span style={{ fontSize: 12, color: '#6b7280' }}>PIN</span>
            <span style={{ fontSize: 18, fontWeight: 800, letterSpacing: 3, fontFamily: 'monospace', color: '#111' }}>{st.pin}</span>
            <span style={{ fontSize: 11, color: '#9ca3af' }}>
              closes {st.expires_at ? new Date(st.expires_at).toLocaleString() : ''}
            </span>
            <span style={{ marginLeft: 'auto', display: 'inline-flex', gap: 6 }}>
              <button style={{ ...btn, color: '#4f46e5' }} disabled={busy} onClick={() => act('renew')}>
                <RefreshCw size={12} /> New PIN
              </button>
              <button style={{ ...btn, color: '#dc2626' }} disabled={busy} onClick={() => act('close')}>
                <X size={12} /> Close joining
              </button>
            </span>
          </>
        )}
      </div>
      {(st.open || st.joined > 0 || st.refused > 0) && (
        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginTop: 8 }}>
          {stat(st.joined, `of ${st.with_employee_id} joined`, '#059669')}
          {stat(st.not_joined, 'not yet')}
          {st.without_employee_id > 0 && stat(st.without_employee_id, 'have no employee ID — give them their code', '#b45309')}
          {st.refused > 0 && stat(st.refused, 'refused attempts', '#dc2626')}
          {st.flagged > 0 && stat(st.flagged, 'joined again from another browser — check the activity list', '#dc2626')}
        </div>
      )}
    </div>
  )
}
