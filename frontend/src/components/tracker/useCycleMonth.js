import { useCallback, useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  cycleAnchor,
  cycleBoardKey,
  cycleFromSearch,
  cycleIndex,
  formatCycleRange,
} from '../../utils/plans'
import { todayParts } from './trackerUtils'

export default function useCycleMonth(client) {
  const [searchParams, setSearchParams] = useSearchParams()
  const today = useMemo(() => todayParts(), [])
  const anchor = cycleAnchor(client)
  const currentIndex = cycleIndex(anchor, today.date)
  const index = cycleFromSearch(searchParams, client, today.date)
  const board = cycleBoardKey(anchor, index)

  const go = useCallback((nextIndex) => {
    const next = Math.max(1, Number(nextIndex) || 1)
    setSearchParams((prev) => {
      const params = new URLSearchParams(prev)
      params.set('cycle', String(next))
      params.delete('year')
      params.delete('month')
      params.delete('week')
      return params
    }, { replace: true })
  }, [setSearchParams])

  return {
    today,
    anchor,
    currentIndex,
    index,
    year: board.year,
    month: board.month,
    week: 0,
    rangeLabel: formatCycleRange(anchor, index),
    focusCardId: searchParams.get('card') || '',
    go,
    goPrev: () => go(index - 1),
    goNext: () => go(index + 1),
  }
}
