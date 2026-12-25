import unittest
from unittest.mock import patch
from agent_system import (
    LANES, FORMATS, FORMAT_PROMPTS, lane_agent, script_agent, caption_agent,
    quality_gate, tag_agent, scheduler_agent, analytics_agent,
)

class AgentSystemTests(unittest.TestCase):
    def test_lane_weights_sum_to_100(self):
        self.assertAlmostEqual(sum(lane_agent().values()), 100.0, places=1)
        self.assertEqual(set(lane_agent()), set(LANES))
        self.assertEqual(lane_agent(), {"roblox": 40.0, "fortnite": 25.0,
                                        "minecraft": 20.0, "facts": 10.0, "random_viral": 5.0})

    def test_99_vs_1_format_is_first_weighted_and_evidence_gated(self):
        self.assertEqual(FORMATS[0], "99_vs_1")
        prompt = FORMAT_PROMPTS["99_vs_1"].lower()
        self.assertIn("never invent a percentage", prompt)
        self.assertIn("survey", prompt)
        self.assertIn("are you in the 1%? yes or no", prompt)
        from agent_system import choose_weighted_format
        self.assertNotEqual(choose_weighted_format({})[0], "99_vs_1")
        evidence = {"verified_99_vs_1_claim": {
            "source_url": "https://example.com/verified-survey",
            "claim": "A cited survey documents the player knowledge split."
        }}
        with patch("agent_system.random.choices", side_effect=lambda names, weights, k: [names[0]]):
            self.assertEqual(choose_weighted_format(evidence)[0], "99_vs_1")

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
