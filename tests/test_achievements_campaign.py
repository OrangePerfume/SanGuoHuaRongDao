import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from huarongdao.achievements import AchievementStore, achievement_progress
from huarongdao.campaign import CampaignSession, CampaignStatus
from huarongdao.challenge import ChallengeSession, ChallengeSpec
from huarongdao.challenge_records import ChallengeRecords
from huarongdao.progress import Profile
from test_challenge import Clock, solve


class AchievementCampaignTests(unittest.TestCase):
    def test_campaign_three_stages_and_immutable_total(self):
        clock = Clock()
        run = CampaignSession('standard', clock)
        self.assertFalse(run.advance())
        for i in range(3):
            clock.now += 1
            solve(run.session)
            self.assertEqual(run.poll(), CampaignStatus.BETWEEN if i < 2 else CampaignStatus.SUCCESS)
            self.assertEqual(len(run.completed_stages), i + 1)
            if i < 2:
                clock.now += 10000
                self.assertTrue(run.advance())
        result = run.result
        self.assertEqual(result.steps, 47 + 85 + 116)
        self.assertEqual(result.milliseconds, 3000)
        self.assertFalse(run.advance())
        run.abandon()
        self.assertIs(run.result, result)

    def test_timeout_and_abandon_prevent_advance(self):
        clock = Clock()
        run = CampaignSession('extreme', clock)
        clock.now = run.session.spec.time_limit
        self.assertEqual(run.poll(), CampaignStatus.FAILED)
        self.assertFalse(run.advance())
        self.assertIsNone(run.result)
        other = CampaignSession('standard', Clock())
        solve(other.session)
        other.abandon()
        self.assertEqual(other.poll(), CampaignStatus.ABANDONED)
        self.assertFalse(other.advance())

    def test_achievement_history_and_monotonic_unlock(self):
        with TemporaryDirectory() as td:
            profile = Profile()
            profile.add('classic', 'wins')
            profile.add('classic', 'moves', 116)
            profile.add('classic', 'unassisted_wins')
            store = AchievementStore(td)
            unlocked, new = store.update(profile)
            self.assertEqual(unlocked, {'first_win', 'no_assist'})
            self.assertEqual(new, unlocked)
            self.assertEqual(store.update(Profile()), (unlocked, frozenset()))
            self.assertEqual(store.load(), unlocked)

    def test_verified_challenge_and_legacy_scores(self):
        with TemporaryDirectory() as td:
            spec = ChallengeSpec('first_arrival', 'time', 'standard')
            run = ChallengeSession(spec, Clock())
            solve(run)
            ChallengeRecords(Path(td), spec).save_success(run)
            progress = achievement_progress(Profile(), td)
            self.assertEqual(progress['speed'], 1)
            self.assertEqual(progress['three_stars'], 1)
            self.assertEqual(progress['hundred_wins'], 0)

    def test_corrupt_or_failed_write_preserves_existing(self):
        with TemporaryDirectory() as td:
            store = AchievementStore(td)
            store.path.write_text('{bad')
            with self.assertRaises(ValueError):
                store.update(Profile())
            self.assertEqual(store.path.read_text(), '{bad')
            store.path.unlink()
            profile = Profile()
            profile.add('classic', 'wins')
            profile.add('classic', 'moves', 116)
            with patch('huarongdao.achievements.os.replace', side_effect=OSError):
                with self.assertRaises(OSError):
                    store.update(profile)
            self.assertFalse(store.path.exists())
            self.assertEqual(list(Path(td).iterdir()), [])

    def test_campaign_records_and_unlock_only_after_persisted_success(self):
        from huarongdao.campaign import CampaignRecords
        with TemporaryDirectory() as td:
            run = CampaignSession('standard', Clock())
            store = CampaignRecords(td, 'standard')
            with self.assertRaises(ValueError):
                store.save_success(run)
            for i in range(3):
                solve(run.session)
                run.poll()
                if i < 2:
                    self.assertTrue(run.advance())
            self.assertEqual(achievement_progress(Profile(), td)['campaign'], 0)
            self.assertTrue(store.save_success(run))
            self.assertFalse(store.save_success(run))
            self.assertEqual(store.load(), {'steps': 248, 'milliseconds': 0})
            self.assertIn('campaign', AchievementStore(td).update(Profile())[0])
            store.path.write_text('{broken')
            with self.assertRaises(ValueError):
                store.save_success(run)
            self.assertEqual(store.path.read_text(), '{broken')


    def test_external_achievement_change_is_not_overwritten(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            profile = Profile()
            profile.add('classic', 'wins')
            profile.add('classic', 'moves', 116)
            store = AchievementStore(root)
            changed = b'{"schema":1,"unlocked":["campaign"]}'
            with patch('huarongdao.achievements.regular_or_missing',
                       side_effect=lambda path: path.write_bytes(changed)):
                with self.assertRaises(OSError):
                    store.update(profile)
            self.assertEqual(store.path.read_bytes(), changed)
            self.assertEqual(list(root.iterdir()), [store.path])
            self.assertEqual(store.update(profile), ({'campaign', 'first_win'}, {'first_win'}))
