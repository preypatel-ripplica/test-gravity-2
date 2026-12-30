import { forwardRef, useEffect, useRef, useState } from 'react'
import HighQualityVideo from './HighQualityVideo'

const BUFFER_AHEAD_SEC = 15

function formatClock(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const mins = Math.floor(total / 60)
  const secs = total % 60
  return `${mins}:${String(secs).padStart(2, '0')}`
}

function bufferedAheadSeconds(video, fromTime) {
  if (!video) return 0
  const time = Number.isFinite(fromTime) ? fromTime : Number(video.currentTime) || 0
  const ranges = video.buffered
  if (!ranges || ranges.length === 0) return 0
  for (let index = 0; index < ranges.length; index += 1) {
    const start = ranges.start(index)
    const end = ranges.end(index)
    if (time + 0.05 >= start && time <= end + 0.05) {
      return Math.max(0, end - time)
    }
  }
  return 0
}

function requiredAheadSeconds(video, fromTime) {
  const duration = Number(video?.duration)
  const time = Number.isFinite(fromTime) ? fromTime : Number(video?.currentTime) || 0
  if (!Number.isFinite(duration) || duration <= 0) return BUFFER_AHEAD_SEC
  const remaining = Math.max(0, duration - time)
  if (remaining <= 0.2) return 0
  return Math.min(BUFFER_AHEAD_SEC, remaining)
}

function hasEnoughBuffer(video, fromTime) {
  if (!video) return false
  const duration = Number(video.duration)
  if (!Number.isFinite(duration) || duration <= 0) return false
  return bufferedAheadSeconds(video, fromTime) + 0.05 >= requiredAheadSeconds(video, fromTime)
}

const ReviewVideoPlayer = forwardRef(function ReviewVideoPlayer({ src, onTimeUpdate }, forwardedRef) {
  const wrapRef = useRef(null)
  const videoRef = useRef(null)
  const hideTimer = useRef(0)
  const wantPlayRef = useRef(false)
  const holdingRef = useRef(true)
  const holdTimeRef = useRef(0)
  const mutedRef = useRef(false)
  const restoreMutedRef = useRef(false)
  const releasingRef = useRef(false)
  const seekTimer = useRef(0)
  const [playing, setPlaying] = useState(false)
  const [current, setCurrent] = useState(0)
  const [duration, setDuration] = useState(0)
  const [muted, setMuted] = useState(false)
  const [chrome, setChrome] = useState(true)
  const [buffering, setBuffering] = useState(true)
  const [wantPlay, setWantPlay] = useState(false)

  function setWantPlayState(next) {
    wantPlayRef.current = next
    setWantPlay(next)
  }

  function setVideoRef(node) {
    videoRef.current = node
    if (typeof forwardedRef === 'function') forwardedRef(node)
    else if (forwardedRef) forwardedRef.current = node
  }

  function showChrome() {
    setChrome(true)
    window.clearTimeout(hideTimer.current)
    const video = videoRef.current
    if (video && !video.paused && !holdingRef.current) {
      hideTimer.current = window.setTimeout(() => setChrome(false), 2200)
    }
  }

  function pumpDownload(video) {
    if (!video || video.ended) return
    // Chrome stops fetching around ~10s while paused. Muted play keeps the
    // download moving so we can actually collect the next 15 seconds.
    video.muted = true
    if (video.paused) {
      video.play()?.catch(() => {})
    }
  }

  function holdBufferReady(video) {
    return hasEnoughBuffer(video, holdTimeRef.current)
  }

  function beginHold(holdAt) {
    const video = videoRef.current
    const alreadyHolding = holdingRef.current
    holdingRef.current = true
    setBuffering(true)
    setPlaying(false)
    setChrome(true)
    if (!video) return
    if (!alreadyHolding) {
      holdTimeRef.current = Number.isFinite(holdAt) ? holdAt : (video.currentTime || 0)
      restoreMutedRef.current = mutedRef.current
    }
    pumpDownload(video)
  }

  function finishRelease(video) {
    releasingRef.current = false
    holdingRef.current = false
    setBuffering(false)
    video.muted = restoreMutedRef.current
    mutedRef.current = restoreMutedRef.current
    setMuted(restoreMutedRef.current)
    setCurrent(holdTimeRef.current)
    if (wantPlayRef.current && !video.ended) {
      video.play()?.catch(() => {})
    } else if (!video.paused) {
      video.pause()
    }
  }

  function tryReleaseHold() {
    const video = videoRef.current
    if (!holdingRef.current) return hasEnoughBuffer(video)
    if (!video || releasingRef.current) return false
    if (!holdBufferReady(video)) {
      pumpDownload(video)
      return false
    }

    releasingRef.current = true
    if (!video.paused) video.pause()

    const target = holdTimeRef.current
    const reveal = () => finishRelease(video)
    if (Math.abs((video.currentTime || 0) - target) < 0.04) {
      reveal()
      return true
    }

    const onSeeked = () => {
      window.clearTimeout(seekTimer.current)
      video.removeEventListener('seeked', onSeeked)
      reveal()
    }
    video.addEventListener('seeked', onSeeked)
    window.clearTimeout(seekTimer.current)
    seekTimer.current = window.setTimeout(() => {
      video.removeEventListener('seeked', onSeeked)
      if (releasingRef.current) reveal()
    }, 1200)
    try {
      video.currentTime = target
    } catch {
      window.clearTimeout(seekTimer.current)
      video.removeEventListener('seeked', onSeeked)
      reveal()
    }
    return true
  }

  useEffect(() => () => {
    window.clearTimeout(hideTimer.current)
    window.clearTimeout(seekTimer.current)
  }, [])

  useEffect(() => {
    setWantPlayState(false)
    holdingRef.current = true
    holdTimeRef.current = 0
    mutedRef.current = false
    restoreMutedRef.current = false
    releasingRef.current = false
    window.clearTimeout(seekTimer.current)
    setPlaying(false)
    setCurrent(0)
    setDuration(0)
    setMuted(false)
    setBuffering(true)
    setChrome(true)
  }, [src])

  useEffect(() => {
    const video = videoRef.current
    if (!video || !src) return undefined

    function onProgress() {
      tryReleaseHold()
    }

    function onWaiting() {
      if (holdingRef.current || hasEnoughBuffer(video)) return
      beginHold(video.currentTime || 0)
    }

    function onSeeking() {
      if (holdingRef.current) return
      const seekTime = video.currentTime || 0
      if (!hasEnoughBuffer(video, seekTime)) beginHold(seekTime)
    }

    video.addEventListener('progress', onProgress)
    video.addEventListener('waiting', onWaiting)
    video.addEventListener('seeking', onSeeking)
    video.addEventListener('seeked', onProgress)
    video.addEventListener('loadeddata', onProgress)
    video.addEventListener('canplay', onProgress)
    video.addEventListener('canplaythrough', onProgress)
    video.addEventListener('durationchange', onProgress)

    const tick = window.setInterval(() => {
      if (holdingRef.current) tryReleaseHold()
    }, 200)

    beginHold()

    return () => {
      window.clearInterval(tick)
      video.removeEventListener('progress', onProgress)
      video.removeEventListener('waiting', onWaiting)
      video.removeEventListener('seeking', onSeeking)
      video.removeEventListener('seeked', onProgress)
      video.removeEventListener('loadeddata', onProgress)
      video.removeEventListener('canplay', onProgress)
      video.removeEventListener('canplaythrough', onProgress)
      video.removeEventListener('durationchange', onProgress)
    }
  }, [src])

  function togglePlay() {
    const video = videoRef.current
    if (!video) return
    if (holdingRef.current) {
      setWantPlayState(!wantPlayRef.current)
      showChrome()
      return
    }
    if (wantPlayRef.current || !video.paused) {
      setWantPlayState(false)
      video.pause()
      showChrome()
      return
    }
    setWantPlayState(true)
    if (!hasEnoughBuffer(video)) {
      beginHold(video.currentTime || 0)
      showChrome()
      return
    }
    video.play()?.catch(() => {})
    showChrome()
  }

  function seekTo(next) {
    const video = videoRef.current
    if (!video) return
    const length = Number(video.duration) || duration || 0
    const target = Math.max(0, Math.min(length, next))
    holdTimeRef.current = target
    video.currentTime = target
    setCurrent(target)
    if (!hasEnoughBuffer(video, target)) beginHold(target)
    showChrome()
  }

  function toggleMute() {
    const video = videoRef.current
    if (!video) return
    const next = !muted
    mutedRef.current = next
    restoreMutedRef.current = next
    setMuted(next)
    if (!holdingRef.current) video.muted = next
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
  const showPlayButton = !playing && !buffering && !wantPlay

  return (
    <div
      ref={wrapRef}
      className={`review-player${playing ? ' is-playing' : ''}${chrome || buffering ? ' is-chrome' : ''}${buffering ? ' is-buffering' : ''}`}
      aria-busy={buffering}
      onMouseMove={showChrome}
      onMouseLeave={() => playing && !buffering && setChrome(false)}
    >
      <HighQualityVideo
        ref={setVideoRef}
        src={src}
        controls={false}
        disablePictureInPicture
        disableRemotePlayback
        onPlay={() => {
          if (holdingRef.current) return
          const video = videoRef.current
          if (!hasEnoughBuffer(video)) {
            setWantPlayState(true)
            beginHold(video.currentTime || 0)
            return
          }
          setWantPlayState(true)
          setPlaying(true)
          setBuffering(false)
          showChrome()
        }}
        onPause={() => {
          if (holdingRef.current) return
          setPlaying(false)
          setChrome(true)
        }}
        onEnded={() => {
          setWantPlayState(false)
          holdingRef.current = false
          releasingRef.current = false
          setPlaying(false)
          setBuffering(false)
          setChrome(true)
        }}
        onLoadedMetadata={(event) => {
          setDuration(event.currentTarget.duration || 0)
          tryReleaseHold()
        }}
        onDurationChange={(event) => setDuration(event.currentTarget.duration || 0)}
        onTimeUpdate={(event) => {
          const video = event.currentTarget
          if (holdingRef.current) {
            setCurrent(holdTimeRef.current)
            onTimeUpdate?.({ currentTarget: { currentTime: holdTimeRef.current } })
            tryReleaseHold()
            return
          }
          const time = video.currentTime || 0
          setCurrent(time)
          onTimeUpdate?.(event)
        }}
        onClick={togglePlay}
      />
      {buffering ? (
        <div className="review-player-buffering" role="status" aria-live="polite" aria-label="Loading video">
          <div className="review-player-spinner" aria-hidden="true" />
        </div>
      ) : null}
      {showPlayButton ? (
        <button type="button" className="review-player-bigplay" onClick={togglePlay} aria-label="Play">
          <i className="fa-solid fa-play" aria-hidden="true" />
        </button>
      ) : null}
      <div className="review-player-bar">
        <button type="button" className="review-player-btn" onClick={togglePlay} aria-label={playing || wantPlay ? 'Pause' : 'Play'}>
          <i className={`fa-solid ${playing || (wantPlay && buffering) ? 'fa-pause' : 'fa-play'}`} aria-hidden="true" />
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
