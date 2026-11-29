import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { ApiError, errorMessage } from '../../api/client'
import { bags, coffees, photos, roasters } from '../../api/endpoints'
import type { CoffeeWrite, ResponseWarning } from '../../api/types'
import { Button, ButtonLink } from '../../components/Button'
import { PageHeader } from '../../components/Layout'
import { useToast } from '../../components/toast-context'
import { parseGramsToMg } from '../../lib/format'
import { invalidateCatalog, invalidateInventory, ledgerErrorMessage } from '../../lib/hooks'
import { KEY_MISMATCH, OperationKey } from '../../lib/idempotency'
import { BagFieldsForm } from '../inventory/BagDialogs'
import { bagFieldErrors, bagInputFrom, useBagFields } from '../inventory/bagFields'
import { PHOTO_TYPES, photoFileProblem } from '../photos/photoRules'
import { CoffeeFields } from './CoffeeForm'
import { coffeeInput, emptyCoffee, validateCoffee, type CoffeeErrors, type CoffeeValues } from './coffeeValues'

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
  const [withBag, setWithBag] = useState(false)
  const bag = useBagFields()
  const [bagErrors, setBagErrors] = useState<Record<string, string | undefined>>({})
  const [file, setFile] = useState<File | null>(null)
  const [fileProblem, setFileProblem] = useState<string | null>(null)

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
    } finally {
      setRunning(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (running) return
    if (coffeeSaved) return void run(plan())
    const e = validateCoffee(values)
    if (values.roaster_id === 'new' && !newRoaster.name.trim()) e.new_roaster_name = 'Name the new roaster, or choose an existing one.'
    const be = withBag ? bagFieldErrors(bag.values, { requireWeight: true }) : {}
    setErrors(e)
    setBagErrors(be)
    if (Object.values(e).some(Boolean) || Object.values(be).some(Boolean)) {
      requestAnimationFrame(() => document.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus())
      return
    }
    void run(plan())
  }

  const stepList = plan()
  const coffeeError = failure?.step === 'coffee' || failure?.step === 'roaster' ? failure.error : null
  const bagError = failure?.step === 'bag' ? failure.error : null

  return (
    <>
      <PageHeader eyebrow="Coffee library" title="Register a coffee">
        Start with what is on the bag. You can complete provenance, notes and photos at any time.
      </PageHeader>
      <form className="register" onSubmit={submit} noValidate>
        <div>
          <fieldset disabled={coffeeSaved || running} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
            <CoffeeFields
              v={values}
              set={set}
              errors={errors}
              server={coffeeError}
              allowNewRoaster
              newRoaster={newRoaster}
              setNewRoaster={setNewRoaster}
            />
          </fieldset>

          <section className="form-section">
            <div className="form-section__head">
              <h2>A bag you bought</h2>
              <p>Optional. Register the physical bag now to start tracking stock and resting.</p>
            </div>
            <label className="check">
              <input type="checkbox" checked={withBag} disabled={running || steps.bag === 'done'} onChange={(e) => setWithBag(e.target.checked)} />
              Register a purchased bag with this coffee
            </label>
            {withBag && (
              <fieldset disabled={running || steps.bag === 'done'} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
                <BagFieldsForm
                  v={bag.values}
                  set={bag.set}
                  errors={bagErrors}
                  server={bagError}
                  coffeeRestDays={values.default_rest_days ? Number(values.default_rest_days) : null}
                  requireWeight
                />
              </fieldset>
            )}
          </section>

          <section className="form-section">
            <div className="form-section__head">
              <h2>Photo of the bag</h2>
              <p>Optional. JPEG, PNG or WebP up to 10 MB. More photos can be added on the coffee’s page.</p>
            </div>
            <input
              type="file"
              accept={PHOTO_TYPES.join(',')}
              aria-label="Photo of the bag"
              disabled={running || steps.photo === 'done'}
              onChange={(e) => {
                const f = e.target.files?.[0] ?? null
                const p = f ? photoFileProblem(f) : null
                setFileProblem(p)
                setFile(p ? null : f)
              }}
            />
            {fileProblem && <p className="field__error" role="alert">{fileProblem}</p>}
          </section>

          {warnings.length > 0 && (
            <div className="form-banner form-banner--info" role="status">
              {warnings.map((w) => <p key={w.code}>{w.detail}</p>)}
            </div>
          )}

          {failure && (
            <div className="form-banner" role="alert" style={{ marginTop: 16 }}>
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

          <div className="form-actions">
            <Button type="submit" variant="primary" pending={running}>
              {failure && coffeeSaved ? 'Retry remaining steps' : failure ? 'Try again' : 'Register coffee'}
            </Button>
            {coffeeSaved && !running ? (
              <ButtonLink to={`/coffees/${savedCoffee!.id}`}>Continue to the coffee</ButtonLink>
            ) : (
              <Link to="/library" className="btn btn--quiet">Cancel</Link>
            )}
          </div>
        </div>

        <aside className="register__aside" aria-label="What will be saved">
          <p className="label">Will be saved as</p>
          <ol className="steps">
            {stepList.map((step) => (
              <li key={step} data-state={steps[step] ?? 'pending'}>
                <span>{STEP_LABEL[step]}</span>
                <span>{({ pending: 'to do', running: 'saving…', done: 'saved', failed: 'failed', skipped: 'skipped' } as const)[steps[step] ?? 'pending']}</span>
              </li>
            ))}
          </ol>
          <p>Each step is a separate save. If a later step fails, earlier ones stay saved and you can retry.</p>
        </aside>
      </form>
    </>
  )
}
