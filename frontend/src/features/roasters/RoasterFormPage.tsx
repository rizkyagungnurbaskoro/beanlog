import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { errorMessage } from '../../api/client'
import { roasters } from '../../api/endpoints'
import type { Roaster, RoasterInput } from '../../api/types'
import { Button } from '../../components/Button'
import { Field } from '../../components/Field'
import { PageHeader } from '../../components/Layout'
import { ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { fieldError, invalidateCatalog } from '../../lib/hooks'

function RoasterForm({ roaster }: { roaster?: Roaster }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { notify } = useToast()
  const [v, setV] = useState({
    name: roaster?.name ?? '', country: roaster?.country ?? '', city: roaster?.city ?? '',
    website: roaster?.website ?? '', notes: roaster?.notes ?? '', is_favorite: roaster?.is_favorite ?? false,
  })
  const [errors, setErrors] = useState<Record<string, string | undefined>>({})
  const save = useMutation({
    mutationFn: (input: RoasterInput) => (roaster ? roasters.update(roaster.id, input) : roasters.create(input)),
    onSuccess: (r) => {
      invalidateCatalog(qc)
      notify(r.warnings.length ? `Saved. ${r.warnings[0].detail}` : roaster ? 'Roaster saved' : 'Roaster added')
      navigate(`/roasters/${r.id}`)
    },
  })
  const t = (x: string) => (x.trim() ? x.trim() : null)
  function submit(event: FormEvent) {
    event.preventDefault()
    const e: Record<string, string | undefined> = {
      name: v.name.trim() ? undefined : 'Give the roaster a name.',
      website: v.website.trim() && !/^https?:\/\/\S+$/i.test(v.website.trim()) ? 'Use a full web address starting with http:// or https://' : undefined,
    }
    setErrors(e)
    if (Object.values(e).some(Boolean)) return
    save.mutate({ name: v.name.trim(), country: t(v.country), city: t(v.city), website: t(v.website), notes: t(v.notes), is_favorite: v.is_favorite })
  }
  const err = (k: string) => errors[k] ?? fieldError(save.error, k)
  return (
    <form onSubmit={submit} noValidate>
      <fieldset disabled={save.isPending} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }} className="stack">
        <div className="form-grid form-grid--2">
          <Field label="Name" required error={err('name')}><input className="input" autoFocus maxLength={200} value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} /></Field>
          <Field label="Website" error={err('website')}><input className="input" type="url" maxLength={500} value={v.website} onChange={(e) => setV({ ...v, website: e.target.value })} /></Field>
          <Field label="City" error={err('city')}><input className="input" maxLength={200} value={v.city} onChange={(e) => setV({ ...v, city: e.target.value })} /></Field>
          <Field label="Country" error={err('country')}><input className="input" maxLength={200} value={v.country} onChange={(e) => setV({ ...v, country: e.target.value })} /></Field>
          <Field label="Notes" className="span-all" error={err('notes')}><textarea className="textarea" rows={3} maxLength={5000} value={v.notes} onChange={(e) => setV({ ...v, notes: e.target.value })} /></Field>
        </div>
        <label className="check"><input type="checkbox" checked={v.is_favorite} onChange={(e) => setV({ ...v, is_favorite: e.target.checked })} /> Favorite roaster</label>
      </fieldset>
      {save.isError && <p className="form-banner" role="alert" style={{ marginTop: 16 }}>{errorMessage(save.error)}</p>}
      <div className="form-actions" style={{ marginTop: 24 }}>
        <Button type="submit" variant="primary" pending={save.isPending}>{roaster ? 'Save changes' : 'Add roaster'}</Button>
        <Link to={roaster ? `/roasters/${roaster.id}` : '/roasters'} className="btn btn--quiet">Cancel</Link>
      </div>
    </form>
  )
}

export function RoasterFormPage() {
  const param = useParams().roasterId
  const id = param ? Number(param) : null
  const roaster = useQuery({ queryKey: ['roaster', id], queryFn: () => roasters.get(id!), enabled: id !== null, staleTime: 0 })
  if (id === null) {
    return (
      <>
        <PageHeader eyebrow="Roasters" title="Add a roaster" />
        <RoasterForm />
      </>
    )
  }
  if (roaster.isPending) return <LoadingRows rows={4} />
  if (roaster.isError) return <ErrorState error={roaster.error} onRetry={() => void roaster.refetch()} />
  return (
    <>
      <PageHeader eyebrow="Roasters" title={`Edit ${roaster.data.name}`} />
      <RoasterForm key={roaster.data.updated_at} roaster={roaster.data} />
    </>
  )
}
