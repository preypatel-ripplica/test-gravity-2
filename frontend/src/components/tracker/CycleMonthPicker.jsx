import { useEffect, useRef, useState } from 'react'
import { formatCycleRange } from '../../utils/plans'

export default function CycleMonthPicker({ index, currentIndex, anchor, onSelect }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const selected = Math.max(1, Number(index) || 1)
  const current = Math.max(1, Number(currentIndex) || 1)

  useEffect(() => {
    if (!open) return undefined
    function onDoc(event) {
      if (ref.current && !ref.current.contains(event.target)) setOpen(false)
    }
    function onKey(event) {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <div className="tracker-month-picker" ref={ref}>
      <button
        type="button"
        className="tracker-month-picker-toggle"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
      >
        Month {selected}
        <i className={`fa-solid ${open ? 'fa-chevron-up' : 'fa-chevron-down'}`} />
      </button>
      {open ? (
        <div className="tracker-month-popover">
          <div className="tracker-cycle-list">
            {Array.from({ length: Math.max(current + 1, selected) }, (_, offset) => offset + 1).map((value) => (
              <button
                type="button"
                key={value}
                className={`tracker-cycle-cell${value === selected ? ' is-active' : ''}${value === current ? ' is-current' : ''}`}
                onClick={() => {
                  onSelect(value)
                  setOpen(false)
                }}
              >
                <strong>Month {value}</strong>
                <small>{formatCycleRange(anchor, value)}</small>
              </button>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  )
}
