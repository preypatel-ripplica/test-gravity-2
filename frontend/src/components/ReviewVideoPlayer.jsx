import { forwardRef, useEffect, useRef, useState } from 'react'
import HighQualityVideo from './HighQualityVideo'

function formatClock(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const mins = Math.floor(total / 60)
  const secs = total % 60
  return `${mins}:${String(secs).padStart(2, '0')}`
}

const ReviewVideoPlayer = forwardRef(function ReviewVideoPlayer({ src, onTimeUpdate }, forwardedRef) {
  const wrapRef = useRef(null)
  const videoRef = useRef(null)
  const hideTimer = useRef(0)
  const [playing, setPlaying] = useState(false)
  const [current, setCurrent] = useState(0)
  const [duration, setDuration] = useState(0)
  const [muted, setMuted] = useState(false)
  const [chrome, setChrome] = useState(true)

  function setVideoRef(node) {
    videoRef.current = node
    if (typeof forwardedRef === 'function') forwardedRef(node)
    else if (forwardedRef) forwardedRef.current = node
  }

  function showChrome() {
    setChrome(true)
    window.clearTimeout(hideTimer.current)
    const video = videoRef.current
    if (video && !video.paused) {
      hideTimer.current = window.setTimeout(() => setChrome(false), 2200)
    }
  }

  useEffect(() => () => window.clearTimeout(hideTimer.current), [])

  function togglePlay() {
    const video = videoRef.current
    if (!video) return
    if (video.paused) {
      video.play()?.catch(() => {})
    } else {
      video.pause()
    }
    showChrome()
  }

  function seekTo(next) {
    const video = videoRef.current
    if (!video) return
    const length = Number(video.duration) || duration || 0
    video.currentTime = Math.max(0, Math.min(length, next))
    showChrome()
  }

  function toggleMute() {
    const video = videoRef.current
    if (!video) return
    video.muted = !video.muted
    setMuted(video.muted)
    showChrome()
  }

  function toggleFullscreen() {
    const wrap = wrapRef.current
    const video = videoRef.current
    if (document.fullscreenElement) {
      document.exitFullscreen?.()
      return
    }
    if (wrap?.requestFullscreen) wrap.requestFullscreen()
    else video?.webkitEnterFullscreen?.()
    showChrome()
  }

  const progress = duration > 0 ? Math.min(100, (current / duration) * 100) : 0

  return (
    <div
      ref={wrapRef}
      className={`review-player${playing ? ' is-playing' : ''}${chrome ? ' is-chrome' : ''}`}
      onMouseMove={showChrome}
      onMouseLeave={() => playing && setChrome(false)}
    >
      <HighQualityVideo
        ref={setVideoRef}
        src={src}
        controls={false}
        disablePictureInPicture
        disableRemotePlayback
        onPlay={() => {
          setPlaying(true)
          showChrome()
        }}
        onPause={() => {
          setPlaying(false)
          setChrome(true)
        }}
        onLoadedMetadata={(event) => setDuration(event.currentTarget.duration || 0)}
        onDurationChange={(event) => setDuration(event.currentTarget.duration || 0)}
        onTimeUpdate={(event) => {
          const time = event.currentTarget.currentTime || 0
          setCurrent(time)
          onTimeUpdate?.(event)
        }}
        onClick={togglePlay}
      />
      {!playing ? (
        <button type="button" className="review-player-bigplay" onClick={togglePlay} aria-label="Play">
          <i className="fa-solid fa-play" aria-hidden="true" />
        </button>
      ) : null}
      <div className="review-player-bar">
        <button type="button" className="review-player-btn" onClick={togglePlay} aria-label={playing ? 'Pause' : 'Play'}>
          <i className={`fa-solid ${playing ? 'fa-pause' : 'fa-play'}`} aria-hidden="true" />
        </button>
        <span className="review-player-time">{formatClock(current)}</span>
        <input
          className="review-player-seek"
          type="range"
          min="0"
          max={Math.max(duration, 0.01)}
          step="0.1"
          value={Math.min(current, duration) || 0}
          aria-label="Seek"
          style={{ '--review-progress': `${progress}%` }}
          onChange={(event) => seekTo(Number(event.target.value))}
        />
        <span className="review-player-time">{formatClock(duration)}</span>
        <button type="button" className="review-player-btn" onClick={toggleMute} aria-label={muted ? 'Unmute' : 'Mute'}>
          <i className={`fa-solid ${muted ? 'fa-volume-xmark' : 'fa-volume-high'}`} aria-hidden="true" />
        </button>
        <button type="button" className="review-player-btn" onClick={toggleFullscreen} aria-label="Full screen">
          <i className="fa-solid fa-expand" aria-hidden="true" />
        </button>
      </div>
    </div>
  )
})

export default ReviewVideoPlayer
