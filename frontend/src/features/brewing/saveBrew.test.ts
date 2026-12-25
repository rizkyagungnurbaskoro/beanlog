/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { describe, expect, it, vi } from 'vitest'
import type { Session, SessionComplete } from '../../api/brewing'
import { ApiError } from '../../api/client'
import { isUnresolved, newSaveProgress, saveBrew, type SaveApi } from './saveBrew'

const body: SessionComplete = { dose_mg: 15_000, water_mg: 250_000 }
const tasting = { enjoyment: 8 }
const offline = () => new ApiError(0, 'network_error', 'offline')
const session = (dose_mg = 15_000) => ({ id: 1, status: 'completed', dose_mg, deducted_mg: dose_mg, bag: { remaining_weight_mg: 83_800 }, review: null }) as unknown as Session

/** A server that records a completion once per key, and can lose the response. */
function server() {
  const state = { recorded: 0, stored: new Map<string, string>(), lose: 0 }
  const complete = vi.fn(async (_id: number, data: SessionComplete, key: string) => {
    const seen = state.stored.get(key)
    if (seen !== undefined && seen !== JSON.stringify(data)) throw new ApiError(422, 'idempotency_key_mismatch', 'mismatch')
    if (seen === undefined) { state.stored.set(key, JSON.stringify(data)); state.recorded += 1 }
    if (state.lose > 0) { state.lose -= 1; throw offline() }
    return { session: session(), bag_remaining_weight_mg: 83_800, inventory_event_ids: [1], warnings: [] }
  })
  const api = {
    complete,
    get: vi.fn(async () => session()),
    update: vi.fn(async () => session()),
    review: vi.fn(async () => ({ enjoyment: 8 })),
  } as unknown as SaveApi
  return { state, api, complete }
}

describe('saving a brew', () => {
  it('records it once when the response is lost and the person tries again', async () => {
    const { state, api, complete } = server()
    const progress = newSaveProgress()
    state.lose = 1
    await expect(saveBrew(api, progress, 1, body, tasting)).rejects.toThrow('offline')
    const result = await saveBrew(api, progress, 1, body, tasting)
    expect(state.recorded).toBe(1)
    expect(complete.mock.calls[0][2]).toBe(complete.mock.calls[1][2])
    expect(result.session.review).toEqual({ enjoyment: 8 })
    expect(api.update).not.toHaveBeenCalled()
  })

  it('does not complete again when only the tasting failed', async () => {
    const { api, complete } = server()
    vi.mocked(api.review).mockRejectedValueOnce(offline())
    const progress = newSaveProgress()
    await expect(saveBrew(api, progress, 1, body, tasting)).rejects.toThrow('offline')
    await saveBrew(api, progress, 1, { ...body, water_mg: 260_000 }, tasting)
    expect(complete).toHaveBeenCalledTimes(1)
    expect(api.update).toHaveBeenCalledWith(1, { water_mg: 260_000 })
  })

  it('keeps later edits, and says which dose stands, when the lost attempt had been recorded', async () => {
    const { state, api } = server()
    const progress = newSaveProgress()
    state.lose = 1
    await expect(saveBrew(api, progress, 1, body, null)).rejects.toThrow('offline')
    await saveBrew(api, progress, 1, { dose_mg: 16_000, water_mg: 260_000 }, tasting)
    expect(state.recorded).toBe(1)
    expect(progress.earlierDoseMg).toBe(15_000)
    expect(api.update).toHaveBeenCalledWith(1, { water_mg: 260_000 })
    expect(api.review).toHaveBeenCalledWith(1, tasting)
  })

  it('stores no review when the tasting is skipped', async () => {
    const { api } = server()
    await saveBrew(api, newSaveProgress(), 1, body, null)
    expect(api.review).not.toHaveBeenCalled()
  })

  it('tells a refusal from an unknown outcome', () => {
    expect(isUnresolved(offline())).toBe(true)
    expect(isUnresolved(new ApiError(503, 'busy', 'busy'))).toBe(true)
    expect(isUnresolved(new ApiError(500, 'x', 'x'))).toBe(true)
    expect(isUnresolved(new ApiError(409, 'session_already_completed', 'x'))).toBe(false)
    expect(isUnresolved(new ApiError(422, 'validation', 'x'))).toBe(false)
  })

  it('animates the bag only when motion is welcome', () => {
    const css = readFileSync(new URL('./saveBrew.css', import.meta.url), 'utf8')
    const still = css.replace(/@media \(prefers-reduced-motion: no-preference\) \{[\s\S]*?\n\}/, '').replace(/@keyframes bag-shrink \{[\s\S]*?\n\}/, '')
    expect(still).not.toMatch(/animation|transition/)
  })
})
