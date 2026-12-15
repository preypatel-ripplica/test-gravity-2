import { useOutletContext } from 'react-router-dom'
import Breadcrumbs from '../components/Breadcrumbs'
import CycleMonthPicker from '../components/tracker/CycleMonthPicker'
import TrackerDefaultEditor from '../components/tracker/TrackerDefaultEditor'
import TrackerViewSwitch from '../components/tracker/TrackerViewSwitch'
import TrackerWeekBoard from '../components/tracker/TrackerWeekBoard'
import useCycleMonth from '../components/tracker/useCycleMonth'
import { useAuth } from '../context/AuthContext'
import { isRosterEditor } from '../utils/clientHome'

export default function ClientMonthlyTracker() {
  const { client, clientId } = useOutletContext()
  const { user } = useAuth()
  const isEditor = isRosterEditor(user)
  const cycle = useCycleMonth(client)

  const crumbs = isEditor
    ? [{ label: 'Edit tracker', to: '/edit-tracker' }, { label: client?.name || 'Assigned work' }]
    : [
        { label: 'Clients', to: '/clients' },
        { label: client?.name || 'Client', to: `/clients/${clientId}` },
        { label: 'Default trackers' },
      ]

  return (
    <div className="weekly-tracker-page">
      <header className="content-header">
        <div className="greeting">
          <Breadcrumbs items={crumbs} />
          {isEditor ? null : <TrackerViewSwitch clientId={clientId} />}
          <div className="tracker-month-nav">
            <h1>Month {cycle.index}</h1>
            <div className="tracker-month-tools">
              <div className="tracker-month-switch">
                <button
                  type="button"
                  className="tracker-month-step"
                  onClick={cycle.goPrev}
                  aria-label="Previous month"
                  disabled={cycle.index <= 1}
                >
                  <i className="fa-solid fa-chevron-left" />
                </button>
                <CycleMonthPicker
                  index={cycle.index}
                  currentIndex={cycle.currentIndex}
                  anchor={cycle.anchor}
                  onSelect={cycle.go}
                />
                <button
                  type="button"
                  className="tracker-month-step"
                  onClick={cycle.goNext}
                  aria-label="Next month"
                >
                  <i className="fa-solid fa-chevron-right" />
                </button>
              </div>
              <TrackerDefaultEditor client={client} clientId={clientId} />
            </div>
          </div>
          {cycle.rangeLabel ? <p>{cycle.rangeLabel}</p> : null}
        </div>
      </header>
      <TrackerWeekBoard
        clientId={clientId}
        client={client}
        year={cycle.year}
        month={cycle.month}
        week={cycle.week}
        focusCardId={cycle.focusCardId}
      />
    </div>
  )
}
