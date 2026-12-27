import unittest

import main


class Fix4LaneFallbackTests(unittest.TestCase):
    def test_explicit_filename_game_overrides_wrong_folder_label(self):
        self.assertEqual(
            main._detect_game_from_source("Fortnite_Clips/[GTA6]_Clip_316.mp4"),
            "GTA 6",
        )
        self.assertEqual(
            main._detect_game_from_source("Minecraft_Clips/[Fortnite]_Clip_001.mp4"),
            "Fortnite",
        )

    def test_random_lane_accepts_only_configured_games(self):
        self.assertTrue(main._lane_matches_source("random_viral", "Roblox_Clips/roblox_match.mp4"))
        self.assertTrue(main._lane_matches_source("random_viral", "Fortnite_Clips/fortnite_match.mp4"))
        self.assertTrue(main._lane_matches_source("random_viral", "Minecraft_Clips/minecraft_match.mp4"))
        self.assertFalse(main._lane_matches_source("random_viral", "GTA_Clips/[GTA6]_Clip_316.mp4"))
        self.assertFalse(main._lane_matches_source("random_viral", "Viral_Clips/unknown_game.mp4"))
        self.assertIn("GTA 6", main._detect_game_from_source("GTA_Clips/[GTA6]_Clip_316.mp4"))

    def test_every_metadata_fallback_names_same_game_in_title_and_script(self):
        for lane, game, fname in (
            ("fortnite", "Fortnite", "Fortnite_Clips/fortnite_poi.mp4"),
            ("minecraft", "Minecraft", "Minecraft_Clips/minecraft_build.mp4"),
            ("facts", "Roblox", "Roblox_Clips/roblox_world.mp4"),
            ("random_viral", "Minecraft", "Minecraft_Clips/minecraft_world.mp4"),
        ):
            package = main._metadata_template_package(fname, game, lane, "storytelling", {})
            self.assertIn(game, package["title"])
            self.assertIn(game, package["script"])
            main._validate_game_consistency(package["title"], package["script"], game)
            main._loopify_script(package["script"], allow_single_number=True)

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
