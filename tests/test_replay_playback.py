"""Visual playback stays tied to a complete score and never writes gameplay."""
import base64
from datetime import date, timedelta
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from huarongdao.campaign import CampaignRecords, CampaignSession, CAMPAIGN_PUZZLES
from huarongdao.challenge import ChallengeSession, ChallengeSpec, DailyChallengeSpec
from huarongdao.challenge_records import ChallengeRecords
from huarongdao.core import won
from huarongdao.i18n import LANGUAGES, tr
from huarongdao.model import GameModel
from huarongdao.progress import Profile
from huarongdao.replay import (
    MAX_REPLAY_ACTIONS, InvalidReplay, ReplayEvidence, build_timeline, classic_replay,
    encode_action, encode_replay,
)
from test_challenge import Clock, solve
from test_replay_integrity import solve_classic, reversible_move


SPEC = ChallengeSpec('first_arrival', 'time', 'standard')


def completed(spec=SPEC):
    run = ChallengeSession(spec, Clock())
    solve(run)
    return run


def campaign_run():
    run = CampaignSession('standard', Clock())
    for stage in range(3):
        solve(run.session)
        run.poll()
        if stage < 2:
            run.advance()
    return run


class ReplayTimelineTests(unittest.TestCase):
    def test_classic_group_boundaries_and_step_cost(self):
        game = GameModel()
        game.select_puzzle('classic')
        self.assertEqual(game.move(8, 1, 0, 2), 2)
        self.assertEqual(game.move_group((8, 9), -1, 0, 2), 2)
        solve_classic(game, Profile())
        timeline = build_timeline(ReplayEvidence(game.layout, classic_replay(game), game.steps, 5000))
        self.assertEqual(timeline[0].positions, game.layout.positions)
        self.assertEqual([f.steps for f in timeline[:4]], [0, 1, 2, 6])
        self.assertEqual(timeline[3].positions, game.history[3])
        self.assertEqual(len(timeline), len(game.history)+1)
        self.assertEqual(timeline[-1].steps, game.steps)
        self.assertTrue(won(timeline[-1].positions))
        self.assertFalse(any(won(f.positions) for f in timeline[:-1]))

    def test_invalid_evidence_never_produces_timeline(self):
        result = completed().result
        for text, steps, ms in (
            (result.replay[:-4], result.steps, 0),
            (result.replay, result.steps+1, 0),
            (result.replay, result.steps, -1),
            (encode_replay(base64.b64decode(result.replay)+encode_action((0,), 0, -1)), result.steps+1, 0),
            ('A' * (MAX_REPLAY_ACTIONS*4), result.steps, 0),
        ):
            with self.subTest(steps=steps, size=len(text), ms=ms):
                with self.assertRaises(InvalidReplay):
                    build_timeline(ReplayEvidence(SPEC.layout, text, steps, ms, True))

    def test_bounded_long_replay(self):
        run = completed()
        indices, dx, dy = reversible_move(ChallengeSession(SPEC, Clock()))
        loop = encode_action(indices, dx, dy) + encode_action(indices, -dx, -dy)
        repetitions = (MAX_REPLAY_ACTIONS - run.result.steps)//2
        text = encode_replay(loop*repetitions + base64.b64decode(run.result.replay))
        steps = repetitions*2 + run.result.steps
        frames = build_timeline(ReplayEvidence(SPEC.layout, text, steps, 0, True))
        self.assertEqual(len(frames), steps+1)
        self.assertLessEqual(len(frames), MAX_REPLAY_ACTIONS+1)
        self.assertEqual(frames[-1].steps, steps)
        self.assertTrue(won(frames[-1].positions))

    def test_challenge_snapshot_and_legacy_rejection(self):
        with TemporaryDirectory() as directory:
            store = ChallengeRecords(Path(directory), SPEC)
            store.save_success(completed())
            selected = store.load()
            raw = store.path.read_bytes()
            self.assertNotIn('replay', selected)
            stage, = store.load_replay(selected)
            self.assertEqual(build_timeline(stage)[-1].steps, selected['steps'])
            self.assertEqual(store.path.read_bytes(), raw)
            store.path.write_bytes(raw+b'\n')
            with self.assertRaises(ValueError):
                store.load_replay(selected)
            replacement = store.load()
            self.assertEqual(replacement, selected)
            self.assertNotEqual(replacement.source_digest, selected.source_digest)
            self.assertEqual(store.load_replay(replacement), (stage,))
            legacy = json.loads(raw)
            legacy.pop('replay')
            legacy['schema'] = 2
            store.path.write_text(json.dumps(legacy))
            self.assertEqual(store.load().replay_status, 'legacy')
            with self.assertRaises(ValueError):
                store.load_replay(store.load())
            store.path.unlink()
            with self.assertRaises(ValueError):
                store.load_replay(selected)

    def test_campaign_stage_order_and_replacement(self):
        with TemporaryDirectory() as directory:
            store = CampaignRecords(Path(directory), 'standard')
            store.save_success(campaign_run())
            raw = store.path.read_bytes()
            selected = store.load()
            stages = store.load_replay(selected)
            self.assertEqual(tuple(s.layout.id for s in stages), CAMPAIGN_PUZZLES)
            self.assertEqual(sum(s.steps for s in stages), selected['steps'])
            self.assertTrue(all(won(build_timeline(s)[-1].positions) for s in stages))
            self.assertEqual(store.path.read_bytes(), raw)
            store.path.write_bytes(raw+b' ')
            with self.assertRaises(ValueError):
                store.load_replay(selected)


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Requires PySide6 / Qt')
class ReplayPlaybackGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_playback_controls_three_locales_and_isolated_model(self):
        from PySide6.QtCore import Qt
        from huarongdao.gui import BoardWidget, font
        from huarongdao.replay_ui import ReplayDialog
        stages = tuple(ReplayEvidence(s.spec.layout, s.replay, s.steps, 1200, True)
                       for s in campaign_run().result.stages)
        for language, _ in LANGUAGES:
            with self.subTest(language=language):
                dialog = ReplayDialog(None, language, BoardWidget, stages, 'test')
                try:
                    dialog.setFont(font(11))
                    dialog.resize(440, 610)
                    dialog.show()
                    self.app.processEvents()
                    self.assertLess(dialog.board.geometry().bottom(), dialog.progress.geometry().top())
                    self.assertEqual(dialog.game.positions, stages[0].layout.positions)
                    self.assertFalse(dialog.game.running)
                    self.assertTrue(dialog.board.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
                    self.assertEqual(dialog.board.focusPolicy(), Qt.FocusPolicy.NoFocus)
                    dialog.next.click()
                    self.assertEqual(dialog.index, 1)
                    self.assertEqual(dialog.game.steps, 1)
                    dialog.previous.click()
                    self.assertEqual(dialog.index, 0)
                    dialog.play.click()
                    self.assertTrue(dialog.timer.isActive())
                    dialog.advance()
                    self.assertEqual(dialog.index, 1)
                    dialog.play.click()
                    self.assertFalse(dialog.timer.isActive())
                    dialog.seek.setValue(dialog.seek.maximum())
                    self.assertTrue(dialog.game.finished)
                    self.assertFalse(dialog.board.win_banner_visible)
                    self.assertEqual(dialog.game.steps, stages[0].steps)
                    dialog.play.click()
                    self.assertTrue(dialog.timer.isActive())
                    self.assertEqual(dialog.index, 0)
                    dialog.speed.setCurrentIndex(3)
                    self.assertEqual(dialog.timer.interval(), 120)
                    self.assertTrue(dialog.timer.isActive())
                    dialog.stage_combo.setCurrentIndex(1)
                    self.assertFalse(dialog.timer.isActive())
                    self.assertEqual(dialog.game.positions, stages[1].layout.positions)
                    self.assertEqual(dialog.seek.maximum(), stages[1].steps)
                    dialog.seek.setValue(stages[1].steps-1)
                    dialog.play.click()
                    dialog.advance()
                    self.assertTrue(dialog.game.finished)
                    self.assertFalse(dialog.timer.isActive())
                    self.assertEqual(dialog.play.text(), tr(language, 'replay_play'))
                    dialog.first.click()
                    self.assertEqual(dialog.game.steps, 0)
                    dialog.play.click()
                    dialog.reject()
                    self.assertFalse(dialog.timer.isActive())
                    self.assertFalse(dialog.board._motion.starts)
                    self.assertFalse(dialog.game.history)
                finally:
                    dialog.close()
                    dialog.deleteLater()
                    self.app.processEvents()

    def test_classic_score_entry_preserves_current_game_profile_and_files(self):
        from PySide6.QtWidgets import QPushButton
        from huarongdao.gui import MainWindow
        from huarongdao.replay_ui import ReplayDialog
        with TemporaryDirectory() as directory:
            root = Path(directory)
            window = MainWindow()
            try:
                window.enable_progress(root)
                game = GameModel()
                game.select_puzzle('first_arrival')
                solve_classic(game, window.profile)
                window.profile.record_completion(game)
                window.profile.remember_best(game.puzzle_id, game.steps, 23, replay=classic_replay(game))
                window._make_move(8, 1, 0, 1)
                self.assertTrue(window.game.running)
                before = (window.game.positions, window.game.steps, list(window.game.history),
                          dict(window.profile.best_scores), dict(window.profile.best_replays))
                files = {p: p.read_bytes() for p in root.rglob('*.json')}
                opened = []

                def replay(dialog):
                    dialog.seek.setValue(dialog.seek.maximum())
                    opened.append((dialog.game is window.game, window.game.running, dialog.stages[0].layout,
                                   dialog.game.finished, window._progress_timer.isActive()))
                    return 0

                def check(dialog):
                    button = dialog.findChild(QPushButton, 'classicReplay_first_arrival')
                    self.assertTrue(button.isEnabled())
                    button.click()
                    return 0

                with (patch.object(ReplayDialog, 'exec', new=replay),
                      patch.object(window, '_exec_preferences_dialog', side_effect=check)):
                    window._open_statistics()
                self.assertEqual(opened, [(False, False, game.layout, True, False)])
                self.assertTrue(window.game.running)
                self.assertTrue(window._progress_timer.isActive())
                self.assertEqual(before, (window.game.positions, window.game.steps, window.game.history,
                                         window.profile.best_scores, window.profile.best_replays))
                self.assertEqual(files, {p: p.read_bytes() for p in root.rglob('*.json')})
            finally:
                window.close()

    def test_regular_and_campaign_entry_and_changed_snapshot(self):
        from PySide6.QtWidgets import QComboBox, QMessageBox, QPushButton, QTabWidget, QTableWidget
        from huarongdao.gui import MainWindow
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = ChallengeRecords(root, SPEC)
            store.save_success(completed())
            CampaignRecords(root, 'standard').save_success(campaign_run())
            window = MainWindow()
            try:
                window.enable_progress(root)

                def inspect_regular(dialog):
                    table = dialog.findChild(QTabWidget).currentWidget().findChild(QTableWidget)
                    button = dialog.findChild(QPushButton, 'standardScoreReplay')
                    self.assertFalse(button.isEnabled())
                    row = next(i for i in range(table.rowCount())
                               if table.item(i, 4).text() == tr(window.language, 'replay_verified'))
                    table.selectRow(row)
                    self.assertTrue(button.isEnabled())
                    store.path.write_bytes(store.path.read_bytes()+b' ')
                    with patch.object(QMessageBox, 'warning') as warning:
                        button.click()
                        warning.assert_called_once()
                    return 0

                with patch.object(window, '_exec_preferences_dialog', side_effect=inspect_regular):
                    window._open_challenge_overview()

                def inspect_campaign(dialog):
                    button = dialog.findChild(QPushButton, 'campaignScoreReplay')
                    combo = dialog.findChild(QComboBox)
                    combo.setCurrentIndex(combo.findData('standard'))
                    self.assertTrue(button.isEnabled())
                    with patch.object(window, '_open_score_replay') as opened:
                        button.click()
                        self.assertEqual(len(opened.call_args.args[1]()), 3)
                    combo.setCurrentIndex(combo.findData('extreme'))
                    self.assertFalse(button.isEnabled())
                    return 0

                with patch.object(window, '_exec_preferences_dialog', side_effect=inspect_campaign):
                    window._open_campaign()
            finally:
                window.close()

    def test_daily_history_pagination_selection_and_lazy_replay(self):
        from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QTableWidget, QWidget
        from huarongdao.gui import MainWindow
        from huarongdao.challenge_ui import read_daily_overview
        first = date(2024, 1, 1)
        dates = [first+timedelta(days=i) for i in range(365)]
        target = dates[-1]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for day in dates[:-1]:
                spec = DailyChallengeSpec(day)
                store = ChallengeRecords(root, spec)
                store.path.write_text(json.dumps({**store._identity(), 'steps': spec.layout.minimum_steps, 'milliseconds': 500}))
            store = ChallengeRecords(root, DailyChallengeSpec(target))
            store.save_success(completed(store.spec))
            window = MainWindow()
            page = QWidget(window)
            try:
                window.enable_progress(root)
                with patch('huarongdao.gui.read_daily_overview', wraps=read_daily_overview) as read:
                    window._populate_daily_overview(page)
                    table = page.findChild(QTableWidget)
                    replay = page.findChild(QPushButton, 'dailyScoreReplay')
                    prev = page.findChild(QPushButton, 'dailyPreviousPage')
                    next_page = page.findChild(QPushButton, 'dailyNextPage')
                    order = page.findChild(QComboBox, 'dailyHistoryOrder')
                    summary = page.findChild(QLabel, 'dailyHistorySummary')
                    original_summary = summary.text()
                    self.assertEqual(table.rowCount(), 120)
                    self.assertFalse(prev.isEnabled())
                    self.assertFalse(replay.isEnabled())
                    table.selectRow(0)
                    self.assertTrue(replay.isEnabled())
                    order.setCurrentIndex(order.findData('oldest'))
                    self.assertEqual(table.currentRow(), 4)
                    self.assertEqual(table.rowCount(), 5)
                    self.assertEqual(table.item(table.currentRow(), 0).text(), target.isoformat())
                    self.assertTrue(replay.isEnabled())
                    with patch.object(window, '_open_score_replay') as opened:
                        replay.click()
                        stages = opened.call_args.args[1]()
                        self.assertEqual(stages[0].layout, store.spec.layout)
                    prev.click()
                    self.assertEqual(table.rowCount(), 120)
                    self.assertFalse(replay.isEnabled())
                    next_page.click()
                    self.assertFalse(replay.isEnabled())
                    self.assertFalse(next_page.isEnabled())
                    self.assertEqual(summary.text(), original_summary)
                    read.assert_called_once_with(root)
            finally:
                page.deleteLater()
                window.close()


if __name__ == '__main__':
    unittest.main()
