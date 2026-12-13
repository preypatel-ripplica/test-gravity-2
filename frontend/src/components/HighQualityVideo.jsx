import { forwardRef, useEffect, useRef } from 'react'

/**
 * Progressive MP4 review player that always asks the browser for a full-quality load
 * (preload=auto) instead of metadata-only buffering.
 */
const HighQualityVideo = forwardRef(function HighQualityVideo(
  {
    src,
    className,
    onTimeUpdate,
    controls = true,
    playsInline = true,
    ...rest
  },
  forwardedRef,
) {
  const localRef = useRef(null)

  function setRefs(node) {
    localRef.current = node
    if (typeof forwardedRef === 'function') forwardedRef(node)
    else if (forwardedRef) forwardedRef.current = node
  }

  useEffect(() => {
    const video = localRef.current
    if (!video || !src) return undefined

    // Force a full media load so review playback is not stuck on a sparse buffer.
    // Skip load() when the file is already buffering — Safari's native overlay
    // can stick dimmed if we restart the element on every hover/src tick.
    video.preload = 'auto'
    if (video.readyState < 2) {
      try {
        video.load()
      } catch {
        /* ignore */
      }
    }

    // Prefer the highest available video track when the browser exposes multiple.
    function preferHighestTrack() {
      const tracks = video.videoTracks
      if (!tracks || tracks.length <= 1) return
      let best = 0
      for (let index = 1; index < tracks.length; index += 1) {
        const current = tracks[index]
        const champion = tracks[best]
        const currentScore = (Number(current.height) || 0) * (Number(current.width) || 0)
        const championScore = (Number(champion.height) || 0) * (Number(champion.width) || 0)
        if (currentScore > championScore) best = index
      }
      for (let index = 0; index < tracks.length; index += 1) {
        tracks[index].selected = index === best
      }
    }

    preferHighestTrack()
    video.addEventListener('loadedmetadata', preferHighestTrack)
    return () => video.removeEventListener('loadedmetadata', preferHighestTrack)
  }, [src])

  return (
    <video
      ref={setRefs}
      src={src}
      className={className}
      controls={controls}
      playsInline={playsInline}
      preload="auto"
      onTimeUpdate={onTimeUpdate}
      {...rest}
    />
  )
})

export default HighQualityVideo
