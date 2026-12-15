/** Editors and freelancers share the edit-tracker workspace. */
export function isRosterEditor(user) {
  return user?.type === 'editor' || user?.type === 'freelancer'
}

export function homeFor(user) {
  if (user?.type === 'client' && user.setup_complete === false) return '/setup'
  if (user?.type === 'client') return clientWorkspacePath(user) || '/client'
  if (isRosterEditor(user)) return '/edit-tracker'
  if (user?.active_client_id) return `/clients/${user.active_client_id}`
  return '/clients'
}

/** Workspace path for a signed-in client. Empty when no project is linked yet. */
export function clientWorkspacePath(user) {
  const rows = Array.isArray(user?.clients) ? user.clients : []
  const active =
    rows.find((row) => row?.id && row.id === user?.active_client_id) ||
    rows.find((row) => row?.id && row.is_active !== false) ||
    rows.find((row) => row?.id)
  return active?.id ? `/clients/${active.id}` : ''
}
