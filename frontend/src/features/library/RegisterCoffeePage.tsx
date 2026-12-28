import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useContext, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { ApiError, errorMessage } from '../../api/client'
import { bags, coffees, photos, roasters } from '../../api/endpoints'
import type { CoffeeWrite, ResponseWarning } from '../../api/types'
import { Button, ButtonLink } from '../../components/Button'
import { Field } from '../../components/Field'
import { useToast } from '../../components/toast-context'
import { parseGramsToMg } from '../../lib/format'
import { fieldError, invalidateCatalog, invalidateInventory, ledgerErrorMessage } from '../../lib/hooks'
import { KEY_MISMATCH, OperationKey } from '../../lib/idempotency'
import { bagInputFrom, useBagFields } from '../inventory/bagFields'
import { PHOTO_TYPES, photoFileKind } from '../photos/photoRules'
import { AuthContext } from '../../auth/auth-context'
import { isLeaving } from '../../auth/session'
import { holdUpload } from '../photos/pendingUpload'
import { PhotoProblem } from '../photos/PhotoProblem'
import { problemCopy, uploadProblem, type ProblemKind } from '../photos/problemCopy'
import { bagProblems, coffeeProblems, headline, noteCaption, previewNotes, wantsBag } from './addCoffee'
import { CoffeeDatalists, ProvenanceFields, TastingNotesInput, YoursFields } from './CoffeeForm'
import { coffeeInput, emptyCoffee, type CoffeeErrors, type CoffeeValues } from './coffeeValues'
import { BagBasics, BagDetails, BagPreview, Disclosure, RoastSwatches } from './RegisterParts'
import './register.css'

type StepState = 'pending' | 'running' | 'done' | 'failed' | 'skipped'
type StepName = 'roaster' | 'coffee' | 'bag' | 'photo'
const STEP_LABEL: Record<StepName, string> = { roaster: 'New roaster', coffee: 'Coffee record', bag: 'Purchased bag', photo: 'Photo' }

/**
 * Registration is up to four separate requests. Each step's outcome is shown honestly:
 * a saved coffee is never rolled back because a later bag or photo step failed, and
 * retrying resumes from the first unfinished step (the bag reuses its idempotency key).
 */
export function RegisterCoffeePage() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { notify } = useToast()
  const [values, setValues] = useState<CoffeeValues>(emptyCoffee)
  const [newRoaster, setNewRoaster] = useState({ name: '', country: '' })
  const [errors, setErrors] = useState<CoffeeErrors>({})
  const bag = useBagFields()
  const [startingPurchaseDate] = useState(bag.values.purchased_on)
  const withBag = wantsBag(bag.values, startingPurchaseDate)
  const [noteDraft, setNoteDraft] = useState('')
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const roasterList = useQuery({ queryKey: ['roasters', 'all-names'], queryFn: () => roasters.list({ status: 'all', limit: 200 }), staleTime: 60_000 })
  const [bagErrors, setBagErrors] = useState<Record<string, string | undefined>>({})
  const [file, setFile] = useState<File | null>(null)
  const [refused, setRefused] = useState<{ kind: ProblemKind; file: File } | null>(null)
  const photoInput = useRef<HTMLInputElement>(null)
  const account = useContext(AuthContext)?.state.account.public_id

  const [steps, setSteps] = useState<Partial<Record<StepName, StepState>>>({})
  const [failure, setFailure] = useState<{ step: StepName; error: unknown } | null>(null)
  const [warnings, setWarnings] = useState<ResponseWarning[]>([])
  const [running, setRunning] = useState(false)
  const created = useRef<{ roasterId?: number; coffee?: CoffeeWrite }>({})
  const [savedCoffee, setSavedCoffee] = useState<CoffeeWrite | null>(null)
  const bagKey = useRef(new OperationKey())
  const unknownSince = useRef<Partial<Record<'roaster' | 'coffee', number>>>({})

  const set = (patch: Partial<CoffeeValues>) => setValues((v) => ({ ...v, ...patch }))
  const mark = (step: StepName, state: StepState) => setSteps((s) => ({ ...s, [step]: state }))
  const coffeeSaved = savedCoffee !== null

  function plan(): StepName[] {
    const p: StepName[] = []
    if (values.roaster_id === 'new') p.push('roaster')
    p.push('coffee')
    if (withBag) p.push('bag')
    if (file) p.push('photo')
    return p
  }

  /** After a lost response the create may have succeeded; adopt that record instead of duplicating it. */
  async function findCreated<T extends { id: number; name: string; created_at: string }>(
    step: 'roaster' | 'coffee', name: string, search: () => Promise<{ items: T[] }>,
  ): Promise<T | undefined> {
    const since = unknownSince.current[step]
    if (since === undefined) return undefined
    const { items } = await search()
    return items.find((x) => x.name === name && Date.parse(x.created_at) >= since - 120_000)
  }

  async function run(stepList: StepName[]) {
    setRunning(true)
    setFailure(null)
    let current: StepName = stepList[0]
    try {
      for (const step of stepList) {
        current = step
        if (steps[step] === 'done') continue
        mark(step, 'running')
        if (step === 'roaster' && created.current.roasterId === undefined) {
          const name = newRoaster.name.trim()
          const existing = await findCreated('roaster', name, () => roasters.list({ q: name, status: 'all', sort: '-created_at', limit: 20 }))
          const r = existing ?? (await roasters.create({ name, country: newRoaster.country.trim() || null }))
          created.current.roasterId = r.id
        }
        if (step === 'coffee' && !created.current.coffee) {
          const roasterId = values.roaster_id === 'new' ? created.current.roasterId ?? null : values.roaster_id ? Number(values.roaster_id) : null
          const name = values.name.trim()
          const existing = await findCreated('coffee', name, () => coffees.list({ q: name, status: 'all', sort: '-created_at', limit: 20 }))
          const c = existing ? { ...existing, warnings: [] } : await coffees.create(coffeeInput(values, roasterId))
          created.current.coffee = c
          setSavedCoffee(c)
          setWarnings(c.warnings)
        }
        if (step === 'bag') {
          const coffee = created.current.coffee!
          try {
            await bags.create(coffee.id, {
              ...bagInputFrom(bag.values),
              purchased_weight_mg: parseGramsToMg(bag.values.weight) ?? 0,
            }, bagKey.current.current())
          } catch (error) {
            // Mismatch = the earlier attempt with this key WAS recorded: the bag exists.
            if (!(error instanceof ApiError && error.code === KEY_MISMATCH)) throw error
          }
          bagKey.current.complete()
        }
        if (step === 'photo' && file) {
          try {
            await photos.upload(created.current.coffee!.id, file, { kind: 'package' })
          } catch (error) {
            // A retried upload whose first attempt did arrive: the photo is already stored.
            if (!(error instanceof ApiError && error.code === 'photo_duplicate')) throw error
          }
        }
        mark(step, 'done')
      }
      invalidateCatalog(qc)
      invalidateInventory(qc)
      notify('Coffee registered')
      navigate(`/coffees/${created.current.coffee!.id}`)
    } catch (error) {
      if ((current === 'roaster' || current === 'coffee') && error instanceof ApiError && error.retryable) {
        unknownSince.current[current] ??= Date.now()
      }
      mark(current, 'failed')
      setFailure({ step: current, error })
      invalidateCatalog(qc)
      // Signed out mid-upload: the photo waits for the sign-in and goes on from the coffee's page.
      if (current === 'photo' && file && account && !isLeaving() && uploadProblem(error) === 'signedOut') {
        const coffeeId = created.current.coffee!.id
        holdUpload({ account, coffeeId, file, outline: null, kind: 'package', bagId: '' })
        navigate(`/coffees/${coffeeId}`)
      }
    } finally {
      setRunning(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (running) return
    // Once the coffee is saved only an unsaved bag can still be wrong.
    const e = coffeeSaved ? {} : coffeeProblems(values, newRoaster.name)
    const be = withBag && steps.bag !== 'done' ? bagProblems(bag.values) : {}
    setErrors(e)
    setBagErrors(be)
    // A group closed earlier opens again if it still has a problem.
    setOpen((o) => Object.fromEntries(Object.entries(o).filter(([, isOpen]) => isOpen)))
    if (Object.values(e).some(Boolean) || Object.values(be).some(Boolean)) {
      requestAnimationFrame(() => document.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus())
      return
    }
    void run(plan())
  }

  const stepList = plan()
  const coffeeError = failure?.step === 'coffee' || failure?.step === 'roaster' ? failure.error : null
  const bagError = failure?.step === 'bag' ? failure.error : null
  const err = (k: keyof CoffeeValues) => errors[k] ?? fieldError(coffeeError, k)
  const problems = [...Object.values(errors), ...Object.values(bagErrors)].filter(Boolean).length
  const notes = previewNotes(values.tasting_notes, noteDraft)
  const roasterName = values.roaster_id === 'new'
    ? newRoaster.name
    : roasterList.data?.items.find((r) => String(r.id) === values.roaster_id)?.name ?? ''
  const fields = { v: values, set, errors, server: coffeeError }
  const bagProps = { v: bag.values, set: bag.set, errors: bagErrors, server: bagError }
  const coffeeLocked = coffeeSaved || running
  const bagLocked = running || steps.bag === 'done'

  /** A group with a problem in it opens by itself; it can still be closed. */
  const group = (id: string, invalid: boolean) => ({
    id: `add-${id}`,
    open: open[id] ?? invalid,
    onToggle: () => setOpen((o) => ({ ...o, [id]: !(o[id] ?? invalid) })),
  })
  const originKeys: (keyof CoffeeValues)[] = ['country', 'region', 'farm', 'producer', 'cooperative', 'lot', 'variety', 'process', 'process_detail', 'altitude_min_m', 'altitude_max_m', 'harvest_year', 'harvest_note', 'blend_description']
  const yoursKeys: (keyof CoffeeValues)[] = ['default_rest_days', 'repurchase', 'personal_notes', 'wishlist_note']
  const bagDetailInvalid = ['purchased_on', 'opened_on', 'rest_days', 'price', 'currency', 'notes']
    .some((k) => bagErrors[k] ?? fieldError(bagError, k))

  return (
    <div className="register">
      <BagPreview
        name={values.name}
        roaster={roasterName}
        notes={notes}
        weight={bag.values.weight}
        roastDate={bag.values.roast_date}
        openedOn={bag.values.opened_on}
      />
      <form className="register__form" onSubmit={submit} noValidate>
        <header>
          <h1>{headline(problems)}</h1>
          <p className="register__lede">Only the name is required. You can add the rest later.</p>
        </header>
        <CoffeeDatalists />

        <div className="register__essentials">
          <fieldset className="register__group register__identity" disabled={coffeeLocked}>
            <Field label="Coffee name" required error={err('name')}>
              <input className="input" maxLength={200} autoFocus value={values.name} onChange={(e) => set({ name: e.target.value })} />
            </Field>
            <Field label="Roaster" error={err('roaster_id')}>
              <select className="select" value={values.roaster_id} onChange={(e) => set({ roaster_id: e.target.value })}>
                <option value="">Not recorded</option>
                <option value="new">New roaster…</option>
                {roasterList.data?.items.map((r) => (
                  <option key={r.id} value={r.id} disabled={r.is_archived && String(r.id) !== values.roaster_id}>
                    {r.name}{r.is_archived ? ' (archived)' : ''}
                  </option>
                ))}
              </select>
            </Field>
            {values.roaster_id === 'new' && (
              <div className="register__pair">
                <Field label="New roaster name" required error={errors.new_roaster_name}>
                  <input className="input" maxLength={200} value={newRoaster.name} onChange={(e) => setNewRoaster({ ...newRoaster, name: e.target.value })} />
                </Field>
                <Field label="Roaster country">
                  <input className="input" maxLength={200} value={newRoaster.country} onChange={(e) => setNewRoaster({ ...newRoaster, country: e.target.value })} />
                </Field>
              </div>
            )}
          </fieldset>

          <fieldset className="register__group register__bag" disabled={bagLocked}>
            <BagBasics {...bagProps} />
          </fieldset>

          <fieldset className="register__group register__roast" disabled={coffeeLocked}>
            <RoastSwatches value={values.roast_level} onChange={(roast_level) => set({ roast_level })} error={err('roast_level')} />
          </fieldset>
        </div>

        <fieldset className="register__group" disabled={coffeeLocked}>
          <div className="field">
            <label className="field__label" htmlFor="tasting-notes">Notes on the bag</label>
            <TastingNotesInput id="tasting-notes" value={values.tasting_notes} onChange={(tasting_notes) => set({ tasting_notes })} onDraft={setNoteDraft} error={err('tasting_notes')} />
            <p className="field__hint" id="tasting-notes-hint">{noteCaption(notes[0])} Press Enter or comma after each note.</p>
            {err('tasting_notes') && <p className="field__error">{err('tasting_notes')}</p>}
          </div>
        </fieldset>

        <div>
          <Disclosure title="Where it was grown" summary="Country, farm, variety, process, altitude, harvest" action="Add origin"
            {...group('origin', originKeys.some((k) => err(k)))}>
            <fieldset className="register__group" disabled={coffeeLocked}>
              <ProvenanceFields {...fields} />
            </fieldset>
          </Disclosure>

          <Disclosure title="This bag" summary="Purchase and opening dates, price, photo" action="Add bag details"
            {...group('bag', bagDetailInvalid)}>
            <fieldset className="register__group" disabled={bagLocked}>
              <BagDetails {...bagProps} coffeeRestDays={values.default_rest_days ? Number(values.default_rest_days) : null} />
            </fieldset>
            <div className="field">
              <label className="field__label" htmlFor="bag-photo">Photo of the bag</label>
              <input
                ref={photoInput}
                id="bag-photo"
                type="file"
                accept={PHOTO_TYPES.join(',')}
                aria-describedby="bag-photo-hint"
                disabled={running || steps.photo === 'done'}
                onChange={(e) => {
                  const f = e.target.files?.[0] ?? null
                  const kind = f ? photoFileKind(f) : null
                  setRefused(f && kind ? { kind, file: f } : null)
                  setFile(kind ? null : f)
                  if (kind) e.target.value = ''
                }}
              />
              <p className="field__hint" id="bag-photo-hint">JPEG, PNG or WebP up to 10 MB. More photos can be added on the coffee’s page.</p>
              {refused && (
                <PhotoProblem
                  key={refused.file.name}
                  kind={refused.kind}
                  context={{ file: refused.file }}
                  onPrimary={() => photoInput.current?.click()}
                  onSecondary={() => setRefused(null)}
                />
              )}
            </div>
          </Disclosure>

          <Disclosure title="From the roaster" summary="Their roast wording and description" action="Add their words"
            {...group('roaster', Boolean(err('roaster_description')))}>
            <fieldset className="register__group" disabled={coffeeLocked}>
              <Field label="Roast level in their words" error={err('roast_level')}>
                <input className="input" list="dl-roasts" maxLength={200} value={values.roast_level} onChange={(e) => set({ roast_level: e.target.value })} />
              </Field>
              <Field label="Roaster description" error={err('roaster_description')}>
                <textarea className="textarea" rows={4} maxLength={5000} value={values.roaster_description} onChange={(e) => set({ roaster_description: e.target.value })} />
              </Field>
            </fieldset>
          </Disclosure>

          <Disclosure title="Yours" summary="Rest days, enjoyment, would you buy it again" action="Add your notes"
            {...group('yours', yoursKeys.some((k) => err(k)))}>
            <fieldset className="register__group" disabled={coffeeLocked}>
              <YoursFields {...fields} />
            </fieldset>
          </Disclosure>
        </div>

        {warnings.length > 0 && (
          <div className="form-banner form-banner--info" role="status">
            {warnings.map((w) => <p key={w.code}>{w.detail}</p>)}
          </div>
        )}

        {failure?.step === 'photo' && (
          <PhotoProblem
            kind="registerPartial"
            level="h2"
            context={{ coffeeName: savedCoffee!.name, hasBag: withBag }}
            pending={running}
            onPrimary={() => void run(plan())}
            onSecondary={() => navigate('/')}
          >
            {/* A file that can never be stored needs more than another try. */}
            {!['network', 'busy', 'server'].includes(uploadProblem(failure.error)) && (
              <p>{problemCopy(uploadProblem(failure.error), { file: file ?? undefined, message: errorMessage(failure.error) }).fix}</p>
            )}
          </PhotoProblem>
        )}

        {failure && failure.step !== 'photo' && (
          <div className="form-banner" role="alert">
            {coffeeSaved ? (
              <>
                <p><strong>The coffee was saved.</strong> The {STEP_LABEL[failure.step].toLowerCase()} step failed: {failure.step === 'bag' ? ledgerErrorMessage(failure.error) : errorMessage(failure.error)}</p>
                <p>Retry the remaining steps, or continue to the coffee and finish there.</p>
              </>
            ) : (
              <p>{failure.error instanceof ApiError && failure.error.kind === 'validation' ? 'Some fields need attention.' : errorMessage(failure.error)}</p>
            )}
          </div>
        )}

        {(running || failure) && (
          <ol className="steps" aria-label="Save progress">
            {stepList.map((step) => (
              <li key={step} data-state={steps[step] ?? 'pending'}>
                <span>{STEP_LABEL[step]}</span>
                <span>{({ pending: 'to do', running: 'saving…', done: 'saved', failed: 'failed', skipped: 'skipped' } as const)[steps[step] ?? 'pending']}</span>
              </li>
            ))}
          </ol>
        )}

        <div className="form-actions register__actions">
          <Button type="submit" variant="primary" pending={running}>
            {failure && coffeeSaved ? 'Retry remaining steps' : failure ? 'Try again' : 'Add coffee'}
          </Button>
          {coffeeSaved && !running ? (
            <ButtonLink to={`/coffees/${savedCoffee!.id}`}>Continue to the coffee</ButtonLink>
          ) : (
            <Link to="/library" className="btn btn--quiet">Cancel</Link>
          )}
        </div>
      </form>
    </div>
  )
}
