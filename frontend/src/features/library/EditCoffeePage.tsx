import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { errorMessage } from '../../api/client'
import { coffees } from '../../api/endpoints'
import type { Coffee } from '../../api/types'
import { Button } from '../../components/Button'
import { PageHeader } from '../../components/Layout'
import { ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { catalogueNumber } from '../../lib/format'
import { invalidateCatalog } from '../../lib/hooks'
import { CoffeeFields } from './CoffeeForm'
import { coffeeInput, validateCoffee, valuesFromCoffee, type CoffeeErrors } from './coffeeValues'

function EditForm({ coffee }: { coffee: Coffee }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { notify } = useToast()
  const [values, setValues] = useState(() => valuesFromCoffee(coffee))
  const [errors, setErrors] = useState<CoffeeErrors>({})
  const save = useMutation({
    mutationFn: () => coffees.update(coffee.id, coffeeInput(values, values.roaster_id ? Number(values.roaster_id) : null)),
    onSuccess: (updated) => {
      invalidateCatalog(qc)
      notify(updated.warnings.length ? `Saved. ${updated.warnings[0].detail}` : 'Changes saved')
      navigate(`/coffees/${coffee.id}`)
    },
  })
  function submit(event: FormEvent) {
    event.preventDefault()
    const e = validateCoffee(values)
    setErrors(e)
    if (Object.values(e).some(Boolean)) {
      requestAnimationFrame(() => document.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus())
      return
    }
    save.mutate()
  }
  return (
    <form onSubmit={submit} noValidate>
      <fieldset disabled={save.isPending} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
        <CoffeeFields v={values} set={(p) => setValues((v) => ({ ...v, ...p }))} errors={errors} server={save.error} />
      </fieldset>
      {save.isError && <p className="form-banner" role="alert">{errorMessage(save.error)}</p>}
      <div className="form-actions">
        <Button type="submit" variant="primary" pending={save.isPending}>Save changes</Button>
        <Link to={`/coffees/${coffee.id}`} className="btn btn--quiet">Cancel</Link>
      </div>
    </form>
  )
}

export function EditCoffeePage() {
  const id = Number(useParams().coffeeId)
  const coffee = useQuery({ queryKey: ['coffee', id], queryFn: () => coffees.get(id), enabled: id > 0, staleTime: 0 })
  if (coffee.isPending) return <LoadingRows rows={6} label="Loading coffee" />
  if (coffee.isError) return <ErrorState error={coffee.error} onRetry={() => void coffee.refetch()} />
  return (
    <>
      <PageHeader eyebrow={catalogueNumber(coffee.data.id)} title={`Edit ${coffee.data.name}`} />
      <EditForm key={coffee.data.updated_at} coffee={coffee.data} />
    </>
  )
}
