"""三国华容道 Windows EXE 入口。"""
import sys
from huarongdao.gui import run


def smoke_test() -> int:
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication
    from shiboken6 import delete
    from huarongdao.gui import ASSETS, PORTRAITS, MainWindow
    from huarongdao.hint import format_hint
    from huarongdao.puzzles import PUZZLES

    app = QApplication([])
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
                for scroll in (window.side_scroll, window.help_scroll):
                    if (scroll.horizontalScrollBar().maximum() != 0
                            or scroll.widget().width() > scroll.viewport().width()):
                        raise RuntimeError(f'Horizontal overflow: {language} {width}x{height} {scroll.objectName()}')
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
            from huarongdao.challenge import ChallengeSpec
            from huarongdao.challenge_records import ChallengeRecords
            from huarongdao.core import shortest_path, index_for_solver_move
            classic = window.game
            for mode, difficulty in (('steps', 'extreme'), ('dual', 'extreme'), ('no_regret', 'standard')):
                spec = ChallengeSpec('first_arrival', mode, difficulty)
                if not window._start_challenge(spec):
                    raise RuntimeError('Challenge setup failed')
                for move in shortest_path(window.game.positions):
                    index = index_for_solver_move(window.game.positions, move)
                    window._make_move(index, move.target % 4 - move.source % 4, move.target // 4 - move.source // 4, 1)
                if (window.challenge.status != 'success' or not window._challenge_saved
                        or ChallengeRecords(Path(td), spec).load().get('steps') != 47):
                    window._leave_challenge()
                    raise RuntimeError('Challenge settlement failed')
                window._leave_challenge()
            if window.game is not classic or window.game.steps:
                raise RuntimeError('Classic progress isolation failed')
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


if __name__ == '__main__':
    raise SystemExit(smoke_test() if sys.argv[1:] == ['--smoke-test'] else run())
