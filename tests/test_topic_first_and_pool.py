import unittest
from topic_engine import choose_topic,make_script,LANES
from pool_policy import is_gta_source,select_reuse_window
import main
class TopicFirstTests(unittest.TestCase):
 def test_lane_weights_and_no_random(self):
  self.assertEqual(LANES,{"roblox":45,"minecraft":30,"fortnite":15,"facts":10})
  self.assertNotIn("random_viral",LANES)
 def test_topic_query_and_format_rotation(self):
  s=choose_topic({"format_history":["fact"]},"minecraft")
  self.assertNotEqual(s["format"],"fact")
  self.assertIn(s["topic"],s["search_query"])
  self.assertTrue(s["search_query"].endswith("gameplay no commentary"))
  script=make_script(s)
  self.assertTrue(script.splitlines()[0].startswith("Minecraft:"))
  self.assertEqual(script.count("?"),2 if s["format"]=="99_vs_1" else 1)
  self.assertGreaterEqual(len(script.split()),35)
  self.assertLessEqual(len(script.split()),75)
  self.assertTrue(main._has_verbal_loop(script))
  self.assertEqual(script.count("\n"),len(script.splitlines())-1)
 def test_gta_rejected(self):
  for x in ("GTA5_Clip.mp4","GTA 6 gameplay","Grand Theft Auto IV","GTAV"):self.assertTrue(is_gta_source(x))
  for x in ("Roblox Brookhaven","Minecraft ravine jump","Fortnite creative"):self.assertFalse(is_gta_source(x))
 def test_pool_exhaustion_reuses_different_segment_or_returns_final_fallback(self):
  self.assertEqual(select_reuse_window(120,35,[0,35,70]),5.0)
  self.assertIsNone(select_reuse_window(35,35,[0]))
if __name__=="__main__":unittest.main()
