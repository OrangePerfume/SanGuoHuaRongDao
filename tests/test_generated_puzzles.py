from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from huarongdao.challenge import ChallengeSession, ChallengeStatus, DailyChallengeSpec, stars_for
from huarongdao.challenge_records import ChallengeRecords, InvalidChallengeRecord
from huarongdao.core import BOARD_W, canonical, index_for_solver_move, shortest_path, valid, won
from huarongdao.generated_puzzles import daily_puzzle, practice_code, puzzle_from_practice_code, random_puzzle
from huarongdao.model import GameModel
from huarongdao.puzzles import DIFFICULTIES, PUZZLES


class GeneratedPuzzleTests(unittest.TestCase):
    def test_daily_schedule_is_stable_and_has_distinct_adjacent_layouts(self):
        leap_day = date(2024, 2, 29)
        expected = (4, 0, 3, 6, 11, 12, 2, 13, 17, 18)
        self.assertEqual(daily_puzzle(leap_day).positions, expected)
        self.assertEqual(daily_puzzle(leap_day).minimum_steps, 40)
        week = {daily_puzzle(leap_day + timedelta(days=offset)).id for offset in range(7)}
        self.assertEqual(len(week), 7)
        with self.assertRaises(ValueError):
            daily_puzzle(datetime(2024, 2, 29, 12))

    def test_random_difficulties_match_independent_shortest_path(self):
        classic = {canonical(puzzle.positions) for puzzle in PUZZLES.values()}
        for difficulty, (low, high) in zip(DIFFICULTIES, ((12, 35), (36, 65), (66, 95), (96, 126))):
            with self.subTest(difficulty=difficulty), patch('huarongdao.generated_puzzles.randbelow', return_value=0):
                puzzle = random_puzzle(difficulty)
                self.assertTrue(valid(puzzle.positions))
                self.assertFalse(won(puzzle.positions))
                self.assertNotIn(puzzle.positions, classic)
                self.assertTrue(low <= puzzle.minimum_steps <= high)
                route = shortest_path(puzzle.positions)
                self.assertIsNotNone(route)
                self.assertEqual(len(route), puzzle.minimum_steps)
                self.assertNotEqual(random_puzzle(difficulty, previous=puzzle), puzzle)

    def test_random_game_resets_to_the_same_layout(self):
        game = GameModel()
        puzzle = random_puzzle('beginner')
        game.select_layout(puzzle)
        first = shortest_path(puzzle.positions)[0]
        index = index_for_solver_move(game.positions, first)
        self.assertEqual(game.move(index, first.target % BOARD_W - first.source % BOARD_W,
                                   first.target // BOARD_W - first.source // BOARD_W), 1)
        game.reset()
        self.assertEqual((game.layout, game.positions, game.steps), (puzzle, puzzle.positions, 0))
        game.select_puzzle('classic')
        self.assertEqual(game.layout, PUZZLES['classic'])

    def test_practice_codes_preserve_the_exact_layout_and_distance(self):
        for difficulty in DIFFICULTIES:
            with self.subTest(difficulty=difficulty):
                puzzle = random_puzzle(difficulty)
                code = practice_code(puzzle)
                self.assertEqual(puzzle_from_practice_code(f'  {code.lower()}\n'), puzzle)
        puzzle = daily_puzzle(date(2024, 2, 29))
        self.assertEqual(practice_code(puzzle), 'HRD1-040003060B0C020D1112-1515')

    def test_practice_codes_reject_typos_versions_and_non_practice_layouts(self):
        code = practice_code(random_puzzle('beginner'))
        invalid = ('', code[:-1], code + '0', code.replace('HRD1-', 'HRD2-', 1),
                   code[:-1] + ('F' if code[-1] != 'F' else '0'),
                   practice_code(PUZZLES['classic']))
        for candidate in invalid:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                puzzle_from_practice_code(candidate)

    def test_daily_scores_use_the_opening_date_and_preserve_corrupt_data(self):
        spec = DailyChallengeSpec(date(2024, 2, 29))
        other = DailyChallengeSpec(date(2024, 3, 1))
        session = ChallengeSession(spec, lambda: 0.0)
        self.assertIsNone(session.remaining_time)
        self.assertIsNone(session.remaining_steps)
        with TemporaryDirectory() as directory:
            store = ChallengeRecords(Path(directory), spec)
            with self.assertRaises(ValueError):
                store.save_success(session)
            for move in shortest_path(spec.layout.positions):
                index = index_for_solver_move(session.game.positions, move)
                self.assertEqual(session.move((index,), move.target % BOARD_W - move.source % BOARD_W,
                                              move.target // BOARD_W - move.source // BOARD_W), 1)
            self.assertEqual(session.status, ChallengeStatus.SUCCESS)
            self.assertEqual(stars_for(spec, session.result.steps, session.result.milliseconds), 3)
            self.assertTrue(store.save_success(session))
            self.assertFalse(store.save_success(session))
            self.assertEqual(store.load(), {'steps': spec.layout.minimum_steps, 'milliseconds': 0})
            other_store = ChallengeRecords(Path(directory), other)
            self.assertEqual(other_store.load(), {})
            other_store.path.write_bytes(store.path.read_bytes())
            with self.assertRaises(InvalidChallengeRecord):
                other_store.load()
            store.path.write_bytes(b'broken')
            with self.assertRaises(InvalidChallengeRecord):
                store.save_success(session)
            self.assertEqual(store.path.read_bytes(), b'broken')
