import { useState } from 'react'
import { UserPlus } from 'lucide-react'

/**
 * One person missed when the batch was set up: a name, an employee ID, Add.
 * The screen that uses it decides what "add" does (an auditor joins the
 * current cycle; an assessment candidate gets a paper) and reports the code.
 */
export function AddLatePerson({ what, onAdd, disabled, disabledReason }: {
  what: string
  onAdd: (name: string, empId: string) => Promise<boolean>
  disabled?: boolean
  disabledReason?: string
}) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [emp, setEmp] = useState('')
  const [busy, setBusy] = useState(false)
  const input = { padding: '6px 10px', border: '1px solid #e5e7eb', borderRadius: 7, fontSize: 12 }

  if (!open) {
    return (
      <button onClick={() => setOpen(true)} disabled={disabled} title={disabled ? disabledReason : undefined}
        style={{ display: 'inline-flex', alignItems: 'center', gap: 5, background: 'none', border: '1px solid #e5e7eb',
                 borderRadius: 7, padding: '4px 10px', fontSize: 12, fontWeight: 600, color: '#4f46e5',
                 cursor: disabled ? 'not-allowed' : 'pointer', opacity: disabled ? 0.5 : 1 }}>
        <UserPlus size={13} /> Add {what}
      </button>
    )
  }
  async function submit() {
    if (!name.trim()) return
    setBusy(true)
    try {
      if (await onAdd(name.trim(), emp.trim())) { setName(''); setEmp(''); setOpen(false) }
    } finally { setBusy(false) }
  }
  return (
    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      <input autoFocus value={name} onChange={e => setName(e.target.value)} placeholder="Name" style={{ ...input, width: 150 }} />
      <input value={emp} onChange={e => setEmp(e.target.value)} placeholder="Employee ID"
        onKeyDown={e => { if (e.key === 'Enter') submit() }} style={{ ...input, width: 110 }} />
      <button onClick={submit} disabled={busy || !name.trim()}
        style={{ padding: '6px 12px', borderRadius: 7, border: 'none', fontSize: 12, fontWeight: 700,
                 background: name.trim() ? '#4f46e5' : '#e5e7eb', color: name.trim() ? '#fff' : '#9ca3af',
                 cursor: name.trim() ? 'pointer' : 'not-allowed' }}>
        {busy ? 'Adding…' : 'Add'}
      </button>
      <button onClick={() => setOpen(false)} style={{ background: 'none', border: 'none', color: '#9ca3af', cursor: 'pointer', fontSize: 12 }}>Cancel</button>
    </div>
  )
}
