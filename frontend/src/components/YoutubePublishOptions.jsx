import { defaultIstSchedTomorrow, inputToScheduledAt, parseIstWallClock } from '../utils/istSchedule'

const PRIVACY_OPTIONS = [
  { id: 'public', label: 'Public' },
  { id: 'unlisted', label: 'Unlisted' },
  { id: 'private', label: 'Private' },
]

const SCHEDULED_VISIBILITY_HINT = 'This is not for scheduled videos.'

export function defaultYoutubePublishAt() {
  return defaultIstSchedTomorrow(9, 0)
}

export function youtubeScheduleError(timing, publishAt) {
  if (timing !== 'scheduled') return ''
  const when = parseIstWallClock(inputToScheduledAt(publishAt))
  if (!when) return 'Choose a YouTube schedule date and time.'
  if (when.getTime() <= Date.now()) return 'YouTube schedule time must be in the future.'
  return ''
}

export function youtubeUploadFields({ privacy, timing, publishAt }) {
  const scheduled = timing === 'scheduled'
  return {
    youtube_privacy: scheduled ? 'private' : privacy || 'public',
    youtube_timing: scheduled ? 'scheduled' : 'immediate',
    ...(scheduled ? { youtube_publish_at: inputToScheduledAt(publishAt) } : {}),
  }
}

export function youtubeSuccessMessage({ postToYT, timing, privacy }) {
  if (!postToYT) return 'Video posted.'
  if (timing === 'scheduled') return 'YouTube video scheduled.'
  if (privacy === 'unlisted') return 'YouTube video uploaded as unlisted.'
  if (privacy === 'private') return 'YouTube video uploaded as private.'
  return 'Video posted.'
}

export function youtubePublishButtonLabel({ postToYT, timing }) {
  if (postToYT && timing === 'scheduled') return 'Schedule Video'
  return 'Publish Video'
}

export default function YoutubePublishOptions({
  privacy,
  timing,
  publishAt,
  onPrivacy,
  onTiming,
  onPublishAt,
  disabled = false,
  showSocialNote = false,
  rounded = false,
}) {
  const scheduled = timing === 'scheduled'
  const radius = rounded ? '12px' : '0'

  return (
    <div className={`yt-publish-options${rounded ? ' is-rounded' : ''}`}>
      <strong>YouTube visibility</strong>
      <div className="yt-publish-choice-row">
        {PRIVACY_OPTIONS.map((option) => {
          const selected = scheduled ? option.id === 'private' : privacy === option.id
          return (
            <span
              key={option.id}
              className={`yt-publish-choice-wrap${scheduled ? ' is-locked' : ''}`}
              aria-label={scheduled ? SCHEDULED_VISIBILITY_HINT : undefined}
              data-hint={scheduled ? SCHEDULED_VISIBILITY_HINT : undefined}
            >
              <button
                type="button"
                className={`yt-publish-choice${selected ? ' is-on' : ''}`}
                style={{ borderRadius: radius }}
                disabled={disabled || scheduled}
                onClick={() => onPrivacy(option.id)}
              >
                {option.label}
              </button>
            </span>
          )
        })}
      </div>

      <strong>When should this go live?</strong>
      <div className="yt-publish-choice-row">
        <button
          type="button"
          className={`yt-publish-choice${timing === 'immediate' ? ' is-on' : ''}`}
          style={{ borderRadius: radius }}
          disabled={disabled}
          onClick={() => onTiming('immediate')}
        >
          Immediate
        </button>
        <button
          type="button"
          className={`yt-publish-choice${scheduled ? ' is-on' : ''}`}
          style={{ borderRadius: radius }}
          disabled={disabled}
          onClick={() => onTiming('scheduled')}
        >
          Scheduled
        </button>
      </div>

      {scheduled ? (
        <>
          <label className="yt-publish-time-label">
            Date and time (IST)
            <input
              type="datetime-local"
              className="form-control"
              value={publishAt}
              disabled={disabled}
              onChange={(event) => onPublishAt(event.target.value)}
              style={{ borderRadius: radius }}
            />
          </label>
          <p className="tracker-hint">
            Scheduled videos stay private until this time, then YouTube makes them public. The same link is saved now.
          </p>
        </>
      ) : null}

      {showSocialNote && scheduled ? (
        <p className="tracker-hint">Instagram and Facebook will post now. YouTube will go public at the scheduled time.</p>
      ) : null}
    </div>
  )
}
