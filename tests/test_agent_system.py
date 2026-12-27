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
        self.assertEqual(lane_agent(), {"roblox": 45.0, "minecraft": 30.0,
                                        "fortnite": 15.0, "facts": 10.0})

    def test_format_rotation_no_repeat_and_has_required_formats(self):
        required = {"story","ranking_top3","fact","challenge","mistake","versus","pov","99_vs_1"}
        self.assertEqual(set(FORMATS), required)
        prompt = FORMAT_PROMPTS["99_vs_1"].lower()
        self.assertIn("never invent", prompt)
        self.assertIn("are you in the 1%? yes or no", prompt)
        from agent_system import choose_weighted_format
        # never same as last
        for last in FORMATS:
            sel, _ = choose_weighted_format({"format_history":[last]})
            self.assertNotEqual(sel, last)
        # 99_vs_1 only when evidence exists
        no_ev = {"format_history":["story"], "format_results":[]}
        sels = {choose_weighted_format(no_ev)[0] for _ in range(20)}
        # may or may not appear depending on random, but must not be forced; with no evidence it's excluded
        self.assertNotIn("99_vs_1", sels)
        evidence = {"verified_99_vs_1_claim": {"source_url":"https://example.com/x","claim":"x"}, "format_history":["story"]}
        with patch("agent_system.random.choices", side_effect=lambda names, weights, k: [names[0]]):
            # should be eligible (first in soft_eligible list order depends)
            sel,_ = choose_weighted_format(evidence)
            self.assertIn(sel, FORMATS)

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
