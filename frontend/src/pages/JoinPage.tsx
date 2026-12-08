import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { AlertCircle, ArrowRight, Copy, KeyRound } from 'lucide-react'
import toast from 'react-hot-toast'
import { getJoinInfo, joinWithPin, JoinModule } from '../api/joinApi'
import { entryStyles } from './PracticeEntry'

/**
 * The join link: employee ID + the PIN said in the room shows a person THEIR
 * OWN access code. It never makes or changes one, so the code a trainer hands
 * out by hand is the same code, and still works if this page does not.
 */
const MODULE_LABEL: Record<JoinModule, string> = {
  practicelab: 'PracticeLab', auditor: 'Audit', assessment: 'Assessment',
}
const CODE_PAGE: Record<JoinModule, string> = {
  practicelab: '/practice', auditor: '/practice', assessment: '/take-assessment',
}
const s: Record<string, React.CSSProperties> = {
  ...entryStyles,
  label: { fontSize: 12, fontWeight: 700, color: '#374151', alignSelf: 'flex-start', marginBottom: -10 },
  code: { fontSize: 26, fontWeight: 800, fontFamily: 'monospace', letterSpacing: 2, color: '#059669',
          background: '#ecfdf5', border: '2px dashed #6ee7b7', borderRadius: 12, padding: '12px 20px' },
}

export function JoinPage() {
  const { code = '' } = useParams()
  const navigate = useNavigate()
  const [info, setInfo] = useState<{ module: JoinModule; batch_name: string; open: boolean } | null>(null)
  const [missing, setMissing] = useState(false)
  const [emp, setEmp] = useState('')
  const [pin, setPin] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [found, setFound] = useState<{ name: string; token: string; path: string } | null>(null)

  useEffect(() => {
    getJoinInfo(code).then(setInfo).catch(() => setMissing(true))
  }, [code])

  async function submit() {
    if (!emp.trim() || !pin.trim()) return
    setBusy(true); setError('')
    try {
      setFound(await joinWithPin(code, emp.trim(), pin.trim()))
    } catch (e: any) {
      setError(e?.response?.data?.detail || 'Could not look up your code. Use the code your trainer gave you.')
    } finally { setBusy(false) }
  }

  const fallback = info ? CODE_PAGE[info.module] : '/practice'
  return (
    <div style={s.page}>
      <div style={s.blob1} />
      <div style={s.blob2} />
      <div style={s.card}>
        <div style={s.iconWrap}><KeyRound size={30} color="#059669" /></div>
        <div style={s.title}>{info ? `Join ${MODULE_LABEL[info.module]}` : 'Join'}</div>
        {info && <div style={s.sub}><strong>{info.batch_name}</strong></div>}

        {missing && (
          <div style={s.errorBox}><AlertCircle size={14} /><span>This join link is not valid. Use the access code your trainer gave you.</span></div>
        )}
        {info && !info.open && !found && (
          <div style={s.errorBox}><AlertCircle size={14} /><span>Joining is closed for this batch. Use the access code your trainer gave you.</span></div>
        )}

        {info?.open && !found && (
          <>
            <div style={s.label}>Employee ID</div>
            <input style={s.input} value={emp} autoFocus autoComplete="off"
              onChange={e => { setEmp(e.target.value); setError('') }} />
            <div style={s.label}>PIN from your trainer</div>
            <input style={s.input} value={pin} inputMode="numeric" autoComplete="off" maxLength={12}
              onChange={e => { setPin(e.target.value.replace(/\s/g, '')); setError('') }}
              onKeyDown={e => e.key === 'Enter' && submit()} />
            {error && <div style={s.errorBox}><AlertCircle size={14} color="#dc2626" /><span>{error}</span></div>}
            <button style={{ ...s.btn, opacity: busy || !emp.trim() || !pin.trim() ? 0.65 : 1 }}
              disabled={busy || !emp.trim() || !pin.trim()} onClick={submit}>
              {busy ? 'Checking…' : <><ArrowRight size={15} /> Show my code</>}
            </button>
            <div style={s.note}>No employee ID? Use the access code your trainer gives you.</div>
          </>
        )}

        {found && (
          <>
            <div style={s.sub}>{found.name}, your access code is</div>
            <div style={s.code}>{found.token}</div>
            <button style={{ ...s.btn, background: '#fff', color: '#059669', border: '1px solid #a7f3d0' }}
              onClick={() => { navigator.clipboard?.writeText(found.token); toast.success('Code copied') }}>
              <Copy size={14} /> Copy code
            </button>
            <button style={s.btn} onClick={() => navigate(found.path)}>
              <ArrowRight size={15} /> Open my session
            </button>
            <div style={s.note}>
              Keep this code. If this link is closed later, enter it at {window.location.origin}{fallback}.
            </div>
          </>
        )}
      </div>
    </div>
  )
}
