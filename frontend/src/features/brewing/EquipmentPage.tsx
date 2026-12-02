import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { equipment as api, type Category, type Equipment, type EquipmentInput } from '../../api/brewing'
import { errorMessage } from '../../api/client'
import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { PageHeader } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { fieldError } from '../../lib/hooks'
import { CATEGORY_LABELS } from './brewFormat'
import { LabNav } from './LabPage'
import { useEquipment, useInvalidateBrewing } from './params'
import './brewing.css'

interface Draft {
  category: Category
  name: string
  brand: string
  model: string
  setting_convention: string
  calibration_notes: string
  notes: string
}

const EMPTY: Draft = { category: 'brewer', name: '', brand: '', model: '', setting_convention: '', calibration_notes: '', notes: '' }

function toDraft(e: Equipment): Draft {
  return {
    category: e.category, name: e.name, brand: e.brand ?? '', model: e.model ?? '',
    setting_convention: e.setting_convention ?? '', calibration_notes: e.calibration_notes ?? '', notes: e.notes ?? '',
  }
}

function EquipmentDialog({ item, open, onClose }: { item: Equipment | null; open: boolean; onClose: () => void }) {
  const { notify } = useToast()
  const invalidate = useInvalidateBrewing()
  const [d, setD] = useState<Draft>(item ? toDraft(item) : EMPTY)
  const [nameError, setNameError] = useState<string>()
  const save = useMutation({
    mutationFn: (data: EquipmentInput) => (item ? api.update(item.id, data) : api.create(data)),
    onSuccess: () => {
      invalidate()
      notify(item ? 'Equipment updated' : 'Equipment registered')
      onClose()
    },
  })
  const set = (patch: Partial<Draft>) => setD((prev) => ({ ...prev, ...patch }))
  const grinder = d.category === 'grinder'

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!d.name.trim()) {
      setNameError('Give it a name.')
      return
    }
    setNameError(undefined)
    const t = (s: string) => s.trim() || null
    const data: EquipmentInput = {
      name: d.name.trim(), brand: t(d.brand), model: t(d.model), notes: t(d.notes),
      ...(grinder ? { setting_convention: t(d.setting_convention), calibration_notes: t(d.calibration_notes) } : {}),
    }
    if (!item) data.category = d.category
    save.mutate(data)
  }

  return (
    <Dialog open={open} title={item ? `Edit ${item.name}` : 'Register equipment'} onClose={() => !save.isPending && onClose()} busy={save.isPending}>
      <form onSubmit={submit} noValidate>
        {save.isError && <p className="form-banner" role="alert">{errorMessage(save.error)}</p>}
        <div className="form-grid">
          <Field label="Category" required hint={item ? 'The category of registered equipment cannot change.' : undefined}>
            <select className="select" value={d.category} disabled={!!item} onChange={(e) => set({ category: e.target.value as Category })}>
              {Object.entries(CATEGORY_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </Field>
          <Field label="Name" required error={nameError ?? fieldError(save.error, 'name')} hint="What you call it, e.g. “Glass V60”.">
            <input className="input" maxLength={200} value={d.name} onChange={(e) => set({ name: e.target.value })} />
          </Field>
          <Field label="Brand"><input className="input" maxLength={200} value={d.brand} onChange={(e) => set({ brand: e.target.value })} /></Field>
          <Field label="Model"><input className="input" maxLength={200} value={d.model} onChange={(e) => set({ model: e.target.value })} /></Field>
          {grinder && (
            <>
              <Field label="Setting convention" className="span-all" hint="How you read settings on this grinder, e.g. “clicks from fully closed”. Settings are never compared across grinders.">
                <input className="input" maxLength={5000} value={d.setting_convention} onChange={(e) => set({ setting_convention: e.target.value })} />
              </Field>
              <Field label="Calibration notes" className="span-all" hint="When and how you zeroed it, burr changes, etc.">
                <textarea className="textarea" rows={2} maxLength={5000} value={d.calibration_notes} onChange={(e) => set({ calibration_notes: e.target.value })} />
              </Field>
            </>
          )}
          <Field label="Notes" className="span-all">
            <textarea className="textarea" rows={2} maxLength={5000} value={d.notes} onChange={(e) => set({ notes: e.target.value })} />
          </Field>
        </div>
        <div className="dialog__actions">
          <Button variant="quiet" onClick={onClose} disabled={save.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" pending={save.isPending}>{item ? 'Save' : 'Register'}</Button>
        </div>
      </form>
    </Dialog>
  )
}

export function EquipmentPage() {
  const [showArchived, setShowArchived] = useState(false)
  const list = useEquipment(showArchived)
  const [editing, setEditing] = useState<Equipment | 'new' | null>(null)
  const invalidate = useInvalidateBrewing()
  const { notify } = useToast()
  const toggle = useMutation({
    mutationFn: (e: Equipment) => (e.is_archived ? api.restore(e.id) : api.archive(e.id)),
    onSuccess: (e) => { invalidate(); notify(e.is_archived ? 'Archived; past recipes and brews keep it' : 'Restored') },
    onError: (err) => notify(errorMessage(err), 'error'),
  })
  const remove = useMutation({
    mutationFn: (e: Equipment) => api.remove(e.id),
    onSuccess: () => { invalidate(); notify('Deleted') },
    onError: (err) => notify(errorMessage(err), 'error'),
  })

  const groups = Object.keys(CATEGORY_LABELS) as Category[]
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="Equipment" actions={<Button variant="primary" onClick={() => setEditing('new')}>Register equipment</Button>}>
        Brewers, grinders, filters and the rest. Recipes and brews keep the name they were made with, so renaming or archiving never rewrites history.
      </PageHeader>
      <LabNav />
      <label className="check lab-filter"><input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} /> Include archived</label>
      {list.isPending ? (
        <LoadingRows rows={4} label="Loading equipment" />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.length === 0 ? (
        <EmptyState title="No equipment yet" action={<Button variant="primary" onClick={() => setEditing('new')}>Register your first item</Button>}>
          Start with your brewer and grinder; you can pick them when writing recipes and brewing.
        </EmptyState>
      ) : (
        <div className="equipment-groups">
          {groups.filter((g) => list.data.some((e) => e.category === g)).map((g) => (
            <section key={g} className="panel" aria-labelledby={`eq-${g}`}>
              <div className="panel__head"><h2 id={`eq-${g}`}>{CATEGORY_LABELS[g]}</h2></div>
              <ul className="equipment-list">
                {list.data.filter((e) => e.category === g).map((e) => (
                  <li key={e.id} className={e.is_archived ? 'is-archived' : undefined}>
                    <div>
                      <strong>{e.name}</strong>
                      <span className="muted">{[e.brand, e.model].filter(Boolean).join(' · ') || 'No brand or model recorded'}{e.is_archived ? ' · Archived' : ''}</span>
                      {e.setting_convention && <span className="muted">Settings: {e.setting_convention}</span>}
                    </div>
                    <span className="muted num">{e.usage_count ? `Used in ${e.usage_count}` : 'Unused'}</span>
                    <span className="equipment-list__actions">
                      <Button size="sm" variant="quiet" onClick={() => setEditing(e)}>Edit</Button>
                      <Button size="sm" variant="quiet" pending={toggle.isPending && toggle.variables?.id === e.id} onClick={() => toggle.mutate(e)}>{e.is_archived ? 'Restore' : 'Archive'}</Button>
                      {e.usage_count === 0 && (
                        <Button size="sm" variant="danger" pending={remove.isPending && remove.variables?.id === e.id} onClick={() => remove.mutate(e)}>Delete</Button>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
      {editing !== null && (
        <EquipmentDialog key={editing === 'new' ? 'new' : editing.id} item={editing === 'new' ? null : editing} open onClose={() => setEditing(null)} />
      )}
    </>
  )
}
