import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { ApiError, errorMessage } from '../../api/client'
import { coffees, roasters } from '../../api/endpoints'
import { Button, ButtonLink } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Icon, PageHeader } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { invalidateCatalog } from '../../lib/hooks'
import { CoffeeCard } from '../library/CoffeeCard'
import '../library/library.css'

export function RoasterDetailPage() {
  const id = Number(useParams().roasterId)
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { notify } = useToast()
  const valid = Number.isInteger(id) && id > 0
  const roaster = useQuery({ queryKey: ['roaster', id], queryFn: () => roasters.get(id), enabled: valid })
  const list = useQuery({ queryKey: ['coffees', { roaster: id }], queryFn: () => coffees.list({ roaster_id: id, status: 'all', limit: 200, sort: 'name' }), enabled: valid })
  const [confirm, setConfirm] = useState(false)

  const toggle = useMutation({
    mutationFn: (patch: { is_favorite?: boolean; archive?: boolean }) =>
      patch.archive === undefined ? roasters.update(id, { is_favorite: patch.is_favorite }) : patch.archive ? roasters.archive(id) : roasters.restore(id),
    onSuccess: () => invalidateCatalog(qc),
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  const remove = useMutation({
    mutationFn: () => roasters.remove(id),
    onSuccess: () => {
      invalidateCatalog(qc)
      notify('Roaster deleted')
      navigate('/roasters')
    },
  })

  if (!valid) return <EmptyState title="This roaster does not exist" />
  if (roaster.isPending) return <LoadingRows rows={4} />
  if (roaster.isError) return <ErrorState error={roaster.error} onRetry={() => void roaster.refetch()} />
  const r = roaster.data
  const coffeeCount = list.data?.total ?? 0

  return (
    <>
      <PageHeader
        eyebrow={`Roaster${r.is_archived ? ' · Archived' : ''}`}
        title={r.name}
        actions={
          <>
            <button type="button" className="icon-btn" aria-pressed={r.is_favorite} aria-label={r.is_favorite ? 'Remove from favorite roasters' : 'Mark as favorite roaster'} onClick={() => toggle.mutate({ is_favorite: !r.is_favorite })}>
              <Icon name="heart" filled={r.is_favorite} />
            </button>
            <ButtonLink to={`/roasters/${r.id}/edit`}>Edit</ButtonLink>
          </>
        }
      >
        {[r.city, r.country].filter(Boolean).join(', ') || 'Location not recorded'}
        {r.website && (
          <> · <a className="link" href={r.website} target="_blank" rel="noopener noreferrer">{r.website.replace(/^https?:\/\//, '')}</a></>
        )}
      </PageHeader>
      <div className="stack">
        {r.notes && <p className="prose">{r.notes}</p>}
        <section className="record-block" aria-labelledby="rc-h">
          <div className="record-block__head">
            <h2 id="rc-h">Coffees</h2>
            {!r.is_archived && <ButtonLink to="/library/new" size="sm">Register a coffee</ButtonLink>}
          </div>
          {list.isPending ? <LoadingRows rows={2} /> : list.isError ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : list.data.items.length === 0 ? (
            <p className="muted">No coffees from this roaster yet.</p>
          ) : (
            <ul className="catalogue">{list.data.items.map((c) => <li key={c.id}><CoffeeCard coffee={c} /></li>)}</ul>
          )}
        </section>
        <section className="record-block" aria-labelledby="rm-h">
          <div className="record-block__head"><h2 id="rm-h">Manage</h2></div>
          <div className="filters__toggles">
            <Button pending={toggle.isPending && toggle.variables?.archive !== undefined} onClick={() => toggle.mutate({ archive: !r.is_archived })}>
              {r.is_archived ? 'Restore roaster' : 'Archive roaster'}
            </Button>
            {list.isSuccess && coffeeCount === 0 ? (
              <Button variant="danger" onClick={() => { remove.reset(); setConfirm(true) }}>Delete roaster</Button>
            ) : (
              <span className="muted" style={{ fontSize: 'var(--text-sm)' }}>
                A roaster with coffees can be archived but not deleted. Archiving hides it from new registrations; its coffees stay as they are.
              </span>
            )}
          </div>
        </section>
      </div>
      <Dialog open={confirm} title={`Delete ${r.name}?`} description="This removes the roaster permanently." onClose={() => setConfirm(false)} busy={remove.isPending}>
        {remove.isError && (
          <p className="form-banner">{remove.error instanceof ApiError && remove.error.code === 'roaster_has_coffees' ? 'This roaster still has coffees. Archive it instead.' : errorMessage(remove.error)}</p>
        )}
        <div className="dialog__actions">
          <Button variant="quiet" onClick={() => setConfirm(false)} disabled={remove.isPending}>Keep it</Button>
          <Button variant="danger-solid" pending={remove.isPending} onClick={() => remove.mutate()}>Delete permanently</Button>
        </div>
      </Dialog>
    </>
  )
}
