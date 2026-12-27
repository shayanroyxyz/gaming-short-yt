"""US Eastern publish-slot helpers. No network calls and no upload side effects."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
PUBLISH_SLOTS = ((0, 17), (9, 17), (12, 17), (15, 17), (18, 17), (21, 17))


def next_eastern_publish_at(now=None):
    """Return the next scheduled slot as an aware UTC datetime, DST-safe."""
    current = now.astimezone(EASTERN) if now else datetime.now(EASTERN)
    for day_offset in range(0, 3):
        day = (current + timedelta(days=day_offset)).date()
        for hour, minute in PUBLISH_SLOTS:
            candidate = datetime.combine(day, time(hour, minute), tzinfo=EASTERN)
            if candidate > current:
                return candidate.astimezone(timezone.utc)
    raise RuntimeError("Could not calculate a future Eastern publish slot")


def youtube_scheduled_status(publish_at):
    """Build the YouTube status payload; caller must still require explicit upload approval."""
    value = publish_at
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("publishAt must include a timezone")
    value = value.astimezone(timezone.utc)
    if value <= datetime.now(timezone.utc):
        raise ValueError("publishAt must be in the future")
    return {"privacyStatus": "private", "publishAt": value.isoformat().replace("+00:00", "Z"),
            "selfDeclaredMadeForKids": False}
