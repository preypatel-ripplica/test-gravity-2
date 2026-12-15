import { useEffect, useMemo, useState } from 'react'
import api from '../../api'
import { useAuth } from '../../context/AuthContext'
import { isRosterEditor } from '../../utils/clientHome'
import { useUI } from '../../context/UIContext'
import { EditFieldMenu, editorTone } from '../../pages/EditTracker'

export default function TrackerDefaultEditor({ client, clientId }) {
  const { token, user, patchUser } = useAuth()
  const { toast } = useUI()
  const canSet = Boolean(token && user?.type !== 'client' && !isRosterEditor(user))
  const [editors, setEditors] = useState([])

  useEffect(() => {
    if (!token || !canSet) return undefined
    let cancelled = false
    api.getEditTrackerMeta(token).then((data) => {
      if (!cancelled) setEditors(data.editors || [])
    }).catch(() => {
      if (!cancelled) setEditors([])
    })
    return () => {
      cancelled = true
    }
  }, [token, canSet])

  const options = useMemo(() => ([
    { value: '', label: 'Unassigned', detail: 'No default editor', tone: 'plain', swatch: true },
    ...editors.map((editor) => ({
      value: editor.id,
      label: editor.name,
      detail: editor.max_hours_per_day ? `${editor.max_hours_per_day}h / day` : '',
      tone: editorTone(editor.id),
      swatch: true,
    })),
  ]), [editors])

  async function save(videoEditorId) {
    if (!token || !clientId) return
    const previous = client?.video_editor_id || ''
    patchUser({
      clients: (user?.clients || []).map((row) => (
        row.id === clientId ? { ...row, video_editor_id: videoEditorId } : row
      )),
    })
    try {
      const data = await api.patchEditTrackerSettings(token, {
        client_id: clientId,
        video_editor_id: videoEditorId,
      })
      const saved = data?.client?.video_editor_id ?? videoEditorId
      patchUser({
        clients: (user?.clients || []).map((row) => (
          row.id === clientId ? { ...row, video_editor_id: saved } : row
        )),
      })
    } catch (err) {
      patchUser({
        clients: (user?.clients || []).map((row) => (
          row.id === clientId ? { ...row, video_editor_id: previous } : row
        )),
      })
      toast(err.message, 'error')
    }
  }

  if (!canSet) return null
  return (
    <EditFieldMenu
      label="Default editor"
      value={client?.video_editor_id || ''}
      tone={editorTone(client?.video_editor_id)}
      options={options}
      onChange={save}
    />
  )
}
