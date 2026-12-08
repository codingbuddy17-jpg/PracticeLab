import { useState, useEffect } from 'react'
import { X } from 'lucide-react'
import { getAssessmentAnalyticsByBatch, getAssessmentAnalyticsBySpecialty } from '../../../api'
import type { AFilters } from '../../../api'

const PRESETS: { label: string; days: number | null }[] = [
  { label: 'All time', days: null },
  { label: '30 days', days: 30 },
  { label: '90 days', days: 90 },
  { label: '12 months', days: 365 },
]

function daysAgo(n: number): string {
  const d = new Date()
  d.setDate(d.getDate() - n)
  return d.toISOString().slice(0, 10)
}

/**
 * The window every analytics tab reads through.
 *
 * Rendered above the tab content, never inside it, so that a filter which
 * returns nothing still leaves the trainer a way back — a control placed
 * inside the region its own value can empty is how a filter becomes a trap.
 *
 * Specialty works on ANSWERS, because a paper carries a specialty mix: only
 * that specialty's answers count toward any accuracy, and a paper's score and
 * pass rate — which belong to the whole paper — are withheld (the server
 * returns them empty). Its options are the specialties that have answers, so
 * the list cannot drift from the enum the way a hardcoded one would.
 *
 * `specialtyOnly` is the Batches tab, which lists every batch whatever the
 * period, so only the specialty applies there.
 */
export function FilterBar({ value, onChange, specialtyOnly = false }: {
  value: AFilters
  onChange: (f: AFilters) => void
  specialtyOnly?: boolean
}) {
  const [batches, setBatches] = useState<string[]>([])
  const [specialties, setSpecialties] = useState<string[]>([])

  useEffect(() => {
    getAssessmentAnalyticsByBatch()
      .then((d: any) => setBatches((d.batches || []).map((b: any) => b.batch_name).filter(Boolean)))
      .catch(() => {})   // the filter still works without the batch list
    getAssessmentAnalyticsBySpecialty({})
      .then((d: any) => setSpecialties((d.specialties || []).map((x: any) => x.specialty).filter(Boolean).sort()))
      .catch(() => {})
  }, [])

  const active = specialtyOnly
    ? !!value.specialty
    : !!(value.dateFrom || value.dateTo || value.batchName || value.specialty)
  // A preset owns BOTH ends of the range. Matching on dateFrom alone left
  // "30 days" lit after someone typed a custom end date, so the chip and the
  // data disagreed.
  const activePreset = PRESETS.find(p =>
    p.days === null
      ? !value.dateFrom && !value.dateTo
      : value.dateFrom === daysAgo(p.days) && !value.dateTo
  )

  const set = (patch: Partial<AFilters>) => onChange({ ...value, ...patch })

  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap',
      background: 'rgba(255,255,255,0.6)', backdropFilter: 'blur(10px)',
      WebkitBackdropFilter: 'blur(10px)', border: '1px solid rgba(255,255,255,0.6)',
      borderRadius: 12, padding: '10px 14px', marginBottom: 18,
    }}>
      {!specialtyOnly && <>
      <span style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 0.4 }}>
        Period
      </span>
      <div style={{ display: 'flex', gap: 4 }}>
        {PRESETS.map(p => {
          const on = activePreset?.label === p.label
          return (
            <button
              key={p.label}
              onClick={() => set({ dateFrom: p.days === null ? undefined : daysAgo(p.days), dateTo: undefined })}
              style={{
                padding: '5px 11px', borderRadius: 8, fontSize: 12, fontWeight: 600,
                cursor: 'pointer',
                border: on ? '1px solid rgba(124,58,237,0.35)' : '1px solid #e5e7eb',
                background: on ? 'rgba(124,58,237,0.1)' : '#fff',
                color: on ? '#7c3aed' : '#6b7280',
              }}
            >
              {p.label}
            </button>
          )
        })}
      </div>

      <input type="date" value={value.dateFrom || ''} max={value.dateTo || undefined}
        onChange={e => set({ dateFrom: e.target.value || undefined })}
        style={inputStyle} title="From (inclusive)" />
      <span style={{ color: '#9ca3af', fontSize: 12 }}>to</span>
      <input type="date" value={value.dateTo || ''} min={value.dateFrom || undefined}
        onChange={e => set({ dateTo: e.target.value || undefined })}
        style={inputStyle} title="To (inclusive)" />

      {batches.length > 0 && (
        <select value={value.batchName || ''}
          onChange={e => set({ batchName: e.target.value || undefined })}
          style={{ ...inputStyle, minWidth: 150 }}>
          <option value="">All batches</option>
          {batches.map(b => <option key={b} value={b}>{b}</option>)}
        </select>
      )}
      </>}

      {(specialties.length > 0 || value.specialty) && (
        <select value={value.specialty || ''}
          onChange={e => set({ specialty: e.target.value || undefined })}
          title="Counts only this specialty's answers. Pass rate and paper scores belong to the whole paper, so they are hidden while one is picked."
          style={{ ...inputStyle, minWidth: 150, ...(value.specialty ? { border: '1px solid #7c3aed', color: '#7c3aed', fontWeight: 700 } : {}) }}>
          <option value="">All specialties</option>
          {[...new Set([...specialties, ...(value.specialty ? [value.specialty] : [])])].map(sp =>
            <option key={sp} value={sp}>{sp}</option>)}
        </select>
      )}
      {value.specialty && (
        <span style={{ fontSize: 11, color: '#6b7280' }}>
          {value.specialty} answers only · pass rate and paper scores hidden
        </span>
      )}

      {active && (
        <button onClick={() => onChange(specialtyOnly ? { ...value, specialty: undefined } : {})}
          style={{
            display: 'flex', alignItems: 'center', gap: 4, marginLeft: 'auto',
            padding: '5px 10px', borderRadius: 8, border: '1px solid #e5e7eb',
            background: '#fff', color: '#6b7280', cursor: 'pointer',
            fontSize: 12, fontWeight: 600,
          }}>
          <X size={12} /> Clear
        </button>
      )}
    </div>
  )
}

const inputStyle: React.CSSProperties = {
  padding: '5px 9px',
  borderRadius: 8,
  border: '1px solid #e5e7eb',
  fontSize: 12,
  color: '#374151',
  background: '#fff',
}
