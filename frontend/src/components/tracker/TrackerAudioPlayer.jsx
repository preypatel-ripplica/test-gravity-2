import { useEffect, useRef, useState } from 'react'

function formatClock(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const mins = Math.floor(total / 60)
  const secs = total % 60
  return `${mins}:${String(secs).padStart(2, '0')}`
}

export default function TrackerAudioPlayer({ src }) {
  const audioRef = useRef(null)
  const [playing, setPlaying] = useState(false)
  const [current, setCurrent] = useState(0)
  const [duration, setDuration] = useState(0)

  useEffect(() => {
    const el = audioRef.current
    if (!el) return undefined
    const sync = () => {
      setCurrent(el.currentTime || 0)
      const next = el.duration
      setDuration(Number.isFinite(next) && next > 0 ? next : 0)
    }
    const onPlay = () => setPlaying(true)
    const onPause = () => setPlaying(false)
    el.addEventListener('timeupdate', sync)
    el.addEventListener('loadedmetadata', sync)
    el.addEventListener('durationchange', sync)
    el.addEventListener('play', onPlay)
    el.addEventListener('pause', onPause)
    el.addEventListener('ended', onPause)
    return () => {
      el.pause()
      el.removeEventListener('timeupdate', sync)
      el.removeEventListener('loadedmetadata', sync)
      el.removeEventListener('durationchange', sync)
      el.removeEventListener('play', onPlay)
      el.removeEventListener('pause', onPause)
      el.removeEventListener('ended', onPause)
    }
  }, [src])

  function toggle() {
    const el = audioRef.current
    if (!el) return
    if (el.paused) el.play().catch(() => {})
    else el.pause()
  }

  function seek(event) {
    const el = audioRef.current
    if (!el || duration <= 0) return
    const next = Number(event.target.value)
    el.currentTime = next
    setCurrent(next)
  }

  if (!src) return null

  return (
    <div className="tracker-audio">
      <audio ref={audioRef} src={src} preload="metadata" />
      <button
        type="button"
        className="btn btn-primary btn-sm tracker-audio-play"
        onClick={toggle}
        aria-label={playing ? 'Pause' : 'Play'}
      >
        <i className={`fa-solid ${playing ? 'fa-pause' : 'fa-play'}`} />
      </button>
      <input
        className="tracker-audio-seek"
        type="range"
        min={0}
        max={duration || 0}
        step={0.1}
        value={Math.min(current, duration || 0)}
        onChange={seek}
        aria-label="Seek voice recording"
      />
      <span className="tracker-audio-time">
        {formatClock(current)} / {formatClock(duration)}
      </span>
    </div>
  )
}
