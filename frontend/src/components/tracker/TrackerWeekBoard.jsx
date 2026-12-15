import { useCallback, useEffect, useRef, useState } from 'react'
import DelayProofModal from './DelayProofModal'
import ClientTrackerCard from './ClientTrackerCard'
import TrackerCard from './TrackerCard'
import {
  ADDABLE_CARD_TYPES,
  allowedCardTypes,
  cardsSummary,
  calendarWeekDates,
  defaultEditHours,
  displayLanguages,
  applyCardHistory,
  emptyCard,
  isVideoCard,
  manualScriptIdentity,
  maybeAdvanceStage,
  mergeSavedScriptIds,
  needsDelayProof,
  savedScriptIdsConflict,
  seedDestinations,
  setProfessionStages,
  serializableCard,
  sortCardsByType,
  startCard,
} from './trackerUtils'
import api from '../../api'
import { useAuth } from '../../context/AuthContext'
import { isRosterEditor } from '../../utils/clientHome'
import { useUI } from '../../context/UIContext'
import { canAddTrackerCardType } from '../../utils/access'
import MonthlyPlanStats from './MonthlyPlanStats'
import { dueInDays, monthlyBoardMetrics, planOf, renumberShortCards } from '../../utils/plans'

export default function TrackerWeekBoard({ clientId, client, year, month, week, focusCardId = '', onSummaryChange }) {
  const { token, user } = useAuth()
  const actor = user?.username || ''
  const isEditor = isRosterEditor(user)
  const isClient = user?.type === 'client'
  const { toast } = useUI()
  const [cards, setCards] = useState([])
  const [weekSlots, setWeekSlots] = useState(null)
  const [languages, setLanguages] = useState([])
  const [languageLabels, setLanguageLabels] = useState({})
  const [postingMix, setPostingMix] = useState(null)
  const [loading, setLoading] = useState(true)
  const [scriptedItems, setScriptedItems] = useState([])
  const [scriptBusyId, setScriptBusyId] = useState(null)
  const [channels, setChannels] = useState([])
  const [editors, setEditors] = useState([])
  const [delayGate, setDelayGate] = useState(null)
  const [delayProofRequired, setDelayProofRequired] = useState(false)
  const saveTimer = useRef(null)
  const skipNextSave = useRef(true)
  const loadedKey = useRef('')
  const cardsRef = useRef([])
  const saveGen = useRef(0)
  const onSummaryChangeRef = useRef(onSummaryChange)
  onSummaryChangeRef.current = onSummaryChange

  const loadWeek = useCallback(async (nextClientId, nextYear, nextMonth, nextWeek) => {
    if (!token || !nextClientId) return
    setLoading(true)
    try {
      const result = await api.getWeeklyTracker(token, nextClientId, nextYear, nextMonth, nextWeek)
      setProfessionStages(result.stages || null)
      loadedKey.current = `${nextClientId}-${nextYear}-${nextMonth}-${nextWeek}`
      saveGen.current += 1
      clearTimeout(saveTimer.current)
      skipNextSave.current = true
      const mix = result.destinations_mode === 'posting_mix' ? result.posting_mix : null
      const langs = mix ? (result.languages || []) : displayLanguages(result.languages || [])
      const nextCards = (result.tracker?.cards || []).map((card) => {
        let next = {
          ...card,
          started: true,
          collapsed: !focusCardId || String(card.id) !== String(focusCardId),
        }
        if (!(next.destinations || []).length) {
          next = { ...next, destinations: seedDestinations(next, langs, mix) }
        }
        return next
      })
      cardsRef.current = nextCards
      setCards(nextCards)
      setWeekSlots(result.tracker?.deliverable_slots || null)
      setLanguages(langs)
      setLanguageLabels(result.language_labels || {})
      setPostingMix(mix)
      setDelayProofRequired(Boolean(result.delay_proof_required))
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }, [token, toast, focusCardId])

  const loadScripts = useCallback(async (nextClientId) => {
    // Editors use the slim card (no script picker); content-plan requires videos domain.
    if (!token || !nextClientId || isEditor) {
      setPlanItems([])
      setPlanKeywords([])
      setScriptedItems([])
      return
    }
    try {
      const data = await api.getContentPlan(token, nextClientId)
      const items = (data.suggestions?.items || []).filter((item) => item?.is_latest !== false)
      setScriptedItems(items.filter((item) => (item.script || '').trim()))
    } catch (err) {
      toast(err.message, 'error')
    }
  }, [token, toast, isEditor])

  const loadChannels = useCallback(async (nextClientId) => {
    // Editors don't need YouTube channels for slim card; channel.list requires videos domain.
    if (!token || !nextClientId || isEditor) {
      setChannels([])
      return
    }
    try {
      const data = await api.listChannels(token, nextClientId)
      setChannels(data.channels || [])
    } catch (err) {
      toast(err.message, 'error')
    }
  }, [token, toast, isEditor])

  useEffect(() => {
    loadWeek(clientId, year, month, week)
  }, [clientId, year, month, week, loadWeek])

  useEffect(() => {
    loadScripts(clientId)
    loadChannels(clientId)
  }, [clientId, loadScripts, loadChannels])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    api.getEditTrackerMeta(token).then((data) => {
      if (!cancelled) setEditors(data.editors || [])
    }).catch(() => {
      if (!cancelled) setEditors([])
    })
    return () => {
      cancelled = true
    }
  }, [token])

  const persist = useCallback((nextCards, { immediate, fromStale } = {}) => {
    if (!token || !clientId) return
    const key = `${clientId}-${year}-${month}-${week}`
    if (loadedKey.current !== key) return
    clearTimeout(saveTimer.current)
    const gen = saveGen.current
    const run = async () => {
      if (loadedKey.current !== key || gen !== saveGen.current) return
      try {
        const result = await api.saveWeeklyTracker(
          token,
          clientId,
          year,
          month,
          week,
          nextCards.map(serializableCard),
        )
        if (gen !== saveGen.current) {
          // Attach/reload happened while this save was in flight. Rewrite the live cards.
          if (!fromStale) persist(cardsRef.current, { immediate: true, fromStale: true })
          return
        }
        const savedCards = result?.tracker?.cards || []
        setCards((prev) => {
          let changed = false
          let stale = false
          const merged = prev.map((card) => {
            const saved = savedCards.find((row) => row.id === card.id)
            if (savedScriptIdsConflict(card, saved)) stale = true
            const next = mergeSavedScriptIds(card, saved)
            if (next !== card) changed = true
            return next
          })
          // An older save returned after a new custom script. Write the current card again.
          if (stale && !fromStale) queueMicrotask(() => persist(merged, { immediate: true, fromStale: true }))
          if (!changed) return prev
          if (!stale) skipNextSave.current = true
          return merged
        })
      } catch (err) {
        toast(err.message, 'error')
      }
    }
    if (immediate) {
      run()
      return
    }
    saveTimer.current = setTimeout(run, 400)
  }, [token, clientId, year, month, week, toast])

  useEffect(() => {
    cardsRef.current = cards
    if (skipNextSave.current) {
      skipNextSave.current = false
      return
    }
    if (isClient) return
    persist(cards)
  }, [cards, persist, isClient])

  useEffect(() => {
    if (loading || !onSummaryChangeRef.current) return
    const summary = cardsSummary(cards)
    onSummaryChangeRef.current(clientId, week, {
      week,
      out: summary.out,
      total: summary.total,
      to_start: summary.toStart,
    })
  }, [cards, week, loading, clientId, client])

  useEffect(() => () => clearTimeout(saveTimer.current), [])

  function applyWeekUpdate(result) {
    if (result.stages) setProfessionStages(result.stages)
    const nextCards = result.tracker?.cards || []
    const newlyComplete = nextCards.find((next) => {
      const previous = cards.find((card) => card.id === next.id)
      return needsDelayProof(previous, next, year, month, week, delayProofRequired)
    })
    saveGen.current += 1
    clearTimeout(saveTimer.current)
    skipNextSave.current = true
    cardsRef.current = nextCards
    setCards(nextCards)
    if (result.tracker?.deliverable_slots) setWeekSlots(result.tracker.deliverable_slots)
    if (result.languages || result.destinations_mode) {
      const mix = result.destinations_mode === 'posting_mix' ? result.posting_mix : null
      setPostingMix(mix)
      setLanguageLabels(result.language_labels || {})
      setLanguages(mix ? (result.languages || []) : displayLanguages(result.languages || []))
    }
    if (newlyComplete) setDelayGate({ next: newlyComplete })
  }

  function patchCard(nextCard) {
    const current = cards.find((card) => card.id === nextCard.id)
    if (needsDelayProof(current, nextCard, year, month, week, delayProofRequired)) {
      setDelayGate({ next: nextCard })
      return
    }
    setCards((prev) => prev.map((card) => (
      card.id === nextCard.id ? applyCardHistory(card, nextCard, actor) : card
    )))
  }

  function applyDelayProof({ reason, proofs }) {
    const pending = delayGate?.next
    if (!pending) return
    const current = cards.find((card) => card.id === pending.id)
    setDelayGate(null)
    setCards((prev) => prev.map((card) => (
      card.id === pending.id
        ? applyCardHistory(current || card, {
            ...pending,
            delay_reason: reason,
            delay_proofs: proofs,
            delay_recorded_at: new Date().toISOString(),
          }, actor)
        : card
    )))
  }

  function addCard(type) {
    const plan = planOf(client)
    if (!canAddTrackerCardType(client, type)) return
    if (plan.addable_card_types && !plan.addable_card_types.includes(type)) return
    setCards((prev) => {
      const card = startCard(emptyCard(type, prev.length, false), languages, postingMix)
      if (isVideoCard(type)) {
        card.editor_id = client?.video_editor_id || editors[0]?.id || ''
        card.edit_hours = defaultEditHours(client, type)
      }
      card.created_at = card.created_at || new Date().toISOString()
      if (plan.default_due_days) {
        card.planned_edit_date = card.planned_edit_date || dueInDays(plan.default_due_days)
      }
      const withHistory = applyCardHistory(null, { ...card, collapsed: true }, actor)
      return sortCardsByType(renumberShortCards([...prev, withHistory], plan))
    })
  }

  function deleteCard(cardId) {
    const plan = planOf(client)
    setCards((prev) => {
      const next = renumberShortCards(prev.filter((card) => card.id !== cardId), plan)
      skipNextSave.current = true
      persist(next, { immediate: true })
      return next
    })
  }

  const deliverables = allowedCardTypes(weekSlots || client?.tracker_deliverables)
  const visibleCards = sortCardsByType(cards)
  const plan = planOf(client)

  const weekContext = {
    token,
    clientId,
    client,
    year,
    month,
    week,
    toast,
    delayProofRequired,
    clientName: client?.name || '',
    channels,
    postingMix,
    languageLabels,
    editors,
    weekDates: calendarWeekDates(),
    deadlineByDueDate: plan.cadence === 'monthly',
    onWeekUpdate: applyWeekUpdate,
    reloadWeek: async () => {
      if (!token || !clientId) return null
      const result = await api.getWeeklyTracker(token, clientId, year, month, week)
      applyWeekUpdate(result)
      return result
    },
  }

  async function handlePickScript(card, item) {
    if (!token || !clientId || !item?.id) return
    setScriptBusyId(card.id)
    try {
      const result = await api.attachTrackerScript(token, clientId, {
        itemId: item.id,
        year,
        month,
        week,
        cardId: card.id,
      })
      applyWeekUpdate(result)
      if (result.status === 'already') {
        toast('Already on this card', 'info')
      } else if (card.content_plan_item_id && card.content_plan_item_id !== item.id) {
        toast('Script changed', 'success')
      } else {
        toast('Script added to this card', 'success')
      }
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setScriptBusyId(null)
    }
  }

  async function handleSaveScriptText(card, text) {
    if (!token || !clientId) return
    const manual = card.assets?.script_source === 'manual'
    setScriptBusyId(card.id)
    try {
      if (!manual && card.content_plan_item_id) {
        await api.updateContentScript(token, clientId, {
          itemId: card.content_plan_item_id,
          script: text,
        })
        skipNextSave.current = true
        setCards((prev) => prev.map((row) => {
          if (row.content_plan_item_id !== card.content_plan_item_id) return row
          if (row.id !== card.id && row.assets?.script_source === 'manual') return row
          return {
            ...row,
            assets: { ...(row.assets || {}), script_text: text, script_url: '', script_source: 'plan' },
          }
        }))
        await loadScripts(clientId)
        toast('Script updated in tracker and content plan', 'success')
      } else {
        patchCard(maybeAdvanceStage({
          ...card,
          started: true,
          assets: { ...(card.assets || {}), script_text: text, script_url: '', script_source: manual ? 'manual' : (card.assets?.script_source || '') },
        }))
        toast('Script saved on this card', 'success')
      }
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setScriptBusyId(null)
    }
  }

  function handleSaveManualScript(card, payload) {
    const text = typeof payload === 'string' ? payload : payload?.text
    const nextTitle = typeof payload === 'string' ? card.title : (payload?.title || '')
    const identity = manualScriptIdentity(card, payload)
    const topicChanged = (identity.topic_id || null) !== (card.topic_id || null)
    patchCard(maybeAdvanceStage({
      ...card,
      started: true,
      collapsed: false,
      title: nextTitle || card.title || '',
      topic_id: identity.topic_id,
      content_plan_item_id: identity.content_plan_item_id,
      // Old titles belong to the previous topic. Drop them now; reload used to be the only refresh.
      yt_locales: topicChanged ? {} : (card.yt_locales || {}),
      live_posts: topicChanged ? [] : card.live_posts,
      assets: {
        ...(card.assets || {}),
        script_text: text,
        script_url: '',
        script_source: 'manual',
      },
    }))
    toast('Script saved on this card', 'success')
  }

  const metrics = plan.shows_metrics ? monthlyBoardMetrics(client, cards) : null

  if (loading) {
    return <p className="text-muted" style={{ padding: '16px 0' }}>{plan.shows_metrics ? 'Loading month…' : 'Loading week…'}</p>
  }

  return (
    <div className="tracker-week-board">
      {metrics ? (
        <MonthlyPlanStats
          onboardingDate={client?.onboarding_date}
          verificationDate={client?.verification_date}
          total={metrics.total}
          ideal={metrics.ideal}
          completed={metrics.completed}
          process={metrics.process}
        />
      ) : null}
      {!visibleCards.length ? (
        <p className="text-muted">
          {plan.manual_cards_only
            ? 'No cards yet. Add a short video or a static post. Nothing is created automatically.'
            : deliverables.length
            ? 'No tracker cards for this week yet.'
            : 'No deliverables selected for this client. Set them in Client Profile → Deliverables.'}
        </p>
      ) : null}
      <div className="tracker-card-stack">
        {visibleCards.map((card) => (
          isClient ? (
            <ClientTrackerCard key={card.id} card={card} weekContext={weekContext} />
          ) : (
            <TrackerCard
              key={card.id}
              card={card}
              languages={postingMix?.saved ? languages : displayLanguages(languages)}
              weekContext={weekContext}
              scriptedItems={scriptedItems.filter((item) => (
                card.type === 'short' ? item.format === 'Short' : item.format !== 'Short'
              ))}
              scriptBusy={scriptBusyId === card.id}
              onPickScript={(item) => handlePickScript(card, item)}
              onSaveScriptText={(text) => handleSaveScriptText(card, text)}
              onSaveManualScript={(text) => handleSaveManualScript(card, text)}
              onChange={patchCard}
              onDelete={() => deleteCard(card.id)}
              variant={isEditor ? 'editor' : 'full'}
            />
          )
        ))}
      </div>
      {isEditor || isClient ? null : (
        <div className="tracker-add-cards">
          {ADDABLE_CARD_TYPES.filter((row) => canAddTrackerCardType(client, row.type) && (!plan.addable_card_types || plan.addable_card_types.includes(row.type))).map((row) => (
            <button
              key={row.type}
              type="button"
              className="tracker-add-card"
              onClick={() => addCard(row.type)}
            >
              <i className="fa-solid fa-plus" />
              {row.label}
            </button>
          ))}
        </div>
      )}
      {delayGate?.next ? (
        <DelayProofModal
          token={token}
          proofRequired={delayProofRequired}
          uploadFields={{
            clientId,
            year,
            month,
            week,
            cardId: delayGate.next.id,
          }}
          onCancel={() => setDelayGate(null)}
          onSubmit={applyDelayProof}
        />
      ) : null}
    </div>
  )
}
