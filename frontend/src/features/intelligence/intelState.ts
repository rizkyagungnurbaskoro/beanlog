import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router'
import type { Range } from '../../api/intelligence'
import { todayISO } from '../../lib/format'

export type Preset = 'all' | '30' | '90' | 'year' | 'custom'
export const PRESETS: { value: Preset; label: string }[] = [
  { value: 'all', label: 'All time' }, { value: '30', label: 'Last 30 days' }, { value: '90', label: 'Last 90 days' },
  { value: 'year', label: 'This year' }, { value: 'custom', label: 'Custom range' },
]

function shift(iso: string, days: number): string {
  const [y, m, d] = iso.split('-').map(Number)
  return todayISO(new Date(y, m - 1, d + days))
}

export function rangeFor(preset: Preset, from: string, to: string, today = todayISO()): Range {
  if (preset === '30') return { date_from: shift(today, -29), date_to: today }
  if (preset === '90') return { date_from: shift(today, -89), date_to: today }
  if (preset === 'year') return { date_from: `${today.slice(0, 4)}-01-01`, date_to: today }
  if (preset === 'custom') return { date_from: from || undefined, date_to: to || undefined }
  return {}
}

export function useRange() {
  const [params, setParams] = useSearchParams()
  const preset = ((params.get('range') as Preset | null) ?? 'all') as Preset
  const from = params.get('from') ?? ''
  const to = params.get('to') ?? ''
  const invalid = preset === 'custom' && from !== '' && to !== '' && from > to
  const range = invalid ? {} : rangeFor(preset, from, to)
  const set = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) { if (v) next.set(k, v); else next.delete(k) }
    setParams(next, { replace: true })
  }
  return { preset, from, to, invalid, range, set }
}

export function useIntel<T>(key: unknown[], fn: () => Promise<T>) {
  return useQuery({ queryKey: ['intel', ...key], queryFn: fn, staleTime: 0 })
}

export function monthLabel(m: string): string {
  const [y, mo] = m.split('-').map(Number)
  return new Date(y, mo - 1, 1).toLocaleDateString(undefined, { month: 'short', year: '2-digit' })
}

export function mean1(v: number | null): string { return v === null ? '—' : v.toFixed(1) }
