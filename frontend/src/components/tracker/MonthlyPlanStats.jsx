import { formatDayMonth } from './trackerUtils'

export default function MonthlyPlanStats({ onboardingDate, verificationDate, total, ideal, completed, process }) {
  return (
    <div className="tracker-month-stats">
      <div className="all-tracker-month-dates">
        <div className="is-onboarding">
          <span>Onboarding</span>
          <strong>{formatDayMonth(onboardingDate)}</strong>
        </div>
        <div className="is-verification">
          <span>Verification</span>
          <strong>{verificationDate ? formatDayMonth(verificationDate) : 'Pending'}</strong>
        </div>
      </div>
      <div className="tracker-month-metrics is-four">
        <div className="is-total"><span>Total</span><strong>{total}</strong></div>
        <div className="is-ideal"><span>Ideal</span><strong>{ideal}</strong></div>
        <div className="is-completed"><span>Completed</span><strong>{completed}</strong></div>
        <div className="is-process"><span>Process</span><strong>{process}</strong></div>
      </div>
    </div>
  )
}
