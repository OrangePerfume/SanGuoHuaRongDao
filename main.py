"""三国华容道 Windows EXE 入口。"""
import os
import sys
import traceback
from datetime import date


def _smoke_practice_checkin(window, app) -> None:
    from PySide6.QtCore import QDate
    from shiboken6 import delete

    from huarongdao.challenge import DailyChallengeSpec
    from huarongdao.core import BOARD_W, index_for_solver_move, shortest_path
    from huarongdao.gui import DailyPracticeCalendarDialog, PracticePuzzleDialog
    from huarongdao.practice_checkins import PracticeCheckins

    directory = window.record_directory
    scores = {p: p.read_bytes() for p in directory.glob('challenge-*.json')}
    spec = DailyChallengeSpec(date.today())
    today = spec.day
    route = shortest_path(spec.layout.positions)
    checkins = PracticeCheckins(directory)
    for repeat in range(2):
        practice = PracticePuzzleDialog(window, daily=spec)
        try:
            for move in route:
                index = index_for_solver_move(practice.game.positions, move)
                practice.move((index,), move.target % BOARD_W - move.source % BOARD_W,
                              move.target // BOARD_W - move.source // BOARD_W, 1)
            if not practice.game.finished or checkins.load_month(today.year, today.month) != {today.day}:
                raise RuntimeError(f'Daily practice check-in failed on attempt {repeat + 1}')
        finally:
            delete(practice)

    calendar = DailyPracticeCalendarDialog(window)
    try:
        calendar.show()
        app.processEvents()
        selected = QDate(today.year, today.month, today.day)
        if calendar.calendar.checked_dates != {selected} or calendar.grab().isNull():
            raise RuntimeError('Practice calendar did not restore or render the check-in')
    finally:
        delete(calendar)
    if {p: p.read_bytes() for p in directory.glob('challenge-*.json')} != scores:
        raise RuntimeError('Daily practice changed official challenge records')


def smoke_test() -> int:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication
    from shiboken6 import delete
    from huarongdao.gui import ASSETS, PORTRAITS, MainWindow, PracticeCodeDialog, PracticePuzzleDialog, font
    from huarongdao.hint import format_hint
    from huarongdao.puzzles import PUZZLES

    app = QApplication([])
    app.setFont(font(11))  # Match the normal game startup font.
    app.setQuitOnLastWindowClosed(False)
    window = None
    try:
        for path in [ASSETS / 'wood_board.jpg', ASSETS / 'wood_dark.jpg', ASSETS / 'red_cliffs.jpg',
                     *(ASSETS / 'portraits' / f'{name}.png' for name in set(PORTRAITS))]:
            if QPixmap(str(path)).isNull():
                raise RuntimeError(f'Bundled resource missing: {path}')
        window = MainWindow()
        window.resize(1170, 840)
        window.show()
        app.processEvents()
        window.hint_button.click()
        hint = window.board.solution_hint
        if hint is None or window.game.steps or window.game.running:
            raise RuntimeError('Next-move hint failed or modified the puzzle')
        for language in ('zh-CN', 'zh-TW', 'en'):
            window.set_language(language, persist=False)
            if (window.board.solution_hint != hint
                    or window.hint_message.text() != format_hint(language, hint)):
                raise RuntimeError(f'Hint translation failed: {language}')
            window.set_help_expanded(True)
            for width, height in ((990, 700), (1170, 840)):
                window.resize(width, height)
                app.processEvents()
                if window.grab().isNull():
                    raise RuntimeError(f'Window render failed: {language} {width}x{height}')
                if not window.board.rect().contains(window.selected_info.geometry()):
                    raise RuntimeError(f'Selection plaque outside board area: {language}')
                for button in (window.stats_button, window.achievement_button,
                               window.challenge_button, window.challenge_overview):
                    rect, _, _, bounds = button.text_layout()
                    if bounds.width() > rect.width() or bounds.height() > rect.height():
                        raise RuntimeError(f'Feature button text overflow: {language} {width}x{height}: {button.text()}')
                for scroll in (window.side_scroll, window.help_scroll):
                    if (scroll.horizontalScrollBar().maximum() != 0
                            or scroll.widget().width() > scroll.viewport().width()):
                        raise RuntimeError(
                            f'Horizontal overflow: {language} {width}x{height} {scroll.objectName()} '
                            f'(window={window.width()}x{window.height()}, '
                            f'content={scroll.widget().width()}, viewport={scroll.viewport().width()}, '
                            f'range={scroll.horizontalScrollBar().maximum()})')
        window.clear_hint_button.click()
        if window.board.solution_hint is not None:
            raise RuntimeError('Next-move hint did not clear')
        for puzzle in PUZZLES.values():
            window.select_puzzle(puzzle.id)
            app.processEvents()
            if (window.game.positions != puzzle.positions
                    or not window.puzzle_actions[puzzle.id].isChecked()
                    or window.game.steps or window.game.running):
                raise RuntimeError(f'Puzzle selection failed: {puzzle.id}')
            window.hint_button.click()
            hint = window.board.solution_hint
            if hint is None or hint.remaining != puzzle.minimum_steps:
                raise RuntimeError(f'Puzzle hint failed: {puzzle.id}')
            window.clear_hint_button.click()
        # Exercise real persisted state with an isolated directory; never use
        # the player's data during a packaged self-test.
        with TemporaryDirectory() as td:
            window.enable_progress(Path(td))
            window.select_puzzle('classic')
            window._make_move(8, 1, 0, 1)
            expected = window.game.positions
            window.close()
            delete(window)
            window = None
            window = MainWindow()
            window.enable_progress(Path(td))
            if (window.game.positions != expected or window.game.steps != 1
                    or not window.game.paused or window.profile.stats['classic']['moves'] != 1):
                raise RuntimeError('Saved game restoration failed')
            window._pause()
            window._undo()
            if window.game.steps or window.profile.stats['classic']['undos'] != 1:
                raise RuntimeError('Restored undo or statistics failed')
            from huarongdao.challenge import ChallengeSpec, DailyChallengeSpec
            from huarongdao.challenge_records import ChallengeRecords
            from huarongdao.core import BOARD_W, shortest_path, index_for_solver_move
            classic = window.game
            specs = [ChallengeSpec('first_arrival', mode, difficulty)
                     for mode, difficulty in (('steps', 'extreme'), ('dual', 'extreme'), ('no_regret', 'standard'))]
            # The official daily challenge can only open for the current date.
            # Resolve it after the other smoke checks, not from a historical date.
            specs.append(None)
            for spec in specs:
                if spec is None:
                    spec = DailyChallengeSpec(date.today())
                if not window._start_challenge(spec):
                    raise RuntimeError('Challenge setup failed')
                for move in shortest_path(window.game.positions):
                    index = index_for_solver_move(window.game.positions, move)
                    window._make_move(index, move.target % BOARD_W - move.source % BOARD_W,
                                      move.target // BOARD_W - move.source // BOARD_W, 1)
                best = ChallengeRecords(Path(td), spec).load()
                if (window.challenge.status != 'success' or not window._challenge_saved
                        or best.get('steps') != spec.layout.minimum_steps
                        or getattr(best, 'replay_status', None) != 'verified'):
                    window._leave_challenge()
                    raise RuntimeError('Challenge settlement failed')
                window._leave_challenge()
            if window.game is not classic or window.game.steps:
                raise RuntimeError('Classic progress isolation failed')
            saved_progress = (Path(td) / 'progress.json').read_bytes()
            practice = PracticePuzzleDialog(window)
            try:
                opening = practice.game.layout
                code = practice.code_field.text()
                practice.hint()
                hint = practice.board.solution_hint
                if hint is None or hint.remaining != practice.game.layout.minimum_steps:
                    raise RuntimeError('Random puzzle hint failed')
                practice.move((hint.piece,), hint.dx, hint.dy, 1)
                if practice.game.steps != 1 or window.game.steps:
                    raise RuntimeError('Random puzzle move or classic state isolation failed')
                if practice.code_field.text() != code:
                    raise RuntimeError('A move changed the opening puzzle code')
            finally:
                delete(practice)
            prompt = PracticeCodeDialog(window, window.language)
            try:
                prompt.code.setText(code[:-1])
                prompt.accept()
                if prompt.puzzle is not None or prompt.error.isHidden():
                    raise RuntimeError('Invalid puzzle code handling failed')
                prompt.code.setText(code.lower())
                prompt.accept()
                if prompt.puzzle != opening:
                    raise RuntimeError('Puzzle code opened a different layout')
                replay = PracticePuzzleDialog(window, puzzle=prompt.puzzle)
                try:
                    if replay.game.positions != opening.positions or replay.game.steps or replay.game.elapsed:
                        raise RuntimeError('Puzzle code did not open a fresh practice session')
                finally:
                    delete(replay)
            finally:
                delete(prompt)
            _smoke_practice_checkin(window, app)
            if (Path(td) / 'progress.json').read_bytes() != saved_progress:
                raise RuntimeError('Practice modified the classic save')
            from huarongdao.achievements import AchievementStore
            from huarongdao.campaign import CampaignRecords, CampaignSession, CampaignStatus
            from huarongdao.gui import achievement_medal
            if not {'step_master', 'dual_master', 'no_regret', 'three_stars'} <= AchievementStore(td).load():
                raise RuntimeError('Challenge achievements were not persisted')
            if achievement_medal(0, 'bronze', True).isNull():
                raise RuntimeError('Achievement medal rendering failed')
            campaign = CampaignSession('standard', lambda: 0.0)
            for i in range(3):
                session = campaign.session
                for move in shortest_path(session.game.positions):
                    index = index_for_solver_move(session.game.positions, move)
                    if not session.move((index,), move.target % 4 - move.source % 4, move.target // 4 - move.source // 4):
                        raise RuntimeError('Campaign move failed')
                if i < 2 and not campaign.advance():
                    raise RuntimeError('Campaign advance failed')
            if campaign.poll() != CampaignStatus.SUCCESS:
                raise RuntimeError('Campaign completion failed')
            campaign_store = CampaignRecords(td, 'standard')
            campaign_store.save_success(campaign)
            if getattr(campaign_store.load(), 'replay_status', None) != 'verified':
                raise RuntimeError('Campaign replay verification failed')
            window._refresh_achievements()
            if 'campaign' not in AchievementStore(td).load():
                raise RuntimeError('Campaign achievement was not persisted')
            # Complete a real classic board and confirm the evidence survives a reload.
            from huarongdao.model import GameModel
            from huarongdao.progress import ProgressStore
            if not window.select_puzzle('first_arrival'):
                raise RuntimeError('Classic replay setup failed')
            for move in shortest_path(window.game.positions):
                index = index_for_solver_move(window.game.positions, move)
                window._make_move(index, move.target % BOARD_W - move.source % BOARD_W,
                                  move.target // BOARD_W - move.source // BOARD_W, 1)
            restored = ProgressStore(Path(td) / 'progress.json').load(GameModel())
            if 'first_arrival' not in restored.best_replays:
                raise RuntimeError('Classic replay evidence was not persisted')
            from huarongdao.gui import BoardWidget
            from huarongdao.replay import ReplayEvidence
            from huarongdao.replay_ui import ReplayDialog
            best = restored.best_scores['first_arrival']
            stages = (ReplayEvidence(PUZZLES['first_arrival'], restored.best_replays['first_arrival'],
                                     best['steps'], best['seconds']*1000),)
            original = {p: p.read_bytes() for p in Path(td).glob('*.json')}
            for evidence in (stages, campaign_store.load_replay(campaign_store.load())):
                playback = ReplayDialog(window, window.language, BoardWidget, evidence, 'Smoke')
                try:
                    playback.show()
                    app.processEvents()
                    for index, stage in enumerate(evidence):
                        playback.stage_combo.setCurrentIndex(index)
                        playback.seek.setValue(playback.seek.maximum())
                        if (not playback.game.finished or playback.game.steps != stage.steps
                                or playback.board.win_banner_visible or playback.grab().isNull()):
                            raise RuntimeError('Visual replay failed')
                    playback.play.click()
                    playback.reject()
                    if playback.timer.isActive():
                        raise RuntimeError('Playback timer was not stopped')
                finally:
                    delete(playback)
            if {p: p.read_bytes() for p in Path(td).glob('*.json')} != original:
                raise RuntimeError('Visual replay modified saved records')
            window.close()
        return 0
    finally:
        if window is not None:
            if window.challenge is not None:
                window._leave_challenge()
            window.close()
            delete(window)
        app.processEvents()
        delete(app)


def smoke_entry() -> int:
    """A frozen windowed program has no reliable stderr; save diagnostics."""
    from pathlib import Path
    log = os.environ.get('HRD_SMOKE_LOG')
    callback_errors = []
    previous_hook = sys.excepthook

    def capture_callback(exc_type, value, tb):
        callback_errors.append(''.join(traceback.format_exception(exc_type, value, tb)))

    sys.excepthook = capture_callback
    try:
        code = smoke_test()
        message = f'EXE_SMOKE: exit={code}\n'
    except Exception:
        code = 1
        message = traceback.format_exc()
    finally:
        sys.excepthook = previous_hook
    if callback_errors:
        code = 1
        message = ('Qt callback exception(s):\n' + '\n'.join(callback_errors)
                   + '\n' + ('EXE_SMOKE: exit=1\n' if message == 'EXE_SMOKE: exit=0\n' else message))
    if log:
        try:
            Path(log).write_text(message, encoding='utf-8')
        except OSError:
            code = 1
            if sys.stderr is not None:
                traceback.print_exc()
    if code and sys.stderr is not None:
        print(message, file=sys.stderr, flush=True)
    return code


if __name__ == '__main__':
    if sys.argv[1:] == ['--smoke-test']:
        raise SystemExit(smoke_entry())
    from huarongdao.gui import run
    raise SystemExit(run())
