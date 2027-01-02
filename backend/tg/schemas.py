from __future__ import annotations
from datetime import date
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


# Local Authentication Schemas
class UserBase(BaseModel):
    username: str


class UserCreate(UserBase):
    password: str


class TopicItem(BaseModel):
    id: str
    text: str
    weight: str = "medium"  # high | medium | low
    source: str = "manual"  # manual | auto
    # Optional Google Trends (India) scores — filled by /client.analyze-trends
    trend_score: Optional[float] = None
    trend_confidence: Optional[str] = None  # high | medium | low
    trend_geo: Optional[str] = None  # e.g. IN
    web_interest: Optional[float] = None
    youtube_interest: Optional[float] = None
    momentum: Optional[float] = None
    rising_flag: Optional[int] = None  # 0 none | 1 rising | 2 breakout
    trend_fetched_at: Optional[str] = None
    # Combined recommendation — filled by /client.save-recommendations
    recommendation_score: Optional[float] = None
    priority_points: Optional[float] = None
    trend_points: Optional[float] = None
    recommendation_saved_at: Optional[str] = None


class TrackerDeliverableSlot(BaseModel):
    type: str
    format: Optional[str] = None


class ClientSummary(BaseModel):
    id: str
    name: str
    channel_count: int = 0
    website_url: Optional[str] = None
    specialty: Optional[str] = None
    niche: Optional[str] = None
    niche_details: Optional[str] = None
    example_topics: List[str] = []
    designation: Optional[str] = None
    description: Optional[str] = None
    # Public channel URL/@handle for keyword planning (no OAuth)
    reference_youtube_channel: Optional[str] = None
    profession: str = "doctor"
    plan: str = "doctor_organic"
    plan_profile: dict = Field(default_factory=dict)
    verification_date: Optional[str] = None
    migrated_from_plug: Optional[str] = None
    capabilities: dict = Field(default_factory=dict)
    youtube_languages: List[dict] = []
    posting_mix: Optional[dict] = None
    # YYYY-MM — videos published on/after this month count as AI/new
    ai_videos_started_from: Optional[str] = None
    onboarding_date: Optional[str] = None
    tracker_start_year: Optional[int] = None
    tracker_start_month: Optional[int] = None
    tracker_start_week: Optional[int] = None
    tracker_deliverables: List[TrackerDeliverableSlot] = []
    tracker_deliverables_period: str = ""
    topics: List[TopicItem] = []
    is_active: bool = True


class ChannelSummary(BaseModel):
    id: str
    title: str


class UserResponse(UserBase):
    is_active: bool
    has_clients: bool
    active_client_id: Optional[str] = None
    active_channel_id: Optional[str] = None
    clients: List[ClientSummary] = []
    channels: List[ChannelSummary] = []


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    username: Optional[str] = None


# Admin dashboard schemas (gated by hardcoded admin password)
class AdminAuthRequest(BaseModel):
    admin_password: str


class AdminUserSummary(BaseModel):
    username: str
    is_active: bool
    client_count: int = 0
    channel_count: int = 0


class AdminUserListResponse(BaseModel):
    users: List[AdminUserSummary]


class AdminUserCreateRequest(BaseModel):
    admin_password: str
    username: str
    password: str


class AdminUserDeleteRequest(BaseModel):
    admin_password: str
    username: str


class AdminUserResetPasswordRequest(BaseModel):
    admin_password: str
    username: str
    password: str


class AdminUserSetActiveRequest(BaseModel):
    admin_password: str
    username: str
    is_active: bool


# Client Schemas
class ClientListResponse(BaseModel):
    clients: List[ClientSummary]
    active_client_id: Optional[str] = None
    active_channel_id: Optional[str] = None


class ClientCreateRequest(BaseModel):
    name: str


class ClientUpdateRequest(BaseModel):
    client_id: str
    name: Optional[str] = None
    website_url: Optional[str] = None
    specialty: Optional[str] = None
    niche: Optional[str] = None
    niche_details: Optional[str] = None
    example_topics: Optional[List[str]] = None
    designation: Optional[str] = None
    description: Optional[str] = None
    reference_youtube_channel: Optional[str] = None
    ai_videos_started_from: Optional[str] = None
    onboarding_date: Optional[str] = None
    verification_date: Optional[str] = None
    tracker_start_year: Optional[int] = None
    tracker_start_month: Optional[int] = None
    tracker_start_week: Optional[int] = None
    tracker_deliverables: Optional[List[TrackerDeliverableSlot]] = None
    is_active: Optional[bool] = None
    profession: Optional[str] = None
    plan: Optional[str] = None
    topics: Optional[List[TopicItem]] = None


class ClientSelectRequest(BaseModel):
    client_id: str


class ClientDeleteRequest(BaseModel):
    client_id: str


class ClientSyncChannelsRequest(BaseModel):
    client_id: Optional[str] = None
    channel_id: Optional[str] = None


class ClientScrapeRequest(BaseModel):
    client_id: str
    website_url: Optional[str] = None
    specialty: Optional[str] = None
    reference_youtube_channel: Optional[str] = None


class ClientScrapeResponse(BaseModel):
    specialty: Optional[str] = None
    suggested_topics: List[TopicItem] = []
    page_title: Optional[str] = None
    page_snippet: Optional[str] = None
    pages_scraped: int = 0
    website_url: Optional[str] = None
    clients: List[ClientSummary] = []
    active_client_id: Optional[str] = None
    active_channel_id: Optional[str] = None
    generator: Optional[str] = None
    openai_rationale: Optional[str] = None
    openai_error: Optional[str] = None


class ClientRefreshTopicsRequest(BaseModel):
    client_id: str
    website_url: Optional[str] = None
    specialty: Optional[str] = None
    niche: Optional[str] = None
    niche_details: Optional[str] = None
    example_topics: Optional[List[str]] = None
    description: Optional[str] = None
    reference_youtube_channel: Optional[str] = None
    topics: Optional[List[TopicItem]] = None  # current form state; manuals preserved
    user_prompt: Optional[str] = None  # optional instruction to refine the auto list
    topic_count: Optional[int] = None  # creator search: how many auto topics to generate


class ClientRefreshTopicsResponse(BaseModel):
    clients: List[ClientSummary]
    active_client_id: Optional[str] = None
    active_channel_id: Optional[str] = None
    topics: List[TopicItem] = []
    specialty: Optional[str] = None
    page_title: Optional[str] = None
    page_snippet: Optional[str] = None
    pages_scraped: int = 0
    generator: Optional[str] = None
    openai_rationale: Optional[str] = None
    openai_error: Optional[str] = None
    niche: Optional[str] = None
    niche_details: Optional[str] = None


class ClientExportTopicsRequest(BaseModel):
    client_id: str
    topics: Optional[List[TopicItem]] = None


class ClientAnalyzeTrendsRequest(BaseModel):
    client_id: str
    force: bool = False


class ClientAnalyzeTrendsResponse(BaseModel):
    clients: List[ClientSummary]
    active_client_id: Optional[str] = None
    active_channel_id: Optional[str] = None
    topics: List[TopicItem] = []
    geo: str = "IN"
    scored: int = 0
    insufficient_data: int = 0
    skipped_cached: int = 0
    fetched_at: Optional[str] = None
    error: Optional[str] = None
    api_tasks: int = 0
    total_cost: float = 0.0


class ClientSaveRecommendationsRequest(BaseModel):
    client_id: str


class ClientSaveRecommendationsResponse(BaseModel):
    clients: List[ClientSummary]
    active_client_id: Optional[str] = None
    active_channel_id: Optional[str] = None
    topics: List[TopicItem] = []
    primary_count: int = 0
    secondary_count: int = 0
    saved_at: Optional[str] = None
    threshold: float = 50.0


class TrackerScriptPlacement(BaseModel):
    year: int
    month: int
    week: int
    card_id: str = ""
    card_type: str = ""


# Content plan (next-topic suggestions)
class YouTubeLocaleMetadata(BaseModel):
    yt_title: Optional[str] = None
    yt_description: Optional[str] = None
    yt_tags: Optional[List[str]] = None
    yt_thumbnail_url: Optional[str] = None
    yt_thumbnail_prompt: Optional[str] = None
    yt_thumbnail_error: Optional[str] = None


class ContentSuggestionItem(BaseModel):
    id: str
    topic_id: str
    topic_text: str
    recommendation_score: float = 0.0
    format: str  # Long | Short
    video_type: str
    title_en: str = ""
    title_hinglish: str = ""
    working_title: Optional[str] = None  # legacy alias
    reasoning: str
    script: Optional[str] = None
    script_target_duration: Optional[str] = None
    script_hook_used: Optional[str] = None
    script_cta: Optional[str] = None
    script_checklist_passed: Optional[bool] = None
    script_checklist_notes: Optional[str] = None
    origin: Optional[str] = None  # generated | manual
    yt_title: Optional[str] = None
    yt_description: Optional[str] = None
    yt_tags: Optional[List[str]] = None
    yt_thumbnail_url: Optional[str] = None
    yt_thumbnail_prompt: Optional[str] = None
    yt_thumbnail_error: Optional[str] = None
    yt_locales: Optional[Dict[str, YouTubeLocaleMetadata]] = None
    tracker_placements: List[TrackerScriptPlacement] = []


class ContentCoverageSummary(BaseModel):
    total: int = 0
    mapped_to_keyword: int = 0
    out_of_keyword: int = 0


class ContentKeywordVideoRef(BaseModel):
    video_id: str
    title: str = ""
    published_at: str = ""
    view_count: int = 0
    video_type: Optional[str] = None
    format: str = "Long"


class ContentKeywordAnalysisItem(BaseModel):
    topic_id: str
    topic_text: str
    recommendation_score: float = 0.0
    weight: str = "medium"
    covered_long: bool = False
    covered_short: bool = False
    pending_long: bool = True
    pending_short: bool = True
    long_videos: List[ContentKeywordVideoRef] = []
    short_videos: List[ContentKeywordVideoRef] = []
    yt_title: Optional[str] = None
    yt_description: Optional[str] = None
    yt_tags: Optional[List[str]] = None
    yt_thumbnail_url: Optional[str] = None
    yt_thumbnail_prompt: Optional[str] = None
    yt_thumbnail_error: Optional[str] = None
    yt_locales: Optional[Dict[str, YouTubeLocaleMetadata]] = None


class ContentSuggestionsPayload(BaseModel):
    generated_at: Optional[str] = None
    mapped_at: Optional[str] = None
    scripts_generated_at: Optional[str] = None
    count: int = 0
    user_prompt: Optional[str] = None
    items: List[ContentSuggestionItem] = []
    coverage: Optional[ContentCoverageSummary] = None
    keyword_analysis: List[ContentKeywordAnalysisItem] = []
    recent_video_types: List[str] = []


class ClientContentPlanGetRequest(BaseModel):
    client_id: str


class ClientContentPlanMapRequest(BaseModel):
    client_id: str
    force: bool = True


class ClientContentPlanGenerateRequest(BaseModel):
    client_id: str
    count: int = 5
    force_remap: bool = False


class ClientContentPlanRegenerateRequest(BaseModel):
    client_id: str
    count: Optional[int] = None
    user_prompt: str
    force_remap: bool = False


class ClientContentPlanScriptsRequest(BaseModel):
    client_id: str
    example1: Optional[str] = None
    example2: Optional[str] = None


class ClientExampleScriptsGetRequest(BaseModel):
    client_id: str


class ClientExampleScriptsSaveRequest(BaseModel):
    client_id: str
    scripts: List[str] = []


class ClientExampleScriptsResponse(BaseModel):
    scripts: List[str] = []


class ClientContentPlanRefineScriptRequest(BaseModel):
    client_id: str
    item_id: str
    user_prompt: str


class ClientContentPlanUpdateScriptRequest(BaseModel):
    client_id: str
    item_id: str
    script: str


class ClientContentPlanNarrateScriptRequest(BaseModel):
    client_id: str
    item_id: Optional[str] = None  # omit / "combined" for all scripts joined
    combined: bool = False
    force: bool = False  # skip disk cache and re-call OpenAI TTS


class ClientContentPlanGenerateMetadataRequest(BaseModel):
    client_id: str
    item_ids: List[str] = []
    reference_video_ids: List[str] = []
    user_prompt: Optional[str] = None
    languages: List[str] = Field(default_factory=lambda: ["hinglish"])
    script_override: Optional[str] = None
    topic_id: Optional[str] = None
    topic_title: Optional[str] = None
    format: Optional[str] = None
    allow_unreferenced_thumbnail: bool = False
    local_reference_ids: List[str] = []


class ContentVideoUpdateDescriptionRequest(BaseModel):
    client_id: str
    topic_id: str
    language: str
    yt_title: str = ""
    yt_description: str = ""
    yt_tags: List[str] = []


class ClientContentPlanRefineMetadataRequest(BaseModel):
    client_id: str
    item_id: Optional[str] = None
    user_prompt: str
    reference_video_ids: List[str] = []
    language: Optional[str] = None
    topic_id: Optional[str] = None
    topic_title: Optional[str] = None
    format: Optional[str] = None
    local_reference_ids: List[str] = []


class ClientContentPlanResponse(BaseModel):
    clients: List[ClientSummary]
    active_client_id: Optional[str] = None
    active_channel_id: Optional[str] = None
    suggestions: ContentSuggestionsPayload


class ClientContentPlanMetadataResponse(ClientContentPlanResponse):
    yt_locales: Optional[dict] = None
    topic_id: Optional[str] = None
    thumbnail_reference_failed: bool = False


# Social Media Schemas
class SocialClientRequest(BaseModel):
    client_id: str
    return_to: Optional[str] = None
    setup_step: Optional[int] = None

class SocialInstagramMediaRequest(SocialClientRequest):
    limit: int = 30
    after: Optional[str] = None


class InstagramConfigSaveRequest(BaseModel):
    client_id: str
    app_id: str
    app_secret: Optional[str] = None


class InstagramConnectionSummary(BaseModel):
    connected: bool = False
    instagram_user_id: Optional[str] = None
    instagram_username: Optional[str] = None
    token_expires_at: Optional[str] = None
    connected_at: Optional[str] = None


class InstagramConfigResponse(BaseModel):
    client_id: str
    app_id: Optional[str] = None
    has_app_secret: bool = False
    uses_platform_app: bool = False
    redirect_uri: str
    connection: InstagramConnectionSummary


class InstagramConnectUrlResponse(BaseModel):
    authorization_url: str
    state: str


class InstagramMediaItem(BaseModel):
    id: str
    media_type: Optional[str] = None
    media_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    permalink: Optional[str] = None
    timestamp: Optional[str] = None
    caption: Optional[str] = None
    selected_as_reference: bool = False


class InstagramMediaUploadResponse(BaseModel):
    count: int

class FacebookConfigSaveRequest(BaseModel):
    client_id: str
    app_id: str
    app_secret: str

class FacebookConnectionSummary(BaseModel):
    connected: bool
    facebook_user_id: Optional[str] = None
    facebook_username: Optional[str] = None
    business_id: Optional[str] = None
    business_name: Optional[str] = None
    selected_page_id: Optional[str] = None
    selected_page_name: Optional[str] = None

class FacebookConfigResponse(BaseModel):
    app_id: Optional[str] = None
    has_app_secret: bool = False
    uses_platform_app: bool = False
    redirect_uri: str
    connection: FacebookConnectionSummary

class FacebookConnectUrlResponse(BaseModel):
    authorization_url: str
    state: str

class FacebookPageInfo(BaseModel):
    id: str
    name: str
    access_token: str

class FacebookPageSelectRequest(BaseModel):
    client_id: str
    page_id: str
    page_name: str
    page_access_token: str

class InstagramMediaResponse(BaseModel):
    media: List[InstagramMediaItem] = []
    reference_media: List[InstagramMediaItem] = []
    next_cursor: Optional[str] = None


class SocialScriptedItem(BaseModel):
    id: str
    topic_id: Optional[str] = None
    topic_text: str
    recommendation_score: float = 0.0
    format: Optional[str] = None
    video_type: Optional[str] = None
    title_en: Optional[str] = None
    title_hinglish: Optional[str] = None
    working_title: Optional[str] = None
    script: str


class SocialKeywordItem(BaseModel):
    topic_id: str
    topic_text: str
    recommendation_score: float = 0.0
    weight: str = "medium"


class SocialPostSourcesResponse(BaseModel):
    client_id: str
    scripts_generated_at: Optional[str] = None
    scripted_items: List[SocialScriptedItem] = []
    recommended_keywords: List[SocialKeywordItem] = []


class SocialKeywordPickRequest(BaseModel):
    client_id: str
    count: int = 3


class SocialKeywordPickResponse(BaseModel):
    selected_keywords: List[SocialKeywordItem] = []


class SocialPostDraftGenerateRequest(BaseModel):
    client_id: str
    source_type: str
    content_plan_item_id: Optional[str] = None
    topic_id: Optional[str] = None
    topic_text: Optional[str] = None
    custom_prompt: Optional[str] = None
    reference_media_ids: Optional[List[str]] = None
    reference_image_urls: Optional[str] = None
    # Extra metadata for Festive Posts sections so the UI does not parse topic_id.
    generation_origin: Optional[str] = None
    # Freeform Create Post pipeline: tip | educational | promotional | myth | announcement | other
    post_kind: Optional[str] = None

class SocialPostVersionsRequest(BaseModel):
    client_id: str
    source_type: str
    content_plan_item_id: Optional[str] = None
    topic_id: Optional[str] = None


class SocialPostPublishRequest(BaseModel):
    client_id: str
    post_id: str
    caption: str
    targets: List[str] = ["instagram"]
    topic_id: Optional[str] = None
    year: Optional[int] = None
    month: Optional[int] = None
    week: Optional[int] = None


class ContentReelPublishRequest(BaseModel):
    """Publish a Content-wizard reel (sample cut or public video_url) to IG/FB now."""

    client_id: str
    caption: str = ""
    title: str = ""
    targets: List[str] = ["instagram"]
    use_sample: bool = True
    video_url: Optional[str] = None


class ContentReelScheduleRequest(BaseModel):
    """Queue a Content-wizard reel for cron publish at scheduled_at (ISO / datetime-local)."""

    client_id: str
    caption: str = ""
    title: str = ""
    targets: List[str] = ["instagram"]
    scheduled_at: str
    use_sample: bool = True
    video_url: Optional[str] = None


class ContentReelPublishResponse(BaseModel):
    status: str = "published"
    post_id: Optional[str] = None
    instagram_post_id: Optional[str] = None
    instagram_permalink: Optional[str] = None
    facebook_post_id: Optional[str] = None
    facebook_permalink: Optional[str] = None
    video_url: Optional[str] = None
    detail: Optional[str] = None


class SocialPostActionRequest(BaseModel):
    client_id: str
    post_id: str


class SocialPostBrief(BaseModel):
    headline: str
    subheadline: str
    supporting_text: str
    caption: str
    cta: str


class SocialPostDraft(BaseModel):
    id: str
    client_id: str
    platform: str = "instagram"
    source_type: str
    topic_id: Optional[str] = None
    topic_text: str = ""
    content_plan_item_id: Optional[str] = None
    brief: SocialPostBrief
    image_status: str = "pending"
    image_model: Optional[str] = None
    image_url: Optional[str] = None
    reference_media_ids: List[str] = []
    status: str = "draft"
    is_selected: bool = False
    selected_at: Optional[str] = None
    created_at: str
    publish_status: str = "draft"
    publish_targets: List[str] = ["instagram"]
    queue_order: Optional[float] = None
    scheduled_at: Optional[str] = None
    video_url: Optional[str] = None
    media_type: Optional[str] = None
    # Extra metadata for Festive Posts sections so the UI does not parse topic_id.
    # cron-festival = auto column, manual-festival = manual section. 9 AM uses topic_id.
    generation_origin: Optional[str] = None
    post_kind: Optional[str] = None
    instagram_post_id: Optional[str] = None
    facebook_post_id: Optional[str] = None
    instagram_permalink: Optional[str] = None
    facebook_permalink: Optional[str] = None
    gbp_post_name: Optional[str] = None
    gbp_search_url: Optional[str] = None
    gbp_summary: Optional[str] = None

class SocialPostQueueAddRequest(BaseModel):
    post_id: str
    client_id: str
    targets: Optional[List[str]] = ["instagram"]
    scheduled_at: Optional[str] = None


class SocialPostScheduleTimeRequest(BaseModel):
    client_id: str
    post_id: str
    scheduled_at: str


class SocialPostManualDraftRequest(BaseModel):
    """Create a draft from an uploaded image + caption (designer / manual path)."""
    client_id: str
    topic_text: str
    caption: str
    image_url: str
    headline: Optional[str] = None
    subheadline: Optional[str] = None
    cta: Optional[str] = None
    post_kind: Optional[str] = None
    publish_targets: Optional[List[str]] = ["instagram"]


class SocialFestivalUploadRequest(BaseModel):
    """Create a manual festive draft from an uploaded image. Caption is still generated."""
    client_id: str
    custom_prompt: str
    image_url: str


class SocialPostQueueAddBulkRequest(BaseModel):
    post_ids: List[str]
    client_id: str
    targets: Optional[List[str]] = ["instagram"]


class SocialPostTargetsUpdateRequest(BaseModel):
    post_id: str
    client_id: str
    targets: List[str] = ["instagram"]


class SocialPostQueueRemoveRequest(BaseModel):
    client_id: str
    post_id: str

class SocialPostQueueReorderRequest(BaseModel):
    client_id: str
    ordered_post_ids: List[str]

class SocialPostQueueEditRequest(BaseModel):
    client_id: str
    post_id: str
    caption: str

class SocialScheduleSaveRequest(BaseModel):
    client_id: str
    frequency: str
    selected_days: List[str] = []
    auto_fallback: bool = False
    facebook_auto_publish: bool = False
    festive_auto_publish: bool = False
    festive_facebook_auto_publish: bool = False
    posts_per_day: int = 1

class SocialScheduleResponse(BaseModel):
    frequency: str = "off"
    selected_days: List[str] = []
    auto_fallback: bool = False
    facebook_auto_publish: bool = False
    festive_auto_publish: bool = False
    festive_facebook_auto_publish: bool = False
    posts_per_day: int = 1


class SocialPostDraftResponse(BaseModel):
    post: SocialPostDraft


class SocialPostVersionsResponse(BaseModel):
    posts: List[SocialPostDraft] = []
    current_post: Optional[SocialPostDraft] = None


# YouTube Channel Schemas
class YouTubeChannelInfo(BaseModel):
    id: str
    title: str
    description: str
    custom_url: Optional[str] = None
    published_at: str = ""
    view_count: int
    subscriber_count: int
    video_count: int
    language: Optional[str] = None


class YouTubeChannelListResponse(BaseModel):
    channels: List[YouTubeChannelInfo]
    active_client_id: Optional[str] = None
    active_channel_id: Optional[str] = None
    youtube_languages: List[dict] = []


class ChannelListRequest(BaseModel):
    client_id: Optional[str] = None


class ChannelGetRequest(BaseModel):
    channel_id: Optional[str] = None
    client_id: Optional[str] = None


class ChannelSelectRequest(BaseModel):
    channel_id: str
    client_id: Optional[str] = None


class ChannelDisconnectRequest(BaseModel):
    channel_id: str
    client_id: str


class ChannelLanguageAssignments(BaseModel):
    hinglish: List[str] = []
    arabic: List[str] = []
    russian: List[str] = []


class YoutubeLanguageChip(BaseModel):
    key: str = ""
    label: str = ""
    channel_ids: List[str] = []


class ChannelSetLanguagesRequest(BaseModel):
    client_id: str
    assignments: Optional[ChannelLanguageAssignments] = None
    languages: Optional[List[YoutubeLanguageChip]] = None


# YouTube Video Schemas
class YouTubeVideoInfo(BaseModel):
    id: str
    title: str
    published_at: str
    thumbnail_url: Optional[str] = None
    view_count: int
    like_count: int
    comment_count: int
    duration: Optional[str] = None
    duration_seconds: Optional[int] = 0
    duration_type: Optional[str] = "long"
    is_short: Optional[bool] = False
    short_link: Optional[str] = None
    privacy_status: Optional[str] = "public"  # public | unlisted | private
    notes: Optional[str] = ""
    metadata_fields: Optional[dict] = {}
    permalink: Optional[str] = None
    platform: Optional[str] = None
    channel_id: Optional[str] = None


class YouTubeVideoListResponse(BaseModel):
    videos: List[YouTubeVideoInfo]


class InstagramLibraryRequest(BaseModel):
    client_id: str


class VideoListRequest(BaseModel):
    channel_id: Optional[str] = None
    client_id: Optional[str] = None


class VideoGetRequest(BaseModel):
    video_id: str
    channel_id: Optional[str] = None
    client_id: Optional[str] = None


class VideoSyncRequest(BaseModel):
    channel_id: Optional[str] = None
    client_id: Optional[str] = None


class VideoUpdateRequest(BaseModel):
    video_id: str
    channel_id: Optional[str] = None
    client_id: Optional[str] = None
    notes: Optional[str] = None
    metadata_fields: Optional[dict] = None


# YouTube Analytics Schemas
class YouTubeAnalyticsRequest(BaseModel):
    start_date: date
    end_date: date
    client_id: Optional[str] = None
    channel_id: Optional[str] = None
    metrics: str = "views,comments,likes,dislikes,shares,estimatedMinutesWatched,averageViewDuration,subscribersGained,subscribersLost"
    dimensions: str = "day"
    sort: Optional[str] = "day"


class YouTubeAnalyticsRow(BaseModel):
    dimension_value: str
    metrics: dict


class YouTubeAnalyticsResponse(BaseModel):
    column_headers: List[str]
    rows: List[List[Any]]


# Google OAuth
class GoogleLoginRequest(BaseModel):
    client_id: str


# Monthly YouTube AI reports
class ReportListRequest(BaseModel):
    client_id: str
    platform: Optional[str] = None


class ReportGetRequest(BaseModel):
    report_id: str


class ReportGenerateRequest(BaseModel):
    client_id: str
    report_month: Optional[str] = None  # YYYY-MM; default = previous calendar month
    channel_ids: Optional[List[str]] = None
    platform: Optional[str] = None


class ReportRefineRequest(BaseModel):
    report_id: str
    prompt: str


class ReportRefineHistoryItem(BaseModel):
    prompt: str
    created_at: str


class ReportSummary(BaseModel):
    id: str
    client_id: str
    report_month: str
    previous_month: Optional[str] = None
    ai_videos_started_from: Optional[str] = None
    channel_ids: List[str] = []
    platform: str = "youtube"
    status: str
    error: Optional[str] = None
    has_metrics_cache: bool = False
    refine_history: List[ReportRefineHistoryItem] = []
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class ReportListResponse(BaseModel):
    reports: List[ReportSummary]


class ReportDetailResponse(BaseModel):
    id: str
    client_id: str
    report_month: str
    previous_month: Optional[str] = None
    ai_videos_started_from: Optional[str] = None
    channel_ids: List[str] = []
    platform: str = "youtube"
    status: str
    error: Optional[str] = None
    has_metrics_cache: bool = False
    narrative: Optional[dict] = None
    metrics_summary: Optional[dict] = None
    refine_history: List[ReportRefineHistoryItem] = []
    html_url: Optional[str] = None
    pdf_url: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class WeeklyTrackerGetRequest(BaseModel):
    client_id: str
    year: int
    month: int
    week: int


class WeeklyTrackerMonthSummaryRequest(BaseModel):
    client_id: str
    year: int
    month: int


class WeeklyTrackerWeekSummary(BaseModel):
    week: int
    out: int
    total: int
    to_start: int


class WeeklyTrackerMonthSummaryResponse(BaseModel):
    weeks: List[WeeklyTrackerWeekSummary] = []


class WeeklyTrackerPocSummaryRequest(BaseModel):
    year: int
    month: int


class WeeklyTrackerPocClientSummary(BaseModel):
    client_id: str
    name: str
    weeks: List[WeeklyTrackerWeekSummary] = []


class WeeklyTrackerPocSummaryResponse(BaseModel):
    weeks: List[WeeklyTrackerWeekSummary] = []
    clients: List[WeeklyTrackerPocClientSummary] = []


class WeeklyTrackerDestination(BaseModel):
    id: str
    language: Optional[str] = None
    platform: str
    url: str = ""
    label: Optional[str] = None


class WeeklyTrackerAttachment(BaseModel):
    id: str
    name: str = ""
    url: str
    content_type: Optional[str] = None


class WeeklyTrackerNote(BaseModel):
    id: str
    text: str = ""
    language: str = "all"
    attachments: List[WeeklyTrackerAttachment] = []
    created_by: str = ""
    created_at: str = ""


class WeeklyTrackerDoctorFile(BaseModel):
    id: str
    name: str = ""
    url: str
    created_by: str = ""
    created_at: str = ""


class WeeklyTrackerExtraSlot(BaseModel):
    id: str
    label: str = "Extra"
    platform: str = "other"


class WeeklyTrackerStructure(BaseModel):
    platforms: List[str] = []
    extra_slots: List[WeeklyTrackerExtraSlot] = []
    hidden_cells: List[str] = []


class WeeklyTrackerAssets(BaseModel):
    script_url: str = ""
    script_text: str = ""
    script_source: str = ""
    audio_url: str = ""
    video_url: str = ""


class WeeklyTrackerCard(BaseModel):
    id: str
    type: str
    title: str = ""
    started: bool = False
    collapsed: bool = True
    sort_order: int = 0
    stage: str = "planned"
    is_default: bool = False
    assets: WeeklyTrackerAssets = Field(default_factory=WeeklyTrackerAssets)
    destinations: List[WeeklyTrackerDestination] = []
    structure: WeeklyTrackerStructure = Field(default_factory=WeeklyTrackerStructure)
    generated_post_ids: List[str] = []
    destination_post_ids: Dict[str, str] = {}
    feedback_notes: List[WeeklyTrackerNote] = []
    doctor_notes: List[WeeklyTrackerNote] = []
    editor_notes: List[WeeklyTrackerNote] = []
    doctor_files: List[WeeklyTrackerDoctorFile] = []
    content_plan_item_id: Optional[str] = None
    topic_id: Optional[str] = None


class WeeklyTrackerAttachScriptRequest(BaseModel):
    client_id: str
    item_id: str
    year: int
    month: int
    week: int
    card_id: Optional[str] = None


class WeeklyTrackerScriptLinksRequest(BaseModel):
    client_id: str


class WeeklyTrackerSaveRequest(BaseModel):
    client_id: str
    year: int
    month: int
    week: int
    cards: List[WeeklyTrackerCard]


class WeeklyTrackerNoteAddRequest(BaseModel):
    client_id: str
    year: int
    month: int
    week: int
    card_id: str
    section: str  # feedback | doctor | editor
    text: str = ""
    language: str = "all"
    attachments: List[WeeklyTrackerAttachment] = []


class WeeklyTrackerDoc(BaseModel):
    id: str
    client_id: str
    year: int
    month: int
    week: int
    cards: List[dict] = []
    languages: List[str] = []
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


class WeeklyTrackerResponse(BaseModel):
    tracker: WeeklyTrackerDoc
    languages: List[str] = []
    delay_proof_required: bool = False


class CustomTrackerTask(BaseModel):
    id: str
    title: str = ""
    done: bool = False
    due_date: str = ""
    comment: str = ""


class CustomTrackerGetRequest(BaseModel):
    client_id: str


class CustomTrackerSaveRequest(BaseModel):
    client_id: str
    tasks: List[CustomTrackerTask] = []


class CustomTrackerDoc(BaseModel):
    id: str
    client_id: str
    tasks: List[CustomTrackerTask] = []
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


class CustomTrackerResponse(BaseModel):
    tracker: CustomTrackerDoc


class TrackerSheetClientSummary(BaseModel):
    client_id: str
    name: str


class TrackerSheetClientsResponse(BaseModel):
    clients: List[TrackerSheetClientSummary] = []


class TrackerSheetWeeklyRequest(BaseModel):
    client_id: str
    year: int
    month: int


class TrackerSheetWeeklyRow(BaseModel):
    week: int
    card_id: str
    row_key: str
    content_type: str
    content_type_label: str
    stage: str
    stage_label: str
    links: List[str] = []


class TrackerSheetWeeklyResponse(BaseModel):
    year: int
    month: int
    rows: List[TrackerSheetWeeklyRow] = []
    comments: Dict[str, str] = {}


class TrackerSheetCustomRequest(BaseModel):
    client_id: str
    year: int
    month: int


class TrackerSheetCustomWeek(BaseModel):
    week: int
    categories: List[dict] = []


class TrackerSheetCustomResponse(BaseModel):
    year: int
    month: int
    weeks: List[TrackerSheetCustomWeek] = []


class TrackerSheetCommentSaveRequest(BaseModel):
    client_id: str
    year: int
    month: int
    week: int
    row_key: str
    comment: str = ""


class TrackerSheetCommentSaveResponse(BaseModel):
    comment: dict


class TrackerSheetAllRequest(BaseModel):
    year: int
    month: int


class TrackerSheetAllRow(BaseModel):
    source: str
    client_id: str
    client_name: str
    task: str
    status: str
    status_id: str = ""
    due_date: str = ""
    comment: str = ""
    href: str = ""
    week: int = 0
    year: int = 0
    month: int = 0
    completed: bool = False
    tone: str = "pending"
    content_type: str = ""
    task_id: str = ""
    home_section: str = "weekly"


class TrackerSheetMonthlyClient(BaseModel):
    client_id: str
    name: str = ""
    onboarding_date: str = ""
    verification_date: str = ""
    cycle_index: int = 1
    cycle_start: str = ""
    cycle_end: str = ""
    total: int = 0
    ideal: int = 0
    completed: int = 0
    process: int = 0


class TrackerSheetAllResponse(BaseModel):
    year: int
    month: int
    rows: List[TrackerSheetAllRow] = []
    monthly_clients: List[TrackerSheetMonthlyClient] = []


class ContentVideoPostedUrl(BaseModel):
    url: str
    posted_at: str
    channel_id: Optional[str] = None
    language: Optional[str] = None
    youtube_id: Optional[str] = None
    post_id: Optional[str] = None


class ContentVideoSourceUrl(BaseModel):
    url: str
    posted_at: str
    kind: str  # youtube | social
    channel_id: Optional[str] = None
    language: Optional[str] = None


class ContentVideo(BaseModel):
    id: str
    client_id: str
    topic_id: str
    topic_text: str = ""
    source: str = "manual"  # script | manual
    content_plan_item_id: Optional[str] = None
    yt_locales: Dict[str, YouTubeLocaleMetadata] = {}
    yt_title: Optional[str] = None
    yt_description: Optional[str] = None
    yt_tags: Optional[List[str]] = None
    yt_thumbnail_url: Optional[str] = None
    yt_thumbnail_prompt: Optional[str] = None
    yt_thumbnail_error: Optional[str] = None
    youtube_urls: List[ContentVideoPostedUrl] = []
    instagram_urls: List[ContentVideoPostedUrl] = []
    facebook_urls: List[ContentVideoPostedUrl] = []
    source_urls: List[ContentVideoSourceUrl] = []
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class DoctorReferenceField(BaseModel):
    id: str
    label: str = ""
    value: str = ""


class DoctorReferenceSection(BaseModel):
    id: str
    title: str
    is_default: bool = False
    fields: List[DoctorReferenceField] = []


class DoctorReferenceGetRequest(BaseModel):
    client_id: str


class DoctorReferenceSaveRequest(BaseModel):
    client_id: str
    sections: List[DoctorReferenceSection]


class DoctorReferenceDoc(BaseModel):
    id: str
    client_id: str
    sections: List[DoctorReferenceSection] = []
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


class DoctorReferenceResponse(BaseModel):
    reference: DoctorReferenceDoc


class ClientCredentialItem(BaseModel):
    id: str
    service: str = ""
    username: str = ""
    password: str = ""
    notes: str = ""


class ClientCredentialsGetRequest(BaseModel):
    client_id: str


class ClientCredentialsSaveRequest(BaseModel):
    client_id: str
    credentials: List[ClientCredentialItem]


class ClientCredentialsDoc(BaseModel):
    id: str
    client_id: str
    credentials: List[ClientCredentialItem] = []
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


class ClientCredentialsResponse(BaseModel):
    credentials: ClientCredentialsDoc


class VideoUploadChannel(BaseModel):
    channel_id: str
    drive_link: str
    title: str
    description: str = ""
    tags: List[str] = []
    thumbnail_url: Optional[str] = None
    language: Optional[str] = None


class VideoUploadRequest(BaseModel):
    client_id: str
    channel_id: str = ""
    drive_link: str = ""
    title: str = ""
    description: str = ""
    tags: List[str] = []
    thumbnail_url: Optional[str] = None
    post_to_youtube: bool = True
    post_to_instagram: bool = False
    post_to_facebook: bool = False
    topic_id: Optional[str] = None
    language: Optional[str] = None
    social_source_url: Optional[str] = None
    social_drive_link: Optional[str] = None
    channels: List[VideoUploadChannel] = []
    stream_progress: bool = False
    youtube_privacy: Literal["public", "unlisted", "private"] = "public"
    youtube_timing: Literal["immediate", "scheduled"] = "immediate"
    youtube_publish_at: Optional[str] = None


# Google Business Profile request bodies
class GbpClientRequest(BaseModel):
    client_id: str


class GbpLocationSelectRequest(BaseModel):
    client_id: str
    location_ids: List[str] = []


class GbpActiveLocationRequest(BaseModel):
    client_id: str
    location_id: str
    posts_per_day: Optional[int] = None
    reference_urls: List[str] = []
    topic_type: str = "STANDARD"
    event_title: str = ""
    event_start: str = ""
    event_end: str = ""
    coupon_code: str = ""


class GbpProfilePatchRequest(BaseModel):
    client_id: str
    location_id: str
    update_mask: List[str] = []
    location: Dict[str, Any] = {}
    update_appointment: bool = False
    appointment_uri: str = ""


class GbpCategorySearchRequest(BaseModel):
    client_id: str
    query: str = ""
    region_code: str = "IN"


class GbpReviewsListRequest(BaseModel):
    client_id: str
    location_id: Optional[str] = None
    rating: Optional[int] = None
    unanswered_only: bool = False
    page_token: Optional[str] = None


class GbpReviewThemesRequest(BaseModel):
    client_id: str
    reviews: List[Dict[str, Any]] = []


class GbpReviewReplyRequest(BaseModel):
    client_id: str
    review_name: str
    comment: str


class GbpReviewReplyDeleteRequest(BaseModel):
    client_id: str
    review_name: str


class GbpDraftPublishRequest(BaseModel):
    client_id: str
    draft_id: str
    comment: Optional[str] = None


class GbpSettingsRequest(BaseModel):
    client_id: str
    auto_reply_mode: str = "off"
    skip_one_star: bool = True
    skip_angry: bool = True
    agent_instructions: str = ""


class GbpPerformanceRequest(BaseModel):
    client_id: str
    location_id: Optional[str] = None
    start_date: str
    end_date: str


class GbpPostWriteRequest(BaseModel):
    client_id: str
    location_id: str
    summary: str
    topic_type: str = "STANDARD"
    source_url: Optional[str] = None
    cta_type: Optional[str] = None
    cta_url: Optional[str] = None
    event_title: Optional[str] = None
    event_start: Optional[str] = None
    event_end: Optional[str] = None
    coupon_code: Optional[str] = None
    post_name: Optional[str] = None


class GbpNamedDeleteRequest(BaseModel):
    client_id: str
    name: str


class GbpPostScheduleRequest(BaseModel):
    client_id: str
    location_id: str
    frequency: str = "off"
    selected_days: List[str] = []
    posts_per_day: int = 1
    autopublish: bool = False


class GbpPostDraftRequest(BaseModel):
    client_id: str
    location_id: str
    draft_id: str = ""
    summary: Optional[str] = None
    draft_ids: List[str] = []


class GbpOptimizeRefreshRequest(BaseModel):
    client_id: str
    location_id: str
    force: bool = False
    include_search_keywords: bool = True


class GbpOptimizeRunRequest(BaseModel):
    client_id: str
    location_id: str
    instruction: str = ""
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class GbpOptimizeApplyRequest(BaseModel):
    client_id: str
    location_id: str
    description: str = ""
    added_services: List[str] = []


class GbpApplyLogRequest(BaseModel):
    client_id: str
    location_id: str
    kind: str
    before: str = ""
    after: str = ""
    summary: str = ""


class GbpResultsRequest(BaseModel):
    client_id: str
    location_id: str
    range_a_start: str = ""
    range_a_end: str = ""
    range_b_start: str = ""
    range_b_end: str = ""
