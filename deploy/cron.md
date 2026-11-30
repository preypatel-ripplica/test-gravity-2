# Plug social cron (IST)

Publish and festive jobs are triggered by HTTP cron against the backend.
Times below are **Asia/Kolkata (IST)**.

## Required: exact-time publish (statics + reels)

Run **every 15 minutes** so posts with `scheduled_at` fire within about 15 minutes of the chosen IST time:

```cron
*/15 * * * * curl -fsS -X POST -H "X-Cron-Secret: gravity-cron-secret" "https://plugai.ripplica.com/cron/social.publish-scheduled"
```

Cloud Scheduler schedule: `*/15 * * * *`, timezone `Asia/Kolkata`.

Do **not** leave this on a once-daily 09:00 schedule — timed statics and reels will sit until that hour (or be skipped).

The endpoint:

- Publishes all due `scheduled_at` queue items (image statics and Content reels), ignoring Frequency / once-per-day caps.
- Claims each post atomically (`queued` → `publishing`) so overlapping ticks cannot double-post.
- Still runs undated Frequency / festive auto paths with their existing daily guards.

## Festive draft generation

```cron
0 1 * * * curl -fsS -X POST -H "X-Cron-Secret: gravity-cron-secret" "https://plugai.ripplica.com/cron/social.generate-festivals"
```

## Secret

Header: `X-Cron-Secret: gravity-cron-secret` (same value the backend checks today).
