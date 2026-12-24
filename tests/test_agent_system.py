import unittest
from agent_system import (
    LANES, FORMATS, lane_agent, script_agent, caption_agent,
    quality_gate, tag_agent, scheduler_agent, analytics_agent,
)

class AgentSystemTests(unittest.TestCase):
    def test_lane_weights_sum_to_100(self):
        self.assertAlmostEqual(sum(lane_agent().values()), 100.0, places=1)
        self.assertEqual(set(lane_agent()), set(LANES))

    def test_us_english_script_gate(self):
        self.assertTrue(script_agent("3 players broke the record. Would you try it?")[0])
        self.assertFalse(script_agent("Yeh kya hai?")[0])

    def test_caption_drift_limit(self):
        self.assertTrue(caption_agent([{"start": 1.0, "reference_start": 1.2}])[0])
        self.assertFalse(caption_agent([{"start": 1.0, "reference_start": 1.31}])[0])

    def test_quality_gate(self):
        self.assertTrue(quality_gate("Roblox: 3 doors hide one secret", "secret", "secret door footage", True)[0])
        self.assertFalse(quality_gate("Crazy gameplay", "secret", "secret door footage", True)[0])
        self.assertFalse(quality_gate("Real title", "secret", "unrelated clip", True)[0])

    def test_platform_tags_separate(self):
        tags = tag_agent("roblox")
        self.assertIn("shorts", tags["youtube"])
        self.assertIn("reels", tags["instagram"])
        self.assertNotEqual(tags["youtube"], tags["facebook"])

    def test_analytics_never_invents_sample(self):
        self.assertEqual(analytics_agent({})["sample_size"], 0)
        self.assertEqual(analytics_agent({})["recommendation"], "insufficient_data")

if __name__ == "__main__":
    unittest.main()
