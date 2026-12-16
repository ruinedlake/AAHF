import unittest

from copilot.candidates import supports_difficulty


class DifficultyTests(unittest.TestCase):
    def test_normal_only(self):
        self.assertTrue(supports_difficulty(1, "NORMAL"))
        self.assertFalse(supports_difficulty(1, "FOUR_STAR"))

    def test_challenge_only(self):
        self.assertFalse(supports_difficulty(2, "NORMAL"))
        self.assertTrue(supports_difficulty(2, "FOUR_STAR"))

    def test_both_and_unset(self):
        for flag in (0, 3, None):
            self.assertTrue(supports_difficulty(flag, "NORMAL"))
            self.assertTrue(supports_difficulty(flag, "FOUR_STAR"))


if __name__ == "__main__":
    unittest.main()
