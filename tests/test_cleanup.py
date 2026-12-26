import unittest

from app.cleanup import cleanup_text


class CleanupTextTests(unittest.TestCase):
    def test_leading_chinese_filler(self):
        self.assertEqual(
            cleanup_text("嗯，北京今天天气不错。"), "北京今天天气不错。"
        )

    def test_leading_and_inline_fillers(self):
        self.assertEqual(
            cleanup_text("呃 我觉得这个嗯方案可以。"),
            "我觉得这个方案可以。",
        )

    def test_repeated_filler(self):
        self.assertEqual(cleanup_text("嗯嗯，好的。"), "好的。")

    def test_keep_meaningful_ah(self):
        self.assertEqual(cleanup_text("真好啊，今天。"), "真好啊，今天。")
        self.assertEqual(cleanup_text("这个 啊 不能删"), "这个啊不能删")

    def test_keep_forehead_word(self):
        self.assertEqual(cleanup_text("额头有点疼。"), "额头有点疼。")

    def test_english_filler(self):
        self.assertEqual(cleanup_text("Hello, um, world."), "Hello, world.")
        self.assertEqual(cleanup_text("Uh, okay."), "okay.")

    def test_sentence_punctuation_preserved(self):
        self.assertEqual(
            cleanup_text("第一句话。第二句话。"), "第一句话。第二句话。"
        )
        self.assertEqual(
            cleanup_text("你好。嗯，我们走吧。"), "你好。我们走吧。"
        )

    def test_spaces_cleaned(self):
        self.assertEqual(cleanup_text("  多个   空格  "), "多个空格")

    def test_empty(self):
        self.assertEqual(cleanup_text(""), "")
        self.assertEqual(cleanup_text("   "), "")


if __name__ == "__main__":
    unittest.main()
