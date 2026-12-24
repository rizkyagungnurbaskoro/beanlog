import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { ApiError } from '../../api/client'
import { bags } from '../../api/endpoints'
import type { Bag, BagCreateResult, BagInput, Coffee, Disposition, InventoryEvent } from '../../api/types'
import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { useToast } from '../../components/toast-context'
import { CURRENCIES, formatDelta, formatGrams, mgToGramsInput, parseGramsToMg, todayISO } from '../../lib/format'
import { fieldError, invalidateInventory, ledgerErrorMessage, useLedgerMutation } from '../../lib/hooks'
import {
  MAX_G, bagFieldErrors, bagInputFrom, gramsError, hasErrors, opt, useBagFields, type BagFields, type Errors,
} from './bagFields'


/** Client error first, then the backend's field-level message (authoritative). */
function err(client: Errors, server: unknown, field: string, serverField = field): string | undefined {
  return client[field] ?? fieldError(server, serverField)
}

function ErrorBanner({ error }: { error: unknown }) {
  if (!error) return null
  const retryable = error instanceof ApiError && error.retryable
  return (
    <p className={`form-banner${retryable ? ' form-banner--warn' : ''}`} role="alert">
      {ledgerErrorMessage(error)}
    </p>
  )
}

function Actions({ pending, error, submit, onCancel, danger = false }: {
  pending: boolean; error: unknown; submit: string; onCancel: () => void; danger?: boolean
}) {
  const retry = error instanceof ApiError && error.retryable
  return (
    <div className="dialog__actions">
      <Button variant="quiet" onClick={onCancel} disabled={pending}>
        Cancel
      </Button>
      <Button type="submit" variant={danger ? 'danger-solid' : 'primary'} pending={pending}>
        {retry ? `Retry: ${submit.toLowerCase()}` : submit}
      </Button>
    </div>
  )
}


// --- register a bag -----------------------------------------------------------------

export function BagFieldsForm({ v, set, errors, server, coffeeRestDays, requireWeight, lockOpened }: {
  v: BagFields
  set: (patch: Partial<BagFields>) => void
  errors: Errors
  server: unknown
  coffeeRestDays: number | null
  requireWeight: boolean
  lockOpened?: boolean
}) {
  return (
    <div className="form-grid">
      {requireWeight && (
        <Field label="Bag weight" required unit="g" error={err(errors, server, 'weight', 'purchased_weight_mg')} hint="As printed on the bag.">
          <input className="input" inputMode="decimal" autoComplete="off" value={v.weight} onChange={(e) => set({ weight: e.target.value })} />
        </Field>
      )}
      <Field label="Roast date" error={err(errors, server, 'roast_date')} hint="Needed for freshness tracking.">
        <input className="input" type="date" max={todayISO()} value={v.roast_date} onChange={(e) => set({ roast_date: e.target.value })} />
      </Field>
      <Field label="Purchased on" error={err(errors, server, 'purchased_on')}>
        <input className="input" type="date" max={todayISO()} value={v.purchased_on} onChange={(e) => set({ purchased_on: e.target.value })} />
      </Field>
      <Field
        label="Opened on"
        error={err(errors, server, 'opened_on')}
        hint={lockOpened ? 'An opening date can be corrected but not removed.' : 'Leave empty while the bag is sealed.'}
      >
        <input className="input" type="date" max={todayISO()} value={v.opened_on} required={lockOpened} onChange={(e) => set({ opened_on: e.target.value })} />
      </Field>
      <Field
        label="Rest before brewing"
        unit="days"
        error={err(errors, server, 'rest_days')}
        hint={coffeeRestDays !== null ? `Leave empty to use this coffee's ${coffeeRestDays}-day preference.` : 'Your own preference, not a rule.'}
      >
        <input className="input" inputMode="numeric" value={v.rest_days} onChange={(e) => set({ rest_days: e.target.value })} />
      </Field>
      <Field label="Price" error={err(errors, server, 'price')} hint="In the currency you paid.">
        <input className="input" inputMode="decimal" value={v.price} onChange={(e) => set({ price: e.target.value })} />
      </Field>
      <Field label="Currency" error={err(errors, server, 'currency')}>
        <select className="select" value={v.currency} onChange={(e) => set({ currency: e.target.value })}>
          <option value="">—</option>
          {CURRENCIES.map((c) => <option key={c}>{c}</option>)}
        </select>
      </Field>
      <Field label="Bag notes" className="span-all" error={err(errors, server, 'notes')}>
        <textarea className="textarea" rows={2} maxLength={5000} value={v.notes} onChange={(e) => set({ notes: e.target.value })} />
      </Field>
    </div>
  )
}

export function RegisterBagDialog({ coffee, open, onClose, onRegistered }: {
  coffee: Pick<Coffee, 'id' | 'name' | 'default_rest_days' | 'is_wishlisted'>
  open: boolean
  onClose: () => void
  onRegistered?: (result: BagCreateResult) => void
}) {
  const { notify } = useToast()
  const fields = useBagFields()
  const [clearWishlist, setClearWishlist] = useState(false)
  const [errors, setErrors] = useState<Errors>({})
  const create = useLedgerMutation(
    (input: BagInput, key: string) => bags.create(coffee.id, input, key),
    (result) => {
      notify(result.wishlist_cleared ? 'Bag registered and removed from the wishlist' : 'Bag registered')
      fields.reset()
      setClearWishlist(false)
      onRegistered?.(result)
      onClose()
    },
  )

  function close() {
    if (create.isPending) return
    create.abandon()
    setErrors({})
    onClose()
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const e = bagFieldErrors(fields.values, { requireWeight: true })
    setErrors(e)
    if (hasErrors(e)) return
    create.mutate({
      ...bagInputFrom(fields.values),
      purchased_weight_mg: parseGramsToMg(fields.values.weight) ?? 0,
      clear_wishlist: clearWishlist,
    })
  }

  return (
    <Dialog open={open} title="Register a bag" description={`A physical bag of ${coffee.name}.`} onClose={close} busy={create.isPending}>
      <form onSubmit={submit} noValidate className="stack" style={{ gap: 16 }}>
        <BagFieldsForm v={fields.values} set={fields.set} errors={errors} server={create.error} coffeeRestDays={coffee.default_rest_days} requireWeight />
        {coffee.is_wishlisted && (
          <label className="check">
            <input type="checkbox" checked={clearWishlist} onChange={(e) => setClearWishlist(e.target.checked)} />
            Also remove this coffee from my wishlist
          </label>
        )}
        <ErrorBanner error={create.error} />
        <Actions pending={create.isPending} error={create.error} submit="Register bag" onCancel={close} />
      </form>
    </Dialog>
  )
}

// --- edit metadata (PATCH, no ledger change) ------------------------------------------

function fieldsFromBag(bag: Bag): BagFields {
  return {
    weight: '', purchased_on: bag.purchased_on ?? '', roast_date: bag.roast_date ?? '', opened_on: bag.opened_on ?? '',
    rest_days: bag.rest_days === null ? '' : String(bag.rest_days), price: bag.price ?? '', currency: bag.currency ?? '',
    notes: bag.notes ?? '',
  }
}

/** A field as it would be saved, so "07" days is 7 and "12" is the same price as "12.00". */
function saved(values: BagFields, field: keyof BagFields) {
  if (field === 'price') return values.price.trim() ? Number(values.price) : null
  return bagInputFrom(values)[field === 'weight' ? 'purchased_weight_mg' : field] ?? null
}

const FIELD_NAMES: Record<keyof BagFields, string> = {
  weight: 'bag weight', purchased_on: 'purchase date', roast_date: 'roast date', opened_on: 'opening date',
  rest_days: 'rest days', price: 'price', currency: 'currency', notes: 'bag notes',
}

type Edit = { from: string; to: string }
type Edits = Partial<Record<keyof BagFields, Edit>>

export function EditBagDialog({ bag, coffeeRestDays, open, onClose }: { bag: Bag; coffeeRestDays: number | null; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  // Only what was changed is kept and sent: every other field follows the bag as it refreshes,
  // so saving cannot put an older value back over a change made elsewhere. `from` is what the
  // bag held when the field was typed in.
  const [edits, setEdits] = useState<Edits>({})
  const [synced, setSynced] = useState(bag)
  // Drafts a refresh could not keep, listed until the field is typed in again.
  const [dropped, setDropped] = useState<Edits>({})
  const current = fieldsFromBag(bag)
  const same = (field: keyof BagFields, a: string, b: string) =>
    saved({ ...current, [field]: a }, field) === saved({ ...current, [field]: b }, field)
  // Price and currency are one value: an amount keeps the currency it was typed against.
  const groupOf = (field: keyof BagFields): (keyof BagFields)[] =>
    field === 'price' || field === 'currency' ? ['price', 'currency'] : [field]
  // When another change moves a value being edited, the refreshed value wins. The draft is
  // dropped for good, so a later refresh cannot bring it back.
  if (synced !== bag) {
    setSynced(bag)
    const moved = (Object.keys(edits) as (keyof BagFields)[]).filter((field) =>
      groupOf(field).some((f) => !same(f, edits[f]!.from, current[f])))
    if (moved.length > 0) {
      setEdits(Object.fromEntries(Object.entries(edits).filter(([field]) => !moved.includes(field as keyof BagFields))))
      setDropped({ ...dropped, ...Object.fromEntries(moved.map((field) => [field, edits[field]!])) })
    }
  }
  const values = { ...current }
  /** The fields whose typed value would save as something new. */
  const changed = new Set<string>()
  for (const field of Object.keys(edits) as (keyof BagFields)[]) {
    values[field] = edits[field]!.to
    if (!same(field, edits[field]!.to, current[field])) for (const f of groupOf(field)) changed.add(f)
  }
  /** What was typed and then not applied, in words: only fields the user changed and the bag does not now hold. */
  const unapplied = (Object.keys(dropped) as (keyof BagFields)[])
    .filter((field) => !same(field, dropped[field]!.to, dropped[field]!.from) && !same(field, dropped[field]!.to, current[field]))
    .map((field) => {
      const typed = dropped[field]!.to || 'empty'
      return `${FIELD_NAMES[field]} ${field === 'price' ? `${typed} ${dropped.currency?.to ?? ''}`.trim() : typed}`
    })
  function set(patch: Partial<BagFields>) {
    const touched = (Object.keys(patch) as (keyof BagFields)[]).flatMap(groupOf)
    setDropped((previous) => Object.fromEntries(Object.entries(previous).filter(([field]) => !touched.includes(field as keyof BagFields))))
    setEdits((previous) => {
      const next = { ...previous }
      for (const [field, typed] of Object.entries(patch) as [keyof BagFields, string][]) {
        const group = groupOf(field)
        for (const f of group) next[f] = { from: current[f], to: f === field ? typed : (previous[f]?.to ?? current[f]) }
        if (group.every((f) => next[f]!.to === current[f])) for (const f of group) delete next[f]
      }
      return next
    })
  }
  const [errors, setErrors] = useState<Errors>({})
  const save = useMutation({
    mutationFn: (input: BagInput) => bags.update(bag.id, input),
    onSuccess: () => {
      invalidateInventory(qc)
      notify('Bag details saved')
      onClose()
    },
  })
  function submit(event: FormEvent) {
    event.preventDefault()
    const e = bagFieldErrors(values, { requireWeight: false })
    if (bag.opened_on && !values.opened_on) e.opened_on = 'An opening date can be corrected but not removed.'
    setErrors(e)
    if (hasErrors(e)) return
    if (changed.size === 0) return onClose()
    save.mutate(Object.fromEntries(Object.entries(bagInputFrom(values)).filter(([field]) => changed.has(field))))
  }
  return (
    <Dialog open={open} title="Edit bag details" description="Weights are changed through the ledger, not here." onClose={() => !save.isPending && onClose()} busy={save.isPending}>
      <form onSubmit={submit} noValidate className="stack" style={{ gap: 16 }}>
        <BagFieldsForm
          v={values}
          set={set}
          errors={errors}
          server={save.error}
          coffeeRestDays={coffeeRestDays}
          requireWeight={false}
          lockOpened={bag.opened_on !== null}
        />
        {unapplied.length > 0 && (
          <p className="form-banner form-banner--warn" role="alert" style={{ overflowWrap: 'anywhere' }}>
            This bag was changed elsewhere, so what you typed was not applied: {unapplied.join(', ')}. The form shows
            the saved values. Enter yours again if it still applies.
          </p>
        )}
        <ErrorBanner error={save.error} />
        <Actions pending={save.isPending} error={save.error} submit="Save details" onCancel={onClose} />
      </form>
    </Dialog>
  )
}

// --- ledger operations -----------------------------------------------------------------

export type LedgerOp = 'open' | 'consume' | 'discard' | 'adjust' | 'finish' | 'reopen' | 'cancel'

interface OpProps {
  bag: Bag
  onClose: () => void
}

function OpDialog({ title, description, busy, onClose, children }: { title: string; description?: ReactNode; busy: boolean; onClose: () => void; children: ReactNode }) {
  return (
    <Dialog open title={title} description={description} onClose={onClose} busy={busy}>
      {children}
    </Dialog>
  )
}

function Remaining({ bag }: { bag: Bag }) {
  return (
    <p className="num muted" style={{ fontSize: 'var(--text-sm)' }}>
      On hand now: <strong style={{ color: 'var(--color-text)' }}>{formatGrams(bag.remaining_weight_mg)}</strong> of {formatGrams(bag.purchased_weight_mg)}
    </p>
  )
}

function OpenBag({ bag, onClose }: OpProps) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [date, setDate] = useState(todayISO())
  const open = useMutation({
    mutationFn: () => bags.open(bag.id, date),
    onSuccess: () => {
      invalidateInventory(qc)
      notify('Bag marked as opened')
      onClose()
    },
  })
  return (
    <OpDialog title="Mark bag as opened" description="Records the date you broke the seal. Resting never blocks opening." busy={open.isPending} onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); open.mutate() }} className="stack" style={{ gap: 16 }}>
        <Field label="Opened on" required error={fieldError(open.error, 'opened_on')}>
          <input className="input" type="date" max={todayISO()} min={bag.roast_date ?? undefined} value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <ErrorBanner error={open.error} />
        <Actions pending={open.isPending} error={open.error} submit="Mark opened" onCancel={onClose} />
      </form>
    </OpDialog>
  )
}

function UseOrDiscard({ bag, onClose, kind }: OpProps & { kind: 'consume' | 'discard' }) {
  const { notify } = useToast()
  const [grams, setGrams] = useState('')
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const run = kind === 'consume' ? bags.consume : bags.discard
  const op = useLedgerMutation(
    (vars: { weight_mg: number; reason: string | null }, key: string) => run(bag.id, vars, key),
    (r) => {
      notify(`${kind === 'consume' ? 'Recorded' : 'Discarded'} ${formatGrams(-r.events[0].delta_mg)} · ${formatGrams(r.bag.remaining_weight_mg)} left`)
      onClose()
    },
  )
  const close = () => {
    if (op.isPending) return
    op.abandon()
    onClose()
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    const e: Errors = { weight: gramsError(grams, { max: bag.remaining_weight_mg }) }
    if (!e.weight && bag.remaining_weight_mg === 0) e.weight = 'This bag is empty.'
    setErrors(e)
    if (hasErrors(e)) return
    op.mutate({ weight_mg: parseGramsToMg(grams) ?? 0, reason: opt(reason) })
  }
  const consume = kind === 'consume'
  return (
    <OpDialog
      title={consume ? 'Record coffee used' : 'Discard coffee'}
      description={consume ? 'Subtracts the grams you used from this bag.' : 'Coffee thrown away or spilled, kept separate from what you brewed.'}
      busy={op.isPending}
      onClose={close}
    >
      <form onSubmit={submit} noValidate className="stack" style={{ gap: 16 }}>
        <Remaining bag={bag} />
        <Field label={consume ? 'Amount used' : 'Amount discarded'} required unit="g" error={err(errors, op.error, 'weight', 'weight_mg')}>
          <input className="input" inputMode="decimal" autoFocus autoComplete="off" value={grams} onChange={(e) => setGrams(e.target.value)} />
        </Field>
        <Field label="Note" hint={consume ? 'e.g. V60, 15 g dose' : 'e.g. spilled while grinding'} error={fieldError(op.error, 'reason')}>
          <input className="input" maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <ErrorBanner error={op.error} />
        <Actions pending={op.isPending} error={op.error} submit={consume ? 'Record use' : 'Discard'} onCancel={close} />
      </form>
    </OpDialog>
  )
}

function Adjust({ bag, onClose }: OpProps) {
  const { notify } = useToast()
  const [direction, setDirection] = useState<'remove' | 'add'>('remove')
  const [grams, setGrams] = useState('')
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const op = useLedgerMutation(
    (vars: { delta_mg: number; reason: string }, key: string) => bags.adjust(bag.id, vars, key),
    (r) => {
      notify(`Adjusted ${formatDelta(r.events[0].delta_mg)} · ${formatGrams(r.bag.remaining_weight_mg)} on hand`)
      onClose()
    },
  )
  const close = () => {
    if (op.isPending) return
    op.abandon()
    onClose()
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    const max = direction === 'remove' ? bag.remaining_weight_mg : MAX_G * 1000 - bag.remaining_weight_mg
    const e: Errors = { weight: gramsError(grams, { max }), reason: reason.trim() ? undefined : 'Say why the stock is being adjusted.' }
    setErrors(e)
    if (hasErrors(e)) return
    const mg = parseGramsToMg(grams) ?? 0
    op.mutate({ delta_mg: direction === 'remove' ? -mg : mg, reason: reason.trim() })
  }
  return (
    <OpDialog title="Adjust stock" description="For a recount or weighing that differs from the ledger." busy={op.isPending} onClose={close}>
      <form onSubmit={submit} noValidate className="stack" style={{ gap: 16 }}>
        <Remaining bag={bag} />
        <fieldset className="segmented" style={{ padding: 0, margin: 0 }}>
          <legend className="visually-hidden">Direction</legend>
          <button type="button" aria-pressed={direction === 'remove'} onClick={() => setDirection('remove')}>Remove grams</button>
          <button type="button" aria-pressed={direction === 'add'} onClick={() => setDirection('add')}>Add grams</button>
        </fieldset>
        <Field label="Amount" required unit="g" error={err(errors, op.error, 'weight', 'delta_mg')}>
          <input className="input" inputMode="decimal" autoComplete="off" value={grams} onChange={(e) => setGrams(e.target.value)} />
        </Field>
        <Field label="Reason" required error={err(errors, op.error, 'reason')} hint="e.g. weighed the bag: 212 g">
          <input className="input" maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <ErrorBanner error={op.error} />
        <Actions pending={op.isPending} error={op.error} submit="Record adjustment" onCancel={close} />
      </form>
    </OpDialog>
  )
}

function Finish({ bag, onClose }: OpProps) {
  const { notify } = useToast()
  const hasStock = bag.remaining_weight_mg > 0
  const [disposition, setDisposition] = useState<Disposition>('consumed')
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const op = useLedgerMutation(
    (vars: { disposition?: Disposition; reason?: string | null }, key: string) => bags.finish(bag.id, vars, key),
    () => {
      notify('Bag finished')
      onClose()
    },
  )
  const close = () => {
    if (op.isPending) return
    op.abandon()
    onClose()
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!hasStock) return op.mutate({})
    const e: Errors = { reason: disposition === 'adjusted' && !reason.trim() ? 'Say why the remainder is written off.' : undefined }
    setErrors(e)
    if (hasErrors(e)) return
    op.mutate({ disposition, reason: opt(reason) })
  }
  return (
    <OpDialog
      title="Finish this bag"
      description={hasStock ? `${formatGrams(bag.remaining_weight_mg)} is still recorded. Say what happened to it; one ledger entry is written for the remainder.` : 'The bag is empty. It moves to finished bags and can be reopened later.'}
      busy={op.isPending}
      onClose={close}
    >
      <form onSubmit={submit} noValidate className="stack" style={{ gap: 16 }}>
        {hasStock && (
          <>
            <fieldset className="stack" style={{ gap: 8, border: 0, padding: 0, margin: 0 }}>
              <legend className="field__label">The remaining {formatGrams(bag.remaining_weight_mg)} was…</legend>
              {([
                ['consumed', 'Brewed (record as used)'],
                ['discarded', 'Thrown away'],
                ['adjusted', 'Never there — write it off as an adjustment'],
              ] as const).map(([value, label]) => (
                <label key={value} className="check">
                  <input type="radio" name="disposition" checked={disposition === value} onChange={() => setDisposition(value)} />
                  {label}
                </label>
              ))}
            </fieldset>
            <Field label="Reason" required={disposition === 'adjusted'} error={err(errors, op.error, 'reason')}>
              <input className="input" maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
          </>
        )}
        <ErrorBanner error={op.error} />
        <Actions pending={op.isPending} error={op.error} submit="Finish bag" onCancel={close} />
      </form>
    </OpDialog>
  )
}

function Reopen({ bag, onClose }: OpProps) {
  const { notify } = useToast()
  const [grams, setGrams] = useState('')
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const op = useLedgerMutation(
    (vars: { restore_weight_mg?: number; reason?: string | null }, key: string) => bags.reopen(bag.id, vars, key),
    () => {
      notify('Bag reopened')
      onClose()
    },
  )
  const close = () => {
    if (op.isPending) return
    op.abandon()
    onClose()
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!grams.trim()) return op.mutate({})
    const e: Errors = {
      weight: gramsError(grams, { max: bag.purchased_weight_mg }),
      reason: reason.trim() ? undefined : 'Say why stock is being restored.',
    }
    setErrors(e)
    if (hasErrors(e)) return
    op.mutate({ restore_weight_mg: parseGramsToMg(grams) ?? 0, reason: reason.trim() })
  }
  return (
    <OpDialog title="Reopen this bag" description="Moves it back to active bags. Stock is not restored unless you enter an amount." busy={op.isPending} onClose={close}>
      <form onSubmit={submit} noValidate className="stack" style={{ gap: 16 }}>
        <Field label="Restore stock" unit="g" error={err(errors, op.error, 'weight', 'restore_weight_mg')} hint="Optional. Leave empty to reopen at 0 g.">
          <input className="input" inputMode="decimal" value={grams} onChange={(e) => setGrams(e.target.value)} />
        </Field>
        {grams.trim() && (
          <Field label="Reason" required error={err(errors, op.error, 'reason')}>
            <input className="input" maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        )}
        <ErrorBanner error={op.error} />
        <Actions pending={op.isPending} error={op.error} submit="Reopen bag" onCancel={close} />
      </form>
    </OpDialog>
  )
}

function Cancel({ bag, onClose }: OpProps) {
  const { notify } = useToast()
  const [reason, setReason] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const op = useLedgerMutation(
    (vars: { reason: string | null }, key: string) => bags.cancel(bag.id, vars, key),
    () => {
      notify('Purchase cancelled')
      onClose()
    },
  )
  const close = () => {
    if (op.isPending) return
    op.abandon()
    onClose()
  }
  return (
    <OpDialog
      title="Cancel this purchase permanently?"
      description="Use this only for a bag that was never actually received or was registered by mistake."
      busy={op.isPending}
      onClose={close}
    >
      <form onSubmit={(e) => { e.preventDefault(); if (confirmed) op.mutate({ reason: opt(reason) }) }} className="stack" style={{ gap: 16 }}>
        <ul className="muted" style={{ margin: 0, paddingLeft: 18, fontSize: 'var(--text-sm)' }}>
          <li>The {formatGrams(bag.purchased_weight_mg)} purchase is reversed in the ledger.</li>
          <li>The bag stays in history as cancelled and becomes read-only.</li>
          <li>This cannot be undone. To fix a mistake afterwards, register a new bag.</li>
        </ul>
        <Field label="Reason" error={fieldError(op.error, 'reason')}>
          <input className="input" maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <label className="check">
          <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
          I understand this is permanent
        </label>
        <ErrorBanner error={op.error} />
        <div className="dialog__actions">
          <Button variant="quiet" onClick={close} disabled={op.isPending}>Keep the bag</Button>
          <Button type="submit" variant="danger-solid" pending={op.isPending} disabled={!confirmed}>
            {op.error instanceof ApiError && op.error.retryable ? 'Retry cancellation' : 'Cancel purchase'}
          </Button>
        </div>
      </form>
    </OpDialog>
  )
}

export function LedgerDialog({ op, bag, onClose }: { op: LedgerOp | null; bag: Bag; onClose: () => void }) {
  if (op === null) return null
  // `key` remounts per operation so every new operation starts with a fresh idempotency key.
  switch (op) {
    case 'open': return <OpenBag key="open" bag={bag} onClose={onClose} />
    case 'consume': return <UseOrDiscard key="consume" bag={bag} kind="consume" onClose={onClose} />
    case 'discard': return <UseOrDiscard key="discard" bag={bag} kind="discard" onClose={onClose} />
    case 'adjust': return <Adjust key="adjust" bag={bag} onClose={onClose} />
    case 'finish': return <Finish key="finish" bag={bag} onClose={onClose} />
    case 'reopen': return <Reopen key="reopen" bag={bag} onClose={onClose} />
    case 'cancel': return <Cancel key="cancel" bag={bag} onClose={onClose} />
  }
}

// --- correction -----------------------------------------------------------------------

export function CorrectionDialog({ bag, event, onClose }: { bag: Bag; event: InventoryEvent; onClose: () => void }) {
  const { notify } = useToast()
  const effective = event.effective_delta_mg ?? event.delta_mg
  const usage = event.event_type === 'consumption' || event.event_type === 'discard'
  const sign = effective < 0 || (effective === 0 && event.delta_mg < 0) ? -1 : 1
  const [grams, setGrams] = useState(mgToGramsInput(Math.abs(effective)))
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const op = useLedgerMutation(
    (vars: { delta_mg: number; reason: string }, key: string) => bags.correct(bag.id, event.id, vars, key),
    () => {
      notify('Correction recorded')
      onClose()
    },
  )
  const close = () => {
    if (op.isPending) return
    op.abandon()
    onClose()
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    const next: Errors = {
      weight: gramsError(grams, { allowZero: true }),
      reason: reason.trim() ? undefined : 'Say what was wrong with the original entry.',
    }
    const target = sign * (parseGramsToMg(grams) ?? 0)
    if (!next.weight && target === effective) next.weight = 'This is the amount already recorded.'
    setErrors(next)
    if (hasErrors(next)) return
    op.mutate({ delta_mg: target - effective, reason: reason.trim() })
  }
  const label = event.event_type === 'consumption' ? 'used' : event.event_type === 'discard' ? 'discarded' : sign < 0 ? 'removed' : 'added'
  return (
    <Dialog open title="Correct a ledger entry" description="The original entry stays; a linked correction records the difference." onClose={close} busy={op.isPending}>
      <form onSubmit={submit} noValidate className="stack" style={{ gap: 16 }}>
        <p className="num" style={{ fontSize: 'var(--text-sm)' }}>
          Entry #{event.id} currently counts as <strong>{formatDelta(effective)}</strong>
          {effective !== event.delta_mg && <span className="muted"> (originally {formatDelta(event.delta_mg)})</span>}.
        </p>
        <Field label={`Amount actually ${label}`} required unit="g" error={err(errors, op.error, 'weight', 'delta_mg')} hint={usage ? 'Enter 0 to reverse the entry completely.' : undefined}>
          <input className="input" inputMode="decimal" autoComplete="off" value={grams} onChange={(e) => setGrams(e.target.value)} />
        </Field>
        <Field label="Reason" required error={err(errors, op.error, 'reason')}>
          <input className="input" maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <ErrorBanner error={op.error} />
        <Actions pending={op.isPending} error={op.error} submit="Record correction" onCancel={close} />
      </form>
    </Dialog>
  )
}
