import { useCallback, useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { Save } from 'lucide-react'
import { getAuditConfig, updateAuditConfig } from '../../api/auditorApi'
import s from './styles'

const MIX_LABELS: Record<string, string> = {
  mix_omit_sdx: 'Omit a secondary diagnosis',
  mix_omit_proc: 'Omit a procedure',
  mix_modifier_missing: 'Modifier missing',
  mix_modifier_wrong: 'Modifier wrong',
  mix_substitute: 'Substitute a diagnosis (prefix family)',
  mix_substitute_pcs: 'Change one PCS character',
  mix_swap_pdx: 'Swap principal with a secondary',
  mix_poa: 'Flip a POA indicator',
  mix_spurious: 'Add a spurious code',
  mix_level_shift: 'Shift an E/M level (99284 → 99285)',
  mix_cc_boundary: 'Critical care boundary (99285 vs 99291)',
  mix_mdm_shift: 'Shift an MDM level (COPA, data, risk)',
}

// Which kinds only apply to some specialties, so a trainer setting a weight on
// an IP batch is not left wondering why it never fires. The mix renormalises
// over what each chart can support, so a weight here is an upper bound rather
// than a promise.
const MIX_NOTES: Record<string, string> = {
  mix_level_shift: 'E/M and ED Profee only',
  mix_cc_boundary: 'Only on charts marked a close call on the audit-key screen',
  mix_mdm_shift: 'E/M and ED Profee only, where the declared category is MDM-levelled',
}

const EM_MIX_FIELDS = ['mix_level_shift', 'mix_cc_boundary', 'mix_mdm_shift']
const GENERAL_MIX_FIELDS = Object.keys(MIX_LABELS).filter(f => !EM_MIX_FIELDS.includes(f))

const REVENUE_ELEMENTS = [
  { key: 'pdx', label: 'Principal diagnosis' },
  { key: 'ccmcc_sdx', label: 'CC/MCC secondary' },
  { key: 'pcs', label: 'PCS' },
  { key: 'cpt', label: 'CPT' },
  { key: 'modifier', label: 'Modifier' },
]

export function AuditConfig({ trainer }: { trainer: string }) {
  const [cfg, setCfg] = useState<any>(null)
  const [passphrase, setPassphrase] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try { setCfg(await getAuditConfig()) }
    catch { toast.error('Could not load audit config') }
  }, [])
  useEffect(() => { load() }, [load])

  if (!cfg) return <div style={s.empty}>Loading…</div>

  const componentTotal = cfg.add_weight + cfg.revise_weight + cfg.delete_weight
  const mixTotal = Object.values(cfg.mix as Record<string, number>)
    .reduce((a, b) => a + (b || 0), 0)
  const emMixTotal = Object.values((cfg.em_mix || {}) as Record<string, number>)
    .reduce((a, b) => a + (b || 0), 0)

  function set(field: string, value: unknown) {
    setCfg((c: any) => ({ ...c, [field]: value }))
  }
  function setMix(field: string, value: number) {
    setCfg((c: any) => ({ ...c, mix: { ...c.mix, [field]: value } }))
  }
  function setEmMix(field: string, value: number) {
    setCfg((c: any) => ({ ...c, em_mix: { ...c.em_mix, [field]: value } }))
  }
  function toggleRevenue(key: string) {
    const cur: string[] = cfg.revenue_elements || []
    set('revenue_elements', cur.includes(key) ? cur.filter(k => k !== key) : [...cur, key])
  }

  async function save() {
    if (!passphrase.trim()) return toast.error('Passphrase required')
    if (componentTotal !== 100) return toast.error(`Add + Revise + Delete must total 100 (currently ${componentTotal})`)
    if (mixTotal !== 100) return toast.error(`General planting weights must total 100 (currently ${mixTotal})`)
    if (emMixTotal !== 100) return toast.error(`E/M planting weights must total 100 (currently ${emMixTotal})`)
    setBusy(true)
    try {
      setCfg(await updateAuditConfig({ ...cfg, updated_by: trainer, passphrase }))
      // Not "future audits only". Chart-level detection and review counts are
      // frozen at submission, but the Audit Score, the verdict and every pass
      // rate are recomputed from the CURRENT config whenever analytics is
      // opened — so moving the weights or the threshold restates history too.
      toast.success('Saved — applies to new audits, and restates existing scores')
    } catch (e) {
      const err = e as { response?: { data?: { detail?: string } } }
      toast.error(err?.response?.data?.detail || 'Could not save')
    }
    setBusy(false)
  }

  return (
    <div style={{ maxWidth: 760 }}>
      <div style={s.h1}>Audit Scoring</div>
      <div style={s.sub}>
        Submitted chart results keep their recorded detection and review counts.
        Analytics and report rollups use the current blend weights and pass threshold.
      </div>

      <Block title="What the score is made of"
        note="Renormalised over the components a chart actually carries — a chart with no
              spurious codes splits Delete's share between Add and Revise rather than
              penalising an opportunity that never existed.">
        <div style={{ display: 'flex', gap: 14, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <Num label="Add" value={cfg.add_weight} onChange={v => set('add_weight', v)} />
          <Num label="Revise" value={cfg.revise_weight} onChange={v => set('revise_weight', v)} />
          <Num label="Delete" value={cfg.delete_weight} onChange={v => set('delete_weight', v)} />
          <Total n={componentTotal} />
        </div>
      </Block>

      <Block title="Cost of raising a finding on something that was correct"
        note="One deduction per chart, sized by the worst category touched — not one per
              finding. The same on clean charts and charts carrying errors.">
        <div style={{ display: 'flex', gap: 14, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <Num label="Revenue-impacting %" value={cfg.over_call_revenue_pct}
            onChange={v => set('over_call_revenue_pct', v)} />
          <Num label="Non-revenue %" value={cfg.over_call_non_revenue_pct}
            onChange={v => set('over_call_non_revenue_pct', v)} />
        </div>
        <div style={{ ...s.label, marginTop: 14 }}>Which elements count as revenue-impacting</div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {REVENUE_ELEMENTS.map(e => (
            <button key={e.key} onClick={() => toggleRevenue(e.key)}
              style={{ ...s.toggleChip, ...((cfg.revenue_elements || []).includes(e.key) ? s.toggleChipOn : {}) }}>
              {e.label}
            </button>
          ))}
        </div>
      </Block>

      <Block title="Physician query"
        note="Binary per chart, so a fixed deduction rather than a fourth weighted
              component. Only scoreable where a trainer authored the answer.">
        <div style={{ display: 'flex', gap: 14, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <Num label="Missed a needed query %" value={cfg.query_missed_pct}
            onChange={v => set('query_missed_pct', v)} />
          <Num label="Raised an unnecessary one %" value={cfg.query_unnecessary_pct}
            onChange={v => set('query_unnecessary_pct', v)} />
        </div>
      </Block>

      <Block title="Passing"
        note="The verdict is decided on the Audit Score — the Error Detection Rate and
              the Accuracy (DPO) blended by the weights below, renormalised if a session
              has only one of them. Neither works alone: detection is quantised by error
              count, and review starts high because most lines on any chart are correct.
              Judged on the session, never per chart.">
        <div style={{ display: 'flex', gap: 14, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <Num label="Pass threshold %" value={cfg.pass_threshold}
            onChange={v => set('pass_threshold', v)} />
          <Num label="Detection weight %" value={cfg.detection_weight}
            onChange={v => set('detection_weight', v)} />
          <Num label="Review weight %" value={cfg.review_weight}
            onChange={v => set('review_weight', v)} />
        </div>
      </Block>

      <Block title="General chart planting mix"
        note="Weighted from observed audit practice: omissions dominate, and secondary
              diagnoses are what coders rush. Used for IP and OP coding specialties,
              not E/M or ED Profee. Must total 100; renormalised per chart over the
              errors that chart can actually support.">
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 10 }}>
          {GENERAL_MIX_FIELDS.map(f => (
            <MixNum key={f} field={f} values={cfg.mix} onChange={setMix} />
          ))}
        </div>
        <div style={{ marginTop: 10 }}><Total n={mixTotal} /></div>
      </Block>

      <Block title="E/M and ED Profee planting mix"
        note="Used only for E/M and ED Profee audit batches. Tuning these weights does
              not change IP, SDS, Surgery, ED Facility, ED Single Path, or Ancillary
              auto-planting. Must total 100 on its own.">
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 10 }}>
          {EM_MIX_FIELDS.map(f => (
            <MixNum key={f} field={f} values={cfg.em_mix || {}} onChange={setEmMix} />
          ))}
          {['mix_omit_sdx', 'mix_omit_proc', 'mix_modifier_missing',
            'mix_modifier_wrong', 'mix_substitute', 'mix_spurious'].map(f => (
              <MixNum key={f} field={f} values={cfg.em_mix || {}} onChange={setEmMix} />
            ))}
        </div>
        <div style={{ marginTop: 10 }}><Total n={emMixTotal} /></div>
      </Block>

      <Block title="Density and sources"
        note="No ceiling applies to errors you author yourself — a set you wrote has a
              reason behind it. These govern generation only.">
        <div style={{ display: 'flex', gap: 14, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <Num label="Max errors per chart" value={cfg.max_auto_plantings}
            onChange={v => set('max_auto_plantings', v)} width={110} />
          <Num label="Max share of a section %" value={cfg.max_section_share}
            onChange={v => set('max_section_share', v)} width={110} />
          <Num label="CC/MCC preference" value={cfg.ccmcc_preference}
            onChange={v => set('ccmcc_preference', v)} width={110} />
          <Num label="Prefer real coder errors %" value={cfg.observed_share_pct}
            onChange={v => set('observed_share_pct', v)} width={130} />
        </div>
        <div style={s.note}>
          "Prefer real coder errors" is how much of a chart's budget goes to mistakes
          your own coders actually made on it, where any have been recorded. 100 takes
          as many as the chart offers; generated errors still fill whatever is left, so
          a chart with no recorded mistakes is unaffected. Setting it to 0 turns the
          observed source off entirely. Auto-generated charts are capped at 6 errors even
          if this field is set higher; trainer-authored versions are not capped.
        </div>
      </Block>

      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 20, flexWrap: 'wrap' }}>
        <input style={{ ...s.input, width: 220 }} type="password" placeholder="Passphrase"
          value={passphrase} onChange={e => setPassphrase(e.target.value)} />
        <button style={{ ...s.primaryBtn, opacity: busy ? 0.6 : 1 }} disabled={busy} onClick={save}>
          <Save size={15} /> {busy ? 'Saving…' : 'Save configuration'}
        </button>
      </div>
    </div>
  )
}

function MixNum({ field, values, onChange }: {
  field: string; values: Record<string, number>; onChange: (field: string, value: number) => void
}) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
      <input style={{ ...s.input, width: 64 }} type="number" min={0}
        value={values[field] ?? 0}
        onChange={e => onChange(field, parseInt(e.target.value) || 0)} />
      <span style={{ fontSize: 12.5, color: '#374151' }}>
        {MIX_LABELS[field]}
        {MIX_NOTES[field] && (
          <span style={{ display: 'block', fontSize: 11, color: '#6b7280' }}>
            {MIX_NOTES[field]}
          </span>
        )}
      </span>
    </div>
  )
}

function Block({ title, note, children }: { title: string; note: string; children: React.ReactNode }) {
  return (
    <div style={s.panel}>
      <div style={s.panelHead}><span style={{ fontWeight: 700, fontSize: 13 }}>{title}</span></div>
      <div style={{ padding: '14px 16px' }}>
        {children}
        <div style={s.note}>{note}</div>
      </div>
    </div>
  )
}

function Num({ label, value, onChange, width = 84 }: {
  label: string; value: number; onChange: (n: number) => void; width?: number
}) {
  return (
    <div>
      <div style={{ fontSize: 11, color: '#6b7280', marginBottom: 3 }}>{label}</div>
      <input style={{ ...s.input, width }} type="number" min={0} value={value ?? 0}
        onChange={e => onChange(Math.max(0, parseInt(e.target.value) || 0))} />
    </div>
  )
}

function Total({ n }: { n: number }) {
  return (
    <span style={{ fontSize: 12.5, fontWeight: 700, color: n === 100 ? '#059669' : '#dc2626' }}>
      Total {n}{n !== 100 ? ' — must be 100' : ' ✓'}
    </span>
  )
}
