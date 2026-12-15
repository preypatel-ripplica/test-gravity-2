import { useOutletContext } from 'react-router-dom'
import { isMonthlyPlan } from '../utils/plans'
import ClientMonthlyTracker from './ClientMonthlyTracker'
import ClientWeeklyTracker from './ClientWeeklyTracker'

export default function ClientTrackerPage() {
  const { client } = useOutletContext()
  if (isMonthlyPlan(client)) return <ClientMonthlyTracker />
  return <ClientWeeklyTracker />
}
