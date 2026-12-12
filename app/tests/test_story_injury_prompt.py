import unittest

from videostudio.providers import scene_image_prompt


class StoryInjuryPromptTests(unittest.TestCase):
    def test_narrated_non_graphic_blood_is_not_forbidden_by_the_compiler(self):
        text = scene_image_prompt('An injured adult man presses a hand to a modest red bloodstain on his shirt.')
        self.assertNotIn('No blood', text)
        self.assertIn('bloodstain on his shirt', text)
        self.assertIn('No graphic gore', text)

    def test_blood_is_not_added_to_an_uninjured_everyday_scene(self):
        text = scene_image_prompt('A woman reads a newspaper at her desk.')
        self.assertIn('story-required', text)
        self.assertNotIn('No blood', text)


if __name__ == '__main__':
    unittest.main()
