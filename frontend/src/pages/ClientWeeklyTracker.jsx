import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import Breadcrumbs from '../components/Breadcrumbs'
import TrackerDefaultEditor from '../components/tracker/TrackerDefaultEditor'
import TrackerMonthPicker from '../components/tracker/TrackerMonthPicker'
import TrackerViewSwitch from '../components/tracker/TrackerViewSwitch'
import TrackerWeekBoard from '../components/tracker/TrackerWeekBoard'
import useSnapCurrentWeek from '../components/tracker/useSnapCurrentWeek'
import {
  EMPTY_WEEK_SUMMARY,
  formatChipRange,
  isBeforeTrackerStart,
  monthLabel,
  onboardingWeekChip,
  weekRanges,
} from '../components/tracker/trackerUtils'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import { useUI } from '../context/UIContext'
import { isRosterEditor } from '../utils/clientHome'

function OnboardingWeekMark({ client }) {
  const chip = onboardingWeekChip(client)
  if (!chip) return null
  return (
    <span className="onboard-week-chip" title={chip.title}>
      {chip.label}
    </span>
  )
}

export default function ClientWeeklyTracker() {
  const { client, clientId } = useOutletContext()
  const { token, user } = useAuth()
  const isEditor = isRosterEditor(user)
  const isClient = user?.type === 'client'
  const { toast } = useUI()
  const { today, year, month, week, setYear, setMonth, setWeek, focusCardId } = useSnapCurrentWeek()
  const [weekSummaries, setWeekSummaries] = useState({})
  const loadedMonth = useRef('')

  const ranges = useMemo(
    () => weekRanges(year, month).filter((range) => !isBeforeTrackerStart(client, year, month, range.week)),
    [year, month, client],
  )

  useEffect(() => {
    if (!ranges.length) return
    if (ranges.some((range) => range.week === week)) return
    const last = ranges[ranges.length - 1].week
    setWeek(week > last ? last : ranges[0].week)
  }, [ranges, week, setWeek])

  const loadSummaries = useCallback(async (nextYear, nextMonth) => {
    if (!token || !clientId) return
    try {
      const result = await api.getWeeklyTrackerMonthSummary(token, clientId, nextYear, nextMonth)
      const map = {}
      for (const row of result.weeks || []) map[row.week] = row
      loadedMonth.current = `${nextYear}-${nextMonth}`
      setWeekSummaries(map)
    } catch (err) {
      toast(err.message, 'error')
    }
  }, [token, clientId, toast])

  useEffect(() => {
    loadSummaries(year, month)
  }, [year, month, loadSummaries])

  function handleBoardSummary(_clientId, nextWeek, summary) {
    if (loadedMonth.current !== `${year}-${month}`) return
    setWeekSummaries((prev) => ({ ...prev, [nextWeek]: summary }))
  }

  function applyMonth(nextYear, nextMonth) {
    setYear(nextYear)
    setMonth(nextMonth)
    const isCurrent = nextYear === today.year && nextMonth === today.month
    if (isCurrent) {
      setWeek(today.week)
      return
    }
    const goingBack = nextYear < year || (nextYear === year && nextMonth < month)
    const nextRanges = weekRanges(nextYear, nextMonth).filter(
      (range) => !isBeforeTrackerStart(client, nextYear, nextMonth, range.week),
    )
    if (!nextRanges.length) return
    setWeek(goingBack ? nextRanges[nextRanges.length - 1].week : nextRanges[0].week)
  }

  function shiftMonth(delta) {
    const date = new Date(year, month - 1 + delta, 1)
    applyMonth(date.getFullYear(), date.getMonth() + 1)
  }

  const isCurrentMonth = year === today.year && month === today.month
  const crumbs = isEditor
    ? [
        { label: 'Edit tracker', to: '/edit-tracker' },
        { label: client?.name || 'Assigned work', chip: <OnboardingWeekMark client={client} /> },
      ]
    : [
        { label: 'Clients', to: '/clients' },
        { label: client?.name || 'Client', to: `/clients/${clientId}`, chip: <OnboardingWeekMark client={client} /> },
        { label: 'Default trackers' },
      ]

  return (
    <div className="weekly-tracker-page">
      <header className="content-header">
        <div className="greeting">
          <Breadcrumbs items={crumbs} />
          {isEditor ? null : <TrackerViewSwitch clientId={clientId} />}
          <div className="tracker-month-nav">
            <h1>{monthLabel(year, month)}</h1>
            <div className="tracker-month-tools">
              <div className="tracker-month-switch">
                <button type="button" className="tracker-month-step" onClick={() => shiftMonth(-1)} aria-label="Previous month">
                  <i className="fa-solid fa-chevron-left" />
                </button>
                <TrackerMonthPicker year={year} month={month} onSelect={applyMonth} />
                <button type="button" className="tracker-month-step" onClick={() => shiftMonth(1)} aria-label="Next month">
                  <i className="fa-solid fa-chevron-right" />
                </button>
              </div>
              <TrackerDefaultEditor client={client} clientId={clientId} />
            </div>
          </div>
          <p>
            {isClient
              ? 'Status of your videos. Record your voice when a script is ready, and review the cut when it is shared.'
              : `Today is ${today.date.toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}. Every move is stamped with who made it.`}
          </p>
        </div>
      </header>

      {!ranges.length ? (
        <p className="text-muted">
          Tracker starts in{' '}
          {client?.tracker_start_year
            ? `${monthLabel(client.tracker_start_year, client.tracker_start_month)} · week ${client.tracker_start_week}`
            : 'the selected start week'}
          . Pick that month to see cards.
        </p>
      ) : (
        <>
          <div className="tracker-week-row">
            {ranges.map((range) => {
              const summary = weekSummaries[range.week] || EMPTY_WEEK_SUMMARY
              const isNow = isCurrentMonth && today.week === range.week
              return (
                <button
                  type="button"
                  key={range.week}
                  className={`tracker-week-chip${week === range.week ? ' is-active' : ''}`}
                  onClick={() => setWeek(range.week)}
                >
                  <div className="tracker-week-chip-top">
                    <strong>Week {range.week}</strong>
                    {isNow ? <span className="tracker-now">NOW</span> : null}
                  </div>
                  <small>{formatChipRange(year, month, range.start, range.end)}</small>
                  <em>{`${summary.out}/${summary.total} out`}</em>
                </button>
              )
            })}
          </div>
          <TrackerWeekBoard
            clientId={clientId}
            client={client}
            year={year}
            month={month}
            week={week}
            focusCardId={focusCardId}
            onSummaryChange={handleBoardSummary}
          />
        </>
      )}
    </div>
  )
}
