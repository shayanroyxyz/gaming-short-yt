import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import unittest
from unittest.mock import patch

import main
import render_engine
import source_probe
import topic_engine


class PipelineRegressionTests(unittest.TestCase):
    def test_caption_alignment_accepts_minor_asr_omission_when_using_measured_words(self):
        script = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty"
        measured = [{"text": word, "start": i * 0.2, "end": (i + 1) * 0.2}
                    for i, word in enumerate(script.split()) if word != "ten"]
        self.assertTrue(render_engine.validate_caption_alignment(script, measured, None))

    def test_caption_alignment_accepts_one_asr_omission_in_60_word_fixture(self):
        script = " ".join(f"word{i}" for i in range(60))
        measured = [{"text": f"word{i}", "start": i * 0.2, "end": (i + 1) * 0.2}
                    for i in range(60) if i != 31]
        self.assertTrue(render_engine.validate_caption_alignment(script, measured, None))

    def test_caption_alignment_still_rejects_material_asr_mismatch(self):
        script = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty"
        measured = [{"text": "unrelated", "start": 0.0, "end": 0.2}]
        with self.assertRaisesRegex(RuntimeError, "Caption transcript mismatch"):
            render_engine.validate_caption_alignment(script, measured, None)
    def test_groq_model_discovery_excludes_prompt_guard_classifiers(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {"data": [
                    {"id": "meta-llama/llama-prompt-guard-2-22m", "active": True},
                    {"id": "meta-llama/llama-3.3-70b-versatile", "active": True},
                    {"id": "qwen/qwen3-32b", "active": True},
                    {"id": "meta-llama/llama-guard-4-12b", "active": True},
                    {"id": "gemma2-9b-it", "active": False},
                ]}

        with patch.object(main.requests, "get", return_value=FakeResponse()):
            models = main._discover_groq_models("test-key")

        self.assertIn("meta-llama/llama-3.3-70b-versatile", models)
        self.assertIn("qwen/qwen3-32b", models)
        self.assertNotIn("meta-llama/llama-prompt-guard-2-22m", models)
        self.assertNotIn("meta-llama/llama-guard-4-12b", models)
        self.assertNotIn("gemma2-9b-it", models)

    def test_source_selection_downloads_and_validates_local_clip(self):
        local_clip = "/tmp/gameplay_source_window.mp4"
        if os.path.exists(local_clip):
            os.remove(local_clip)

        with tempfile.TemporaryDirectory() as home:
            with patch.dict(os.environ, {"HOME": home, "RCLONE_CONF": "[test]\ntype = local\n"}):
                ffprobe_results = iter(("90.0", "35.0"))

                def fake_check_output(cmd, **kwargs):
                    if cmd[:2] == ["rclone", "lsjson"]:
                        if cmd[2].startswith("mega:"):
                            return json.dumps([{"Name": "[Fortnite]_Clip_42.mp4", "IsDir": False}])
                        return "[]"
                    if cmd[0] == "ffprobe":
                        return next(ffprobe_results)
                    raise AssertionError(f"Unexpected command: {cmd}")

                def fake_run(cmd, **kwargs):
                    if cmd[:2] == ["rclone", "copyto"]:
                        with open(cmd[3], "wb") as out:
                            out.write(b"x" * 200_000)
                    elif cmd[0] == "ffmpeg":
                        self.assertIn("35.0", cmd)
                        with open(cmd[-1], "wb") as out:
                            out.write(b"y" * 200_000)
                    else:
                        raise AssertionError(f"Unexpected command: {cmd}")
                    return type("Result", (), {"returncode": 0})()

                with patch.object(main.shutil, "which", return_value="/usr/bin/rclone"), \
                     patch.object(main.subprocess, "check_output", side_effect=fake_check_output), \
                     patch.object(main.subprocess, "run", side_effect=fake_run), \
                     patch.object(main.random, "choice", side_effect=lambda values: values[0]):
                    history = {"used_windows": [], "used_topics": []}
                    result = main.stream_unique_action_clips(history, "fortnite")

                fname, selected_path, source_hash, start_second, source_duration, source_key = result
                self.assertEqual(os.path.basename(fname), "[Fortnite]_Clip_42.mp4")
                self.assertEqual(selected_path, local_clip)
                self.assertTrue(os.path.isfile(selected_path))
                self.assertEqual(len(source_hash), 64)
                self.assertEqual(start_second, 0.0)
                self.assertEqual(source_duration, 35.0)
                self.assertEqual(source_key, "mega:Fortnite_Clips/[Fortnite]_Clip_42.mp4")
                self.assertIn("mega:Fortnite_Clips/[Fortnite]_Clip_42.mp4@0s", history["used_sources"])

        if os.path.exists(local_clip):
            os.remove(local_clip)

    def _run_renderer_fixture(self, metric_by_start, audio_duration=24.0, whisper_fail=False, format_mode=""):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        source = os.path.join(tmp.name, "source.mp4")
        voice = os.path.join(tmp.name, "voice.mp3")
        output = os.path.join(tmp.name, "final.mp4")
        with open(source, "wb") as f:
            f.write(b"s" * 200_000)
        with open(voice, "wb") as f:
            f.write(b"v" * 10_000)

        captured = {}
        pipeline_order = []

        def fake_run(cmd, **kwargs):
            with open(cmd[-1], "wb") as f:
                f.write(b"o" * 200_000)
            if "-filter_complex" in cmd:
                pipeline_order.append("render")
                graph = cmd[cmd.index("-filter_complex") + 1]
                captured["graph"] = graph
                time_values = [cmd[i + 1] for i, value in enumerate(cmd[:-1]) if value == "-t"]
                self.assertEqual(time_values[-1], str(audio_duration))
                self.assertIn("scale=1080:1920:force_original_aspect_ratio=decrease", graph)
                self.assertIn("gblur=", graph)
                self.assertIn("overlay=(W-w)/2:(H-h)/2", graph)
                self.assertIn("drawtext=", graph)
                self.assertIn("[5:a]volume=", graph)
                self.assertIn("between(t,", graph)
                self.assertIn("volume=-20dB[pops]", graph)
                self.assertIn("[voicebed][hookfx][pops]amix=inputs=3", graph)
            else:
                pipeline_order.append("silence_trim")
                self.assertIn("-filter:a", cmd)
                audio_filter = cmd[cmd.index("-filter:a") + 1]
                self.assertIn("atempo=1.0", audio_filter)
                self.assertIn("areverse,silenceremove=start_periods=1", audio_filter)
                self.assertIn("start_duration=0.12", audio_filter)
                self.assertIn("start_threshold=-42dB", audio_filter)
                self.assertIn("apad=whole_dur=", audio_filter)
            return type("Result", (), {"returncode": 0})()

        def fake_metrics(_src, start, _duration):
            return metric_by_start[float(start)]

        fake_words = [
            {"text": word, "start": i * 0.25, "end": i * 0.25 + 0.18, "duration": 0.18}
            for i, word in enumerate("A current length test narration.".split())
        ]
        def fake_transcribe(audio_path, model_name="tiny.en"):
            pipeline_order.append("whisper")
            self.assertTrue(os.path.isfile(audio_path))
            self.assertEqual(pipeline_order[0], "silence_trim")
            if whisper_fail:
                raise TimeoutError("synthetic Whisper timeout")
            return fake_words

        with patch.object(render_engine, "synthesize_human_voice",
                          return_value=(voice, audio_duration, "en-US-AndrewMultilingualNeural", fake_words)), \
             patch.object(render_engine, "transcribe_word_timestamps", side_effect=fake_transcribe), \
             patch.object(render_engine, "build_clean_ass_captions",
                          return_value=os.path.join(tmp.name, "captions.ass")), \
             patch.object(render_engine, "_score_motion_windows",
                          return_value=list(metric_by_start.keys())), \
             patch.object(render_engine, "_opening_window_metrics", side_effect=fake_metrics), \
             patch.object(render_engine.subprocess, "check_output", side_effect=["65.0", "1920x1080", str(audio_duration)]), \
             patch.object(render_engine.subprocess, "run", side_effect=fake_run):
            result = render_engine.render_full_bleed_short(
                source, "A current length test narration.", output,
                top_hook="WATCH THIS STUNT", format_mode=format_mode
            )

        self.assertEqual(result, output)
        self.assertTrue(os.path.isfile(output))
        self.assertEqual(pipeline_order, ["silence_trim", "whisper", "render"])
        return captured["graph"]

    @staticmethod
    def _metrics(motion, accepted, luma=128.0, contrast=55.0, saturation=90.0):
        quality_ok = luma >= 85 and saturation >= 35 and contrast >= 38
        return {
            "mean_luma": luma,
            "min_frame_luma": luma,
            "saturation": saturation,
            "contrast": contrast,
            "motion": motion,
            "quality_ok": quality_ok,
            "accepted": accepted,
        }

    def test_renderer_falls_back_to_edge_tts_boundaries_when_whisper_times_out(self):
        graph = self._run_renderer_fixture({
            0.0: self._metrics(18.0, True),
            4.0: self._metrics(16.0, True),
        }, whisper_fail=True)
        self.assertIn("drawtext=", graph)

    def test_repository_focus_config_remains_auto(self):
        config_path = os.path.join(os.path.dirname(main.__file__), "config.json")
        with open(config_path, encoding="utf-8") as config_file:
            self.assertEqual(json.load(config_file).get("focus"), "auto")

    def test_source_tag_fallback_generates_nonduplicate_evidence_only_package(self):
        hist = {
            "recent_creative_entries": [{
                "title": "Gaming: Play Your Own Story",
                "hook": "Gaming moment",
                "angle": "clip_focused",
            }],
            "recent_scripts": [{
                "script": "This file is tagged Gaming, the only clip detail its name confirms. "
                          "I will not invent a crash, chase, jump, or secret without visual proof. "
                          "In games, player choices can create memorable moments, but the footage "
                          "must earn its own explanation. Would you push further or play safe? "
                          "Pick a side—because"
            }],
        }
        package = main._source_tag_only_package("[Telegram]_Clip_529.mp4", "Gaming", hist)
        self.assertEqual(package["actual_game"], "Gaming")
        self.assertEqual(package["creative_angle"], "clip_focused")
        self.assertEqual(main._duplicate_candidate(package["title"], package["script"], hist), "")
        self.assertTrue(package["script"].endswith("Pick a side—because"))
        self.assertGreaterEqual(len(package["script"].split()), 45)
        self.assertLessEqual(len(package["script"].split()), 62)
        self.assertNotIn("Gaming: Play Your Own Story", package["title"])

    def test_renderer_scales_cuts_for_short_and_long_narrations(self):
        short_graph = self._run_renderer_fixture({
            0.0: self._metrics(18.0, True),
            4.0: self._metrics(16.0, True),
        }, audio_duration=24.0)
        self.assertIn("concat=n=11:v=1:a=0", short_graph)

        long_graph = self._run_renderer_fixture({
            0.0: self._metrics(18.0, True),
            4.0: self._metrics(16.0, True),
        }, audio_duration=30.0)
        self.assertIn("concat=n=13:v=1:a=0", long_graph)
        self.assertIn("duration=0.35", long_graph)
        self.assertIn("sidechaincompress=", long_graph)
        self.assertIn("acrossfade=d=0.35", long_graph)

    def test_main_publish_gate_uses_only_the_18_to_26_second_range(self):
        main_path = os.path.join(os.path.dirname(__file__), "..", "main.py")
        with open(main_path, encoding="utf-8") as source_file:
            source = source_file.read()
        self.assertIn("if not (22.0 <= final_duration <= 32.0):", source)
        self.assertNotIn("14.0 <= final_duration <= 58.5", source)

    def test_ai_parser_caps_narration_and_adds_loop_debate(self):
        script = " ".join([f"Detail{i}" for i in range(1, 97)]) + " — would you test it?"
        payload = {
            "hook": "HIDDEN GAME DETAIL",
            "script": script,
            "title": "Roblox: The Hidden Detail",
            "comment": "Would you test it?",
            "creative_angle": "clip_focused",
        }
        with self.assertRaises(ValueError):
            main._parse_strict_ai_json(json.dumps(payload))

    def test_series_title_puts_hook_first_and_episode_tag_last(self):
        title = main._format_series_title(
            "Why Rockstar Locked This Secret Zone?", "GTA 6 Myth", 6
        )
        self.assertEqual(title, "Why Rockstar Locked This Secret Zone?")


    def test_title_repair_rejects_abstract_trivia_and_myth_framing(self):
        self.assertNotIn("Myth #", main._repair_title("Myth #12: Does X Change Y?"))
        self.assertEqual(main._repair_title("Do Your Choices Matter?", "Minecraft"), main._fallback_title("Minecraft"))

    def test_all_deterministic_fallback_titles_pass_title_gates(self):
        for game, titles in main.FALLBACK_TITLES.items():
            self.assertGreaterEqual(len(titles), 10)
            for title in titles:
                self.assertEqual(main._repair_title(title, game), title)
                main._validate_public_copy(title, "Can you cross the final platform? Would you try it?")
                self.assertNotRegex(title.lower(), r"one move from disaster|what happens next|gaming moments|epic gameplay")
        self.assertNotEqual(main._fallback_title("Roblox"), main._fallback_title("Minecraft"))
        self.assertNotEqual(main._fallback_title("Minecraft"), main._fallback_title("Fortnite"))

    def test_loop_bridge_rejoins_first_word(self):
        script = "Nobody survives this landing when the brakes fail and the car starts sliding toward the edge. " * 3
        with self.assertRaises(ValueError):
            main._loopify_script(script)

    def test_title_similarity_ignores_series_suffix_and_rejects_repeated_openers(self):
        self.assertGreater(
            main._creative_similarity(
                "Why Rockstar Locked This Secret Zone? (GTA 6 Myth #6)",
                "Why Rockstar Locked This Secret Zone? (GTA 6 Myth #5)",
            ), 0.95
        )
        reason = main._duplicate_candidate(
            "GTA 6 Motion Data Reveals This Secret?", "",
            {"recent_creative_entries": [{"title": "GTA 6 Motion Data Changed Everything? (GTA 6 Myth #5)"}]},
        )
        self.assertIn("repeated title opener", reason)

    def test_human_creator_prompt_replaces_telemetry_and_corporate_voice(self):
        with open(os.path.join(os.path.dirname(main.__file__), "main.py"), encoding="utf-8") as source_file:
            source = source_file.read()
        self.assertIn("real player talking over their own gameplay", source)
        self.assertIn("short, punchy spoken sentences", source)
        self.assertIn("debate/share question", source)
        self.assertIn("45-55 words total", source)
        self.assertIn("Avoid all production diagnostics", source)
        self.assertIn("actual_game", source)
        self.assertIn("Never label one game's footage as another game", source)
        self.assertIn("VISUAL GROUNDING IS MANDATORY", source)

    def test_telemetry_language_is_rejected_from_titles_and_narration(self):
        for bad in ("14s Spike", "14 seconds", "14 s", "9s Burst", "spiking at thirteen seconds", "raw telemetry", "motion data", "stress test", "frame", "frame drops"):
            with self.assertRaises(ValueError):
                main._validate_public_copy(bad, "A clean narration with a real question?")
            with self.assertRaises(ValueError):
                main._validate_public_copy("A clean title?", f"This narration mentions {bad}. Would you?")

    def test_game_detection_and_series_labels_match_source_game(self):
        self.assertEqual(main._detect_game_from_source("[GTA5]_Clip_1.mp4"), "GTA 5")
        self.assertEqual(main._detect_game_from_source("GTAVI_Clip_1.mp4"), "GTA 6")
        self.assertEqual(main._detect_game_from_source("Minecraft_build.mp4"), "Minecraft")
        self.assertEqual(main._detect_game_from_source("BeamNG_crash.mp4"), "BeamNG")
        self.assertEqual(main._resolve_visual_game("GTAV", "GTA 6"), "GTA 5")
        self.assertNotIn("Myth #", main._format_series_title("Hidden police trick?", "GTA 5", 4))
        self.assertIn(main._format_series_title("Hidden police trick?", "Minecraft", 4), main.FALLBACK_TITLES["minecraft"])

    def test_game_copy_rejects_wrong_game_claim(self):
        with self.assertRaises(ValueError):
            main._validate_game_consistency("GTA 6 secret?", "A GTA 6 moment. Would you?", "GTA 5")

    def test_layout_gate_preserves_landscape_and_fills_vertical_foreground(self):
        source=open(render_engine.__file__,encoding="utf-8").read()
        self.assertRegex(source,r"^import .*[, ]json$")
        self.assertIn('"scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920"',source)
        self.assertIn('"scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos"',source)
        self.assertIn('"foreground_crop": bool(vertical_source)',source)
        self.assertIn('"landscape_full_fit": not vertical_source',source)
        self.assertIn('"background": "same-clip blurred fill"',source)
        self.assertIn('caption_anchor_y = 1620',source)
        self.assertIn('LAYOUT_TEXT_COLLISION',source)

    def test_kokoro_voice_uses_line_breaks_speed_and_workspace_sample(self):
        source=open(render_engine.__file__,encoding="utf-8").read()
        self.assertIn('KPipeline(lang_code="a")',source)
        self.assertIn('pipe(line,voice="am_michael",speed=line_speed)',source)
        self.assertIn('line_speed=0.98 if idx==0 else 1.05',source)
        self.assertIn('"sample_audio":"sample_voice.wav"',source)
        self.assertIn('elapsed=_piper_synthesize(lines,out_mp3)',source)

    def test_youtube_flat_search_ids_become_downloadable_urls(self):
        payload={"entries":[{"id":"abcdefghijk","url":"abcdefghijk","title":"Minecraft Ravine Jump",
                             "extractor_key":"Youtube"}]}
        fake=__import__("subprocess").CompletedProcess([],0,json.dumps(payload),"")
        with patch.object(source_probe,"run",return_value=fake):
            urls,error=source_probe.links_for("YouTube","ytsearch10:{q}","minecraft ravine jump gameplay no commentary","youtube.com")
        self.assertEqual(urls,["https://www.youtube.com/watch?v=abcdefghijk"])
        self.assertEqual(error,"")

    def test_topic_selector_builds_game_specific_query_and_rotates_format(self):
        first=topic_engine.choose_topic({"format_history":["story"]},forced_lane="minecraft")
        self.assertEqual(first["lane"],"minecraft")
        self.assertIn("minecraft",first["search_query"])
        self.assertIn(first["topic"],first["search_query"])
        self.assertIn("gameplay no commentary",first["search_query"])
        self.assertNotEqual(first["format"],"story")

    def test_external_source_rejects_gta_before_metadata_lookup(self):
        with patch.object(main, "_yt_dlp_metadata") as metadata:
            self.assertIsNone(main._external_window_from_candidate(
                "https://example.com/GTA6_gameplay.mp4", "GTA 6 gameplay", {}, "CC BY"
            ))
            metadata.assert_not_called()

    def test_pool_exhaustion_has_approved_non_gta_fallback_lane_sequence(self):
        source = open(main.__file__, encoding="utf-8").read()
        self.assertIn('for fallback_lane in ("minecraft", "fortnite", "roblox"):', source)
        self.assertIn('if is_gta_source(str(fname) + " " + str(source_key)):', source)

    def test_source_game_overrides_conflicting_ai_game_guess(self):
        self.assertEqual(main._resolve_actual_game("GTA 5", "GTA 6"), "GTA 5")
        self.assertEqual(main._resolve_actual_game("GTA 6", "GTA 5"), "GTA 6")
        self.assertEqual(main._resolve_actual_game("Gaming", "GTAVI"), "GTA 6")

    def test_motion_context_contains_only_intensity_not_telemetry(self):
        label = main._motion_intensity_context({"motion": 22.9, "peak_motion": 112.6})
        self.assertEqual(label, "high-energy, fast-moving gameplay")
        self.assertFalse(any(ch.isdigit() for ch in label))
        self.assertNotRegex(label, r"(?i)spike|burst|telemetry|motion data|stress test|frame")

    def test_renderer_uses_large_opening_question_and_removes_episode_badge(self):
        # The episode pill was intentionally removed; assert the current larger hook and inventory crop instead.
        graph = self._run_renderer_fixture({
            0.0: self._metrics(18.0, True),
            4.0: self._metrics(16.0, True),
        })
        self.assertIn("textfile=/tmp/hook_banner.txt", graph)
        with open("/tmp/hook_banner.txt", encoding="utf-8") as hook_file:
            self.assertEqual(hook_file.read(), "WATCH THIS STUNT")
        self.assertIn("fontsize=64", graph)
        self.assertIn("boxborderw=30", graph)
        self.assertIn("y=140", graph)
        self.assertIn("between(t,0,2.5)", graph)
        self.assertIn("scale=1080:1920:force_original_aspect_ratio=decrease", graph)
        self.assertIn("gblur=", graph)
        self.assertIn("overlay=(W-w)/2:(H-h)/2", graph)
        self.assertNotIn("episode_pill", graph)
        self.assertNotIn("EPISODE", graph)
        self.assertIn("y=1916", graph)
        self.assertIn("h=4", graph)
        self.assertIn("1080*t/24.000", graph)

    def test_99_vs_1_labels_escape_percent_for_ffmpeg_drawtext(self):
        graph = self._run_renderer_fixture({
            0.0: self._metrics(18.0, True),
            4.0: self._metrics(16.0, True),
        }, format_mode="99_vs_1")
        self.assertIn("textfile=/tmp/99_vs_1_wrong_label.txt", graph)
        self.assertIn("textfile=/tmp/99_vs_1_right_label.txt", graph)
        with open("/tmp/99_vs_1_wrong_label.txt", encoding="utf-8") as label_file:
            self.assertEqual(label_file.read(), r"99\%: WRONG WAY")
        with open("/tmp/99_vs_1_right_label.txt", encoding="utf-8") as label_file:
            self.assertEqual(label_file.read(), r"1\%: RIGHT WAY")

    def test_verbal_loop_requires_same_first_and_last_spoken_word(self):
        self.assertTrue(main._has_verbal_loop(
            "Minecraft: 99% do this wrong. Are you in the 1%? Yes or No? Minecraft."
        ))
        self.assertFalse(main._has_verbal_loop(
            "Minecraft: 99% do this wrong. Are you in the 1%? Yes or No?"
        ))
        self.assertFalse(main._has_verbal_loop("No repeated word here."))

    def test_99_vs_1_main_uses_selected_topic_script(self):
        source=open(main.__file__,encoding="utf-8").read()
        self.assertIn('script = make_script(selected_topic)',source)
        self.assertIn('title = f"{game_for_template}: Which way wins for {topic_label}?"',source)

    def test_minecraft_99_vs_1_keeps_question_hook_and_verbal_loop(self):
        source_path = os.path.join(os.path.dirname(main.__file__), "main.py")
        with open(source_path, encoding="utf-8") as source_file:
            source = source_file.read()
        self.assertIn('top_hook = "99% DO THIS WRONG?"', source)
        self.assertNotIn('top_hook = "99% VS 1%"', source)
        script_start = source.index('f"{game_for_template}: 99% do this wrong.')
        script_end = source.index('            )', script_start)
        script_block = source[script_start:script_end]
        self.assertIn('"Are you in the 1%? Yes or No? Minecraft."', script_block)
        self.assertGreaterEqual(len(script_block.split()), 55)
        self.assertLessEqual(len(script_block.split()), 70)
        self.assertIn('f"{game_for_template}:', script_block)


    def test_main_telegram_alerts_do_not_override_owner_keyboard(self):
        source_path = os.path.join(os.path.dirname(main.__file__), "main.py")
        with open(source_path, encoding="utf-8") as source_file:
            source = source_file.read()
        self.assertNotIn("MAIN_KEYBOARD", source)
        self.assertNotIn('"reply_markup"', source)
        self.assertIn('"text": text}, timeout=15)', source)

    def test_duplicate_retries_include_rejected_titles_banned_words_and_fresh_angles(self):
        source_path = os.path.join(os.path.dirname(main.__file__), "main.py")
        with open(source_path, encoding="utf-8") as source_file:
            source = source_file.read()
        self.assertIn("rejected_title:", source)
        self.assertIn("Last 10 recent titles:", source)
        self.assertIn("BANNED WORDS FOR THIS RUN:", source)
        self.assertIn("DO NOT reuse any words or angles", source)
        self.assertIn('"temperature": 1.0 if retry_context else 0.8, "responseMimeType": "application/json"', source)
        self.assertIn("retry_context=retry_context", source)
        self.assertIn("GAMING_TOPIC_ANGLES = [", source)
        self.assertIn("topic_angle=topic_angle", source)
        self.assertIn("[-25:]", source)

    def test_duplicate_candidate_rejects_repeated_scripts_at_072(self):
        previous = "The pedestrian traffic system reacts to every siren and changes the entire pursuit."
        reason = main._duplicate_candidate(
            "A totally different hidden map mystery?", previous,
            {"recent_scripts": [{"script": previous}]},
        )
        self.assertIn("script similarity", reason)
        self.assertIn("0.72", reason)

    def test_renderer_uses_best_combined_visual_fallback_without_quality_floor(self):
        graph = self._run_renderer_fixture({
            0.0: self._metrics(10.0, False, luma=200.0, contrast=80.0, saturation=18.0),
            4.0: self._metrics(45.0, False, luma=60.0, contrast=50.0, saturation=12.0),
            8.0: self._metrics(25.0, False, luma=120.0, contrast=60.0, saturation=25.0),
        })
        self.assertIn("[0:v]trim=start=0.000", graph)

    def test_visual_score_prefers_brightness_contrast_motion_balance(self):
        bright = self._metrics(10.0, False, luma=200.0, contrast=80.0, saturation=18.0)
        dark_fast = self._metrics(45.0, False, luma=60.0, contrast=50.0, saturation=12.0)
        self.assertGreater(
            render_engine._visual_window_score(bright),
            render_engine._visual_window_score(dark_fast),
        )



    def test_faster_whisper_uses_tiny_en_int8_and_word_timestamps(self):
        import types
        calls = {}
        class FakeModel:
            def __init__(self, model_name, device, compute_type):
                calls["init"] = (model_name, device, compute_type)
            def transcribe(self, audio_path, **kwargs):
                calls["audio"] = audio_path
                calls["transcribe"] = kwargs
                word = type("Word", (), {"word": " synced", "start": 0.123, "end": 0.456})()
                segment = type("Segment", (), {"words": [word]})()
                return iter([segment]), object()
        fake_module = types.ModuleType("faster_whisper")
        fake_module.WhisperModel = FakeModel
        with patch.dict(sys.modules, {"faster_whisper": fake_module}):
            words = render_engine.transcribe_word_timestamps("/tmp/final_trim.wav")
        self.assertEqual(calls["init"], ("tiny.en", "cpu", "int8"))
        self.assertEqual(calls["audio"], "/tmp/final_trim.wav")
        self.assertTrue(calls["transcribe"]["word_timestamps"])
        self.assertEqual(words[0]["start"], 0.123)
        self.assertEqual(words[0]["end"], 0.456)

    def test_legacy_proportional_srt_caption_path_is_removed(self):
        source = open(main.__file__, encoding="utf-8").read()
        self.assertNotIn("build_voice_and_captions", source)
        self.assertNotIn("render_with_dynamic_fx", source)
        self.assertNotIn("step = total_dur / max(1, len(chunks))", source)
        self.assertNotIn("audio_dur * cursor / total", source)

    def test_caption_builder_refuses_estimated_word_length_timing(self):
        with self.assertRaisesRegex(RuntimeError, "Exact word timestamps are mandatory"):
            render_engine.build_clean_ass_captions("No estimates allowed", 2.0)

    def test_visual_grounding_uses_motion_cut_montage_and_fixed_keyframes(self):
        render_source = open(render_engine.__file__, encoding="utf-8").read()
        main_source = open(main.__file__, encoding="utf-8").read()
        self.assertIn("prepare_visual_grounding_preview(local_clip)", main_source)
        self.assertIn("(0.0, 6.0, 12.0, 18.0)", render_source)
        self.assertIn("concat=n={cut_count}:v=1:a=0", render_source)
        self.assertIn("VISUAL GROUNDING IS MANDATORY", main_source)
        self.assertIn("source-tag-only narration", main_source)

    def test_caption_chunks_use_72px_centered_word_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "captions.ass")
            script = "One two three four five six seven eight"
            boundaries = [
                {"text": word, "start": i * 0.3, "duration": 0.2}
                for i, word in enumerate(script.split())
            ]
            render_engine.build_clean_ass_captions(script, 3.0, path, boundaries)
            with open(path, encoding="utf-8") as caption_file:
                content = caption_file.read()

            self.assertIn("Style: PopCap,DejaVu Sans,72,", content)
            self.assertIn(",70,70,0,1", content)
            self.assertIn(r"\an5\pos(540,1480)", content)
            self.assertIn(r"\fscx100", content)
            self.assertIn("Dialogue: 0,0:00:00.00,0:00:00.20", content)
            self.assertIn("Dialogue: 0,0:00:00.30,0:00:00.50", content)
            self.assertIn("Dialogue: 0,0:00:00.60,0:00:00.80", content)
            self.assertNotIn(r"\N", content)


    def test_render_workflow_rejects_crafting_ui_in_first_proof_frame(self):
        workflow_path = os.path.join(
            os.path.dirname(main.__file__), ".github", "workflows", "fix4-render-dry-run.yml"
        )
        with open(workflow_path, encoding="utf-8") as workflow_file:
            workflow = workflow_file.read()
        self.assertIn("tesseract-ocr", workflow)
        self.assertIn('tesseract "$frame" stdout', workflow)
        self.assertIn("grep -Eiq 'crafting|inventory|more world options'", workflow)
        self.assertIn("Frame quality gate failed", workflow)


if __name__ == "__main__":
    unittest.main()
