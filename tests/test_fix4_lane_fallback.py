import unittest

import main


class Fix4LaneFallbackTests(unittest.TestCase):
    def test_random_lane_rejects_gta_source(self):
        self.assertEqual(main._detect_game_from_source("Viral_Clips/fortnite_match.mp4"), "Fortnite")
        self.assertIn("GTA 6", main._detect_game_from_source("GTA_Clips/[GTA6]_Clip_316.mp4"))

    def test_challenge_template_is_game_specific_and_structurally_valid(self):
        package = main._metadata_template_package(
            "Fortnite_Clips/fortnite_poi.mp4",
            "Fortnite",
            "fortnite",
            "challenge",
            {"selected": {"name": "Loot Lake", "playing": 24500}},
        )
        self.assertEqual(package["actual_game"], "Fortnite")
        self.assertIn("Fortnite", package["title"])
        self.assertIn("No-Build", package["script"])
        self.assertTrue(package["metadata_fallback"])
        main._loopify_script(package["script"], allow_single_number=True)
        main._validate_game_consistency(package["title"], package["script"], "Fortnite")

    def test_facts_template_names_exact_game_and_topic(self):
        package = main._metadata_template_package(
            "Minecraft_Clips/minecraft_build.mp4",
            "Minecraft",
            "facts",
            "myth_fact",
            {"news": []},
        )
        self.assertIn("Minecraft", package["title"])
        self.assertIn("Minecraft", package["script"])
        self.assertTrue(package["script"].endswith("?"))
        main._loopify_script(package["script"], allow_single_number=True)

    def test_ranking_template_uses_real_trend_rows(self):
        rows = [
            {"name": "Experience A", "playing": 30000},
            {"name": "Experience B", "playing": 20000},
            {"name": "Experience C", "playing": 10000},
        ]
        package = main._metadata_template_package(
            "Roblox_Clips/roblox.mp4", "Roblox", "roblox", "ranking",
            {"roblox_trends": rows},
        )
        self.assertIn("30,000", package["script"])
        self.assertIn("Experience A", package["script"])
        main._loopify_script(package["script"], allow_single_number=True)


if __name__ == "__main__":
    unittest.main()
