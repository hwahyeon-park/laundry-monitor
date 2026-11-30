import unittest

from cycle_progress import observe_stage


class ProgrammeProgressTests(unittest.TestCase):
    def test_confirm_drying_after_spin_and_rising_temperature(self):
        cycle = {'start_known': False}
        for second in range(0, 120, 5):
            observe_stage(cycle, second, .09, 32, 0, False)
        for second in range(120, 650, 5):
            observe_stage(cycle, second, .014, 32 + (second - 120) / 260, 0, False)
        self.assertEqual(cycle['drying_started_at'], 120)

    def test_warm_start_with_cooling_is_not_drying(self):
        cycle = {}
        for second in range(0, 120, 5):
            observe_stage(cycle, second, .09, 34, 0, False)
        for second in range(120, 900, 5):
            observe_stage(cycle, second, .014, 34 - (second - 120) / 260, 0, False)
        self.assertNotIn('drying_started_at', cycle)
        observe_stage(cycle, 970, .014, 34, 0, True)
        self.assertNotIn('transition_at', cycle['progress'])
