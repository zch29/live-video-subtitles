import unittest

from streaming_logic import common_prefix, is_new_translation, should_enqueue_prefix


class StreamingLogicTests(unittest.TestCase):
    def test_common_prefix_tracks_only_text_shared_by_both_hypotheses(self):
        self.assertEqual(common_prefix("明日映画を", "明日映画は"), "明日映画")

    def test_only_longer_stable_prefixes_are_enqueued(self):
        self.assertTrue(should_enqueue_prefix("", "明日映画館"))
        self.assertTrue(should_enqueue_prefix("明日映画館", "明日映画館を見"))
        self.assertFalse(should_enqueue_prefix("明日映画館", "明日映画館"))
        self.assertFalse(should_enqueue_prefix("明日映画館", "明日映画祭"))
        self.assertFalse(should_enqueue_prefix("", "明日"))

    def test_same_text_can_be_translated_again_for_a_later_utterance(self):
        key = (0, 3, "もう一度お願いします")
        self.assertFalse(is_new_translation(key, 0, 3, "もう一度お願いします"))
        self.assertTrue(is_new_translation(key, 0, 4, "もう一度お願いします"))

    def test_new_generation_can_translate_the_same_first_utterance(self):
        key = (0, 1, "こんにちは")
        self.assertTrue(is_new_translation(key, 1, 1, "こんにちは"))


if __name__ == "__main__":
    unittest.main()
