import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from schedule_utils import next_eastern_publish_at, youtube_scheduled_status
import agent_system


class Fix4ScheduleTests(unittest.TestCase):
    def test_next_slot_uses_eastern_dst_zone(self):
        now = datetime(2027, 7, 1, 12, 0, tzinfo=ZoneInfo("America/New_York"))
        slot = next_eastern_publish_at(now)
        self.assertEqual(slot.tzinfo, timezone.utc)
        self.assertEqual(slot.hour, 16)  # 12:17 PM EDT = 16:17 UTC
        self.assertEqual(slot.minute, 17)

    def test_youtube_status_is_private_and_scheduled(self):
        future = datetime(2030, 1, 1, 15, 17, tzinfo=timezone.utc)
        payload = youtube_scheduled_status(future)
        self.assertEqual(payload["privacyStatus"], "private")
        self.assertEqual(payload["publishAt"], "2030-01-01T15:17:00Z")

    def test_challenge_is_a_gameplay_format(self):
        self.assertIn("challenge", agent_system.FORMATS)
        self.assertIn("non-weapon", agent_system.FORMAT_PROMPTS["challenge"])
        self.assertIn("safe in-game constraint", agent_system.FORMAT_PROMPTS["challenge"])

    def test_weighted_format_uses_persistent_results(self):
        state = {"format_results": [
            {"format": "storytelling", "views": 1000},
            {"format": "storytelling", "views": 1200},
            {"format": "ranking", "views": 100},
        ], "format_history": []}
        selected, reason = agent_system.choose_weighted_format(state)
        self.assertIn(selected, agent_system.FORMATS)
        self.assertIn("observed mean views", reason)


if __name__ == "__main__":
    unittest.main()
