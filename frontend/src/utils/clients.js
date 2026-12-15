export function isPlugMigrated(client) {
  return Boolean(String(client?.migrated_from_plug || '').trim())
}

export function isCreatorClient(client) {
  const plan = String(client?.plan || client?.profession || '').toLowerCase()
  return plan === 'creator' || plan.startsWith('creator_') || isPlugMigrated(client)
}
