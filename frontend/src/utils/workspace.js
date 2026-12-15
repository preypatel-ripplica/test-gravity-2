import {
  hasBlogDeliverable,
  hasPaidAdsDeliverable,
  hasStaticDeliverable,
  hasVideoDeliverable,
} from '../components/tracker/trackerUtils'
import { DOMAINS, hasDomainAccess, hasTrackerAccess, isSimplifiedWorkspaceUser } from './access'
import { planOf } from './plans'

export function clientWorkspace(client, user) {
  const isClientUser = user?.type === 'client'
  const simplified = isSimplifiedWorkspaceUser(user)
  const plan = planOf(client)
  const allowed = new Set(plan.deliverable_counts || [])
  const slots = client?.tracker_deliverables
  const allowsVideo = allowed.has('long_video') || allowed.has('short_video')
  const hasVideo = hasVideoDeliverable(slots)
  const videos = allowsVideo && hasDomainAccess(client, DOMAINS.VIDEOS) && (hasVideo || plan.manual_cards_only)
  const statics = allowed.has('static_post') && hasStaticDeliverable(slots) && hasDomainAccess(client, DOMAINS.SOCIALMEDIA)
  const website = allowed.has('blog') && hasBlogDeliverable(slots) && hasDomainAccess(client, DOMAINS.WEBSITE)
  const ads = allowed.has('paid_ads') && hasPaidAdsDeliverable(slots)
  const trackerWork = videos || statics || website || ads
  return {
    videos,
    statics,
    tracker: !simplified && hasTrackerAccess(client) && trackerWork,
    website: !isClientUser && website,
    gbp: !isClientUser,
    whatsapp: !isClientUser && !simplified,
  }
}
