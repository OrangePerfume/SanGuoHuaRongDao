"""New score evidence must replay from the correct opening, within bounded storage."""
import base64
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from huarongdao.campaign import CampaignRecords, CampaignSession, CampaignStatus
from huarongdao.challenge import ChallengeSession, ChallengeSpec, DailyChallengeSpec
from huarongdao.challenge_records import ChallengeRecords, InvalidChallengeRecord
from huarongdao.core import BOARD_W, PIECES, index_for_solver_move, shifted, shortest_path
from huarongdao.model import GameModel
from huarongdao.profile_transfer import (
    active_record_directory, copy_local_profile, export_local_profile, export_profile,
    import_profile, preview_local_profile,
)
from huarongdao.progress import InvalidProgress, Profile, ProgressStore
from huarongdao.puzzles import PUZZLES
from huarongdao.replay import (
    DIRECTIONS, MAX_REPLAY_TEXT, InvalidReplay, classic_replay, encode_action,
    encode_replay, verify_replay,
)

from test_challenge import Clock, solve


def solve_classic(game, profile):
    for move in shortest_path(game.positions):
        index = index_for_solver_move(game.positions, move)
        cost = game.move(index, move.target % BOARD_W - move.source % BOARD_W,
                         move.target // BOARD_W - move.source // BOARD_W)
        profile.add(game.puzzle_id, 'moves', cost)


def reversible_move(session):
    for i in range(len(PIECES)):
        for dx, dy in DIRECTIONS:
            if shifted(session.game.positions, i, dx, dy) is not None:
                return (i,), dx, dy
    raise AssertionError('Expected an available move')


class ReplayIntegrityTests(unittest.TestCase):
    def test_classic_verified_best_persists_and_old_scores_remain_legacy(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            game, profile = GameModel(), Profile()
            game.select_puzzle('first_arrival')
            solve_classic(game, profile)
            replay = classic_replay(game)
            self.assertTrue(profile.record_completion(game))
            self.assertTrue(profile.remember_best(game.puzzle_id, game.steps, 80, replay=replay))
            store = ProgressStore(root / 'progress.json')
            store.save(game, profile)
            profile.sync_legacy_scores(root)
            restored = store.load(GameModel())
            self.assertEqual(restored.best_replays, {'first_arrival': replay})
            self.assertEqual(restored.best_scores, profile.best_scores)
            profile.remember_best('first_arrival', game.steps, 60)
            self.assertEqual(profile.best_replays, {})
            self.assertFalse(profile.remember_best('first_arrival', game.steps, 60, replay=replay))
            self.assertEqual(profile.best_replays, {'first_arrival': replay})
            # Old version's progress without evidence remains readable.
            legacy = json.loads(store.path.read_bytes())
            del legacy['best_replays']
            store.path.write_text(json.dumps(legacy))
            self.assertEqual(store.load(GameModel()).best_replays, {})

    def test_classic_group_and_undo_history_replay(self):
        game, profile = GameModel(), Profile()
        game.select_puzzle('classic')
        self.assertEqual(game.move(8, 1, 0, 2), 2)
        self.assertEqual(game.move_group((8, 9), -1, 0, 2), 2)
        self.assertEqual(game.steps, 6)
        self.assertTrue(game.undo())
        self.assertEqual(game.steps, 2)
        self.assertEqual(game.move_group((8, 9), -1, 0, 2), 2)
        profile.add(game.puzzle_id, 'moves', 10)
        profile.add(game.puzzle_id, 'undos')
        solve_classic(game, profile)
        replay = classic_replay(game)
        verify_replay(PUZZLES['classic'], replay, game.steps)
        self.assertTrue(profile.record_completion(game))
        # The surviving path does not prove that undo/hints never occurred.
        self.assertEqual(profile.stats['classic']['unassisted_wins'], 0)

    def test_classic_fabricated_completion_and_mismatched_replay_rejected(self):
        game, profile = GameModel(), Profile()
        game.select_puzzle('first_arrival')
        solve_classic(game, profile)
        evidence = classic_replay(game)
        game.history_costs[0] += 1
        self.assertFalse(profile.record_completion(game))
        self.assertEqual(profile.stats['first_arrival']['wins'], 0)
        with self.assertRaises(InvalidProgress):
            profile.remember_best('first_arrival', game.steps + 1, 10, replay=evidence)
        with self.assertRaises(InvalidProgress):
            Profile.from_data(profile.stats, {'first_arrival': {'steps': game.steps, 'seconds': 10}},
                              best_replays={'classic': evidence})
        with self.assertRaises(InvalidProgress):
            Profile.from_data(profile.stats, {'first_arrival': {'steps': game.steps, 'seconds': 10}},
                              best_replays={'first_arrival': evidence[:-4]})

    def test_challenge_path_evidence_and_equal_score_upgrade(self):
        with TemporaryDirectory() as folder:
            spec = ChallengeSpec('first_arrival', 'time', 'standard')
            store = ChallengeRecords(Path(folder), spec)
            session = ChallengeSession(spec, Clock())
            solve(session)
            result = session.result
            legacy = {**store._identity(), 'steps': result.steps, 'milliseconds': result.milliseconds}
            store.path.write_text(json.dumps(legacy))
            self.assertEqual(store.load().replay_status, 'legacy')
            self.assertTrue(store.save_success(session))
            self.assertEqual(store.load().replay_status, 'verified')
            self.assertFalse(store.save_success(session))
            new = json.loads(store.path.read_text())
            self.assertEqual(new['replay'], result.replay)
            self.assertEqual(new['schema'], 3)
            self.assertEqual(store.load(), {'steps': result.steps, 'milliseconds': result.milliseconds})
            # Corrupted paths never silently downgrade into accepted legacy scores.
            broken = [
                {**new, 'steps': result.steps + 1},
                {**new, 'replay': None},
                {**new, 'replay': result.replay[:-4]},
                {**new, 'replay': '!' * 4},
                {**new, 'replay': 'A' * (MAX_REPLAY_TEXT + 4)},
                {**new, 'replay': encode_replay(b'\x00\x00')},
                {**new, 'schema': 2},
                {k: v for k, v in new.items() if k != 'replay'},
            ]
            for data in broken:
                with self.subTest(keys=data.keys(), replay_type=type(data.get('replay'))):
                    raw = json.dumps(data).encode()
                    store.path.write_bytes(raw)
                    with self.assertRaises(InvalidChallengeRecord):
                        store.load()
                    with self.assertRaises(ValueError):
                        store.save_success(session)
                    self.assertEqual(store.path.read_bytes(), raw)

    def test_replay_rejects_post_goal_reserved_bits_wrong_opening_and_illegal_move(self):
        spec = ChallengeSpec('first_arrival', 'time', 'standard')
        session = ChallengeSession(spec, Clock())
        solve(session)
        replay = session.result.replay
        raw = base64.b64decode(replay)
        for text, steps, layout in (
            (encode_replay(raw + encode_action((0,), 0, -1)), session.result.steps + 1, spec.layout),
            (encode_replay(bytes([raw[0], raw[1] | 0x80]) + raw[2:]), session.result.steps, spec.layout),
            (replay, PUZZLES['classic'].minimum_steps, PUZZLES['classic']),
            (encode_replay(encode_action((0,), 0, 1) + raw), session.result.steps + 1, spec.layout),
        ):
            with self.subTest(steps=steps, layout=layout.id):
                with self.assertRaises(InvalidReplay):
                    verify_replay(layout, text, steps, single_cell=True)

    def test_daily_and_long_path_archive_copy_and_import(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'source'
            source.mkdir()
            game, profile = GameModel(), Profile()
            ProgressStore(source / 'progress.json').save(game, profile)
            # A long, but legitimate, path needs more than the old 4 KiB record limit.
            spec = DailyChallengeSpec(date(2024, 2, 29))
            run = ChallengeSession(spec, Clock())
            indices, dx, dy = reversible_move(run)
            for _ in range(800):
                self.assertEqual(run.move(indices, dx, dy), 1)
                self.assertEqual(run.move(indices, -dx, -dy), 1)
            solve(run)
            store = ChallengeRecords(source, spec)
            self.assertTrue(store.save_success(run))
            self.assertGreater(store.path.stat().st_size, 4096)
            original = store.path.read_bytes()
            archive = root / 'daily.hrdsave'
            export_profile(archive, source, game, profile)
            target = root / 'target'
            target.mkdir()
            imported, _, _ = import_profile(archive, target)
            saved = imported.path.parent
            self.assertEqual(ChallengeRecords(saved, spec).path.read_bytes(), original)
            self.assertEqual(ChallengeRecords(saved, spec).load().replay_status, 'verified')
            preview = preview_local_profile(target, saved)
            copied = copy_local_profile(target, preview, 'Long replay')
            self.assertEqual(ChallengeRecords(copied, spec).path.read_bytes(), original)
            selected = root / 'selected.hrdsave'
            export_local_profile(selected, target, preview)
            with ZipFile(selected) as package:
                self.assertEqual(package.read(store.path.name), original)

    def test_capture_limit_does_not_stop_play_and_is_not_marked_verified(self):
        with TemporaryDirectory() as folder:
            spec = ChallengeSpec('first_arrival', 'time', 'standard')
            # Use a smaller bound to exercise the exact transition quickly.
            with (patch('huarongdao.challenge.MAX_REPLAY_ACTIONS', 47),
                  patch('huarongdao.challenge_records.MAX_REPLAY_ACTIONS', 47)):
                run = ChallengeSession(spec, Clock())
                indices, dx, dy = reversible_move(run)
                run.move(indices, dx, dy)
                run.move(indices, -dx, -dy)
                solve(run)
                self.assertEqual(run.status, 'success')
                self.assertEqual(run.result.steps, 49)
                self.assertIsNone(run.result.replay)
                store = ChallengeRecords(Path(folder), spec)
                self.assertTrue(store.save_success(run))
                self.assertEqual(store.load().replay_status, 'limited')
                data = json.loads(store.path.read_bytes())
                data['steps'] = 47
                store.path.write_text(json.dumps(data))
                with self.assertRaises(InvalidChallengeRecord):
                    store.load()

    def test_campaign_all_stages_checked_and_legacy_equal_score_upgraded(self):
        with TemporaryDirectory() as folder:
            run = CampaignSession('standard', Clock())
            for i in range(3):
                solve(run.session)
                self.assertEqual(run.poll(), CampaignStatus.SUCCESS if i == 2 else CampaignStatus.BETWEEN)
                if i < 2:
                    self.assertTrue(run.advance())
            store = CampaignRecords(Path(folder), 'standard')
            self.assertTrue(store.save_success(run))
            self.assertEqual(store.load().replay_status, 'verified')
            original = json.loads(store.path.read_bytes())
            legacy = {'schema': 1, 'difficulty': 'standard', 'stages': [
                {k: v for k, v in stage.items() if k != 'replay'} for stage in original['stages']]}
            store.path.write_text(json.dumps(legacy))
            self.assertEqual(store.load().replay_status, 'legacy')
            self.assertTrue(store.save_success(run))
            self.assertEqual(store.load().replay_status, 'verified')
            self.assertFalse(store.save_success(run))
            original['stages'][2]['replay'] = original['stages'][0]['replay']
            raw = json.dumps(original).encode()
            store.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                store.load()
            with self.assertRaises(ValueError):
                store.save_success(run)
            self.assertEqual(store.path.read_bytes(), raw)

    def test_external_change_during_score_write_is_not_overwritten(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            spec = ChallengeSpec('first_arrival', 'time', 'standard')
            session = ChallengeSession(spec, Clock())
            solve(session)
            store = ChallengeRecords(root, spec)
            campaign = CampaignSession('standard', Clock())
            for i in range(3):
                solve(campaign.session)
                campaign.poll()
                if i < 2:
                    campaign.advance()
            campaign_store = CampaignRecords(root, 'standard')
            for current, run, module in ((store, session, 'challenge_records'),
                                         (campaign_store, campaign, 'campaign')):
                def replace_externally(path):
                    path.write_bytes(b'externally changed')
                with patch(f'huarongdao.{module}.regular_or_missing', side_effect=replace_externally):
                    with self.assertRaises(OSError):
                        current.save_success(run)
                self.assertEqual(current.path.read_bytes(), b'externally changed')
            self.assertEqual(len(list(root.iterdir())), 2)

    def test_corrupt_replay_import_rejected_without_changing_active_record(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source, target = root / 'source', root / 'target'
            source.mkdir()
            target.mkdir()
            game, profile = GameModel(), Profile()
            game.select_puzzle('first_arrival')
            solve_classic(game, profile)
            profile.record_completion(game)
            profile.remember_best(game.puzzle_id, game.steps, 50, replay=classic_replay(game))
            spec = ChallengeSpec('first_arrival', 'time', 'standard')
            run = ChallengeSession(spec, Clock())
            solve(run)
            store = ChallengeRecords(source, spec)
            store.save_success(run)
            archive = root / 'source.hrdsave'
            export_profile(archive, source, game, profile)
            active, imported_profile, _ = import_profile(archive, target)
            self.assertEqual(imported_profile.best_replays, profile.best_replays)
            before = {p: p.read_bytes() for p in target.rglob('*') if p.is_file()}
            for member in ('progress.json', store.path.name):
                invalid = root / 'invalid.hrdsave'
                with ZipFile(archive) as z, ZipFile(invalid, 'w') as dest:
                    for name in z.namelist():
                        raw = z.read(name)
                        if name == member:
                            data = json.loads(raw)
                            if name == 'progress.json':
                                data['best_replays']['first_arrival'] = 'AAAA'
                            else:
                                data['replay'] = 'AAAA'
                            raw = json.dumps(data).encode()
                        dest.writestr(name, raw)
                incoming = invalid.read_bytes()
                with self.assertRaises(ValueError):
                    import_profile(invalid, target)
                self.assertEqual(invalid.read_bytes(), incoming)
                self.assertEqual(active_record_directory(target), active.path.parent)
                self.assertEqual({p: p.read_bytes() for p in target.rglob('*') if p.is_file()}, before)
