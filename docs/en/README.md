[简体中文](../../README.md) · [繁體中文](../../docs/zh-TW/README.md) · [English](../../docs/en/README.md)

# Three Kingdoms Klotski (V1.0.0)

[![Windows CI](https://github.com/OrangePerfume/SanGuoHuaRongDao/actions/workflows/ci.yml/badge.svg)](https://github.com/OrangePerfume/SanGuoHuaRongDao/actions/workflows/ci.yml) [![MIT License](https://img.shields.io/badge/license-MIT-yellow.svg)](../../LICENSE)

A fully offline sliding-block puzzle for **Windows 10 / 11**, featuring the classic *Heng Dao Li Ma* layout, a richly colored wooden board, and Three Kingdoms character illustrations. It brings back the **gameplay**, not the monochrome display.

**V1.0.0** adds a calendar for daily puzzle practice and check-ins, plus shareable daily puzzle codes.

Settings controls background dimming, board opacity and animation speed; the language menu remains in the header. The selection plaque is beside the board; multi-selection retains full names. The hint card displays recommendations and has a separate clear button. Gameplay instructions can be expanded or collapsed.

![Static preview assembled from project artwork, not a running Windows screenshot](../../PREVIEW.png)

> This is a static preview assembled from project artwork. The game UI and documentation both support Simplified Chinese, Traditional Chinese, and English in one Windows EXE.

## Daily challenges and random puzzles

- Open **Puzzles → Practice calendar** to practice today’s puzzle or a past daily puzzle, even without a completed challenge. Practice does not write daily challenge scores.
- Solve today’s daily puzzle in practice to mark the date on the calendar. The calendar shows the days checked in out of the total days in the month. Check-ins are saved locally, counted once per day, and still visible after restarting the game.
- Past daily puzzles remain available for practice. Past puzzles, random practice, and official daily challenges do not count toward today’s check-in.
- Copy a daily puzzle’s opening code in practice. Use **Open by code** to replay the same layout offline.
- Daily records show your current and longest streaks. If you haven’t completed today’s challenge, the current streak counts through yesterday. Select a saved score to practice its original puzzle with hints, undo, and replay while keeping the recorded score intact.
- Open **Challenge records → Daily records** to review your best moves, time, and rating by date. Daily records saved by V0.13.0 are included.
- Copy the code in random practice or go straight to the layout with **Puzzles → Open by code**. Use **Paste** to enter the code. If the code is invalid, correct it in the same dialog. Opening the layout resets the move counter and timer.
- In random practice, choose **Replay puzzle** to reset the move counter and timer for the current layout.
- In practice, press Ctrl+Z to undo or R to replay the current puzzle.

- Open **Challenge mode → Daily challenge** for the puzzle tied to your local calendar date. The same date selects the same puzzle offline. Retry as often as you like. Your daily best is saved separately and ranked by moves, then time.
- Open **Puzzles → Random puzzle** and choose Beginner, Standard, Expert, or Extreme. The solver verifies each layout and displays its minimum number of single-cell moves. You can undo, request a hint, or draw a new puzzle.

## Achievements and campaigns

- Add 12 local achievements with bronze, silver and gold seal medallions, unlock progress, qualifying historical records and unlock notices.
- Add a three-stage campaign (First to the Goal, Side by Side, Heng Dao Li Ma) in four difficulty levels, with independent dual limits per stage. Any failure ends the run; between-stage waiting is excluded.
- Save campaign total moves and time separately, ranked by moves then time, only after completing all stages. Classic and ordinary challenge scores are unaffected.
- Use separate versioned achievement and campaign files, atomic writes and the existing single-writer lock. Invalid files are preserved; missing historical behavior is not invented.
- Keep the main language menu; move animation speed into Settings with background dimming and Restore defaults.
- Separate puzzle progress from game and achievement features with four equally styled buttons in a two-by-two grid.
- Unify dialog, settings, table, progress bar, button and scrollbar styles with the warm Red Cliffs palette; compact alternating challenge-record rows.
- Fix horizontal overflow from two-column feature buttons in narrow English windows with adaptive text wrapping; run build tests and executable smoke checks offscreen and retain diagnostic logs.
- Isolate previous build outputs; local builds produce only the EXE, while GitHub Release retains atomic ZIP packaging and validation; strengthen packaged smoke-test callback diagnostics and stop campaign timers when a stage ends.
- Local builds report each stage and its failure exit code, pause by default to keep diagnostics visible, and support `--no-pause` for unattended builds.
- Replace header controls with icon-only buttons and themed tooltips, show the current language in the tooltip and menu, and distinguish the selected puzzle checkmark from a completed-puzzle text suffix.
- Add adjustable board-surface opacity (0–100%) with live preview, cancel restoration and persisted settings; pieces, frame and text remain opaque.

## Interface language

- Use the **globe icon** in the upper-right corner to choose **简体中文 / 繁體中文 / English**.
- Board labels, character names, controls, help, records, and dialogs change instantly, without restarting the game.
- Simplified Chinese is the default; your last selection is saved. Changing language does not reset the puzzle, undo history, timer, or animation speed.

## Classic puzzles

Use the Puzzle menu to choose Heng Dao Li Ma (116 moves), First to the Goal (47), Side by Side (85), Three Routes (92), The Commander (100), or Encirclement (101). The numbers are shortest paths under the single-piece, single-cell counting rule, not the traditional combined-move count. Heng Dao Li Ma remains the default. Switching confirms discarding current progress; Restart resets only the current puzzle. Each puzzle has its own best score, with the original classic record preserved.

## Saved games and personal records

The current puzzle is saved after moves, undo, pause, hint use, puzzle changes, and exit; elapsed time is checkpointed every five seconds while playing. An unfinished puzzle is restored paused on the next launch. Select Resume game to continue; time spent offline is not counted. Restarting or switching puzzles still requires confirmation and replaces the active save.

Personal records lists earlier best scores for all six puzzles and cumulative completions, unassisted completions, unassisted optimal completions, moves, undos, and hints. The new counters start with this version; earlier best scores are retained. The versioned `progress.json` is stored in the local user data directory. Unreadable files are preserved, and only one window can write a given save.

If saving fails on exit, retry, exit without saving, or cancel. After explicit confirmation, archive an unreadable save in a unique backup folder and start a new record without losing legacy best scores. The personal records dashboard includes fastest completions, total time of recorded completions, distance from the shortest path, manual backups and the data folder. Other windows display saved statistics read-only and do not count local actions.

## Challenge mode

- Add a separate challenge entry for time and move challenges across all six classic puzzles.
- Offer Beginner, Standard, Expert and Extreme limits scaled to each puzzle’s minimum single-cell move count.
- Start the countdown after interface preparation; disable pause, undo and solution hints. Every cell moved per piece counts, including group moves.
- Fail at the time deadline or upon exhausting moves without solving; solving on the final allowed move succeeds.
- Show the outcome and independent best result. Rank time challenges by time first and move challenges by moves first, breaking ties by the other metric.
- Store results by puzzle, mode and difficulty with atomic writes, bounded validation and the existing single-writer lock; preserve invalid files and support retries.
- Active challenges are not resumable and never modify classic saves, undo history or personal statistics. Return to the preserved classic game.
- Add a challenge progress card, low-budget warning and separate result dialog using immutable results, with retry and return actions.
- Add a record overview for all 78 combinations, distinguishing missing and unreadable records.
- Protect classic saves before entering challenges with retry and cancel options; confirm read-only play and archive invalid records only with consent.
- Start timing after interface preparation, constrain group-move previews and distinguish record read and write errors.
- Add dual challenges with simultaneous time and move caps, four difficulty levels per puzzle, and deadline precedence if the time cap is reached.
- Add one no-regret challenge per puzzle without a time or move cap; pause, undo and solution hints remain disabled.
- Rate successful time challenges at 3 stars within 50% of the cap and 2 within 75%; move and no-regret challenges earn 3 at the theoretical minimum and 2 within 120% of it (rounded up). Dual takes the lower rating. Other wins earn 1 star.
- Preserve existing time and move rankings. Rank no-regret by moves first and dual by stars, moves and time in order. Derive ratings from valid best results without migrating old record files.
- Add separate time and move progress indicators and low-budget warnings for dual challenges; show stars at settlement and in the overview for all 78 combinations.


## Rules

- The board has **4 columns × 5 rows**, 10 pieces, and two empty cells.
- Cao Cao occupies **2×2**; Guan Yu **2×1**; four vertical generals each **1×2**; four soldiers each **1×1**.
- Pieces slide horizontally or vertically only. Rotation, overlap, jumping over pieces, and moving outside the board are not allowed.
- Win by moving Cao Cao to the **bottom-center exit**.

## Controls

- **Mouse drag**: Hold a piece and drag it horizontally or vertically. Every intermediate cell must remain legal.
- **Keyboard**: Click a piece or select it with Q / E, then use the arrow keys or WASD to move one cell at a time. Tab / Shift+Tab navigate controls.
- **Shortcuts**: Ctrl+Z to undo, R to restart, Space to pause or resume.
- **Steps and timer**: Each piece moving one cell counts as one step; the timer starts on the first valid move. Best results are saved locally after a win.
- **Click-to-move**: Select a piece, then click an available green destination cell. It moves along a legal straight path, clearing the selection and hint after a successful mouse move.
- **Next move**: Click the sidebar button to mark the recommended piece with a gold outline. The hint card shows the direction and top-left grid cell. Hints do not move pieces or increase the move count; use Clear hint to dismiss the recommendation.
- **Ctrl multi-selection**: Hold Ctrl while selecting additional pieces. The group can move in the same direction by the same distance; any collision or out-of-bounds movement rejects the operation.
- **Full-shape destination hints**: Cao Cao has one 2×2 square hint; the horizontal general has a 2×1 rectangle; vertical generals have 1×2 rectangles; soldiers have 1×1 squares. Hints are not broken into per-cell boxes.
- Merged overlapping destination outlines in the same direction into one uniformly filled rectangle while preserving legal movement distances.
- **Group undo**: One synchronized movement is undone as a single action; the step count remains the number of pieces times the number of cells moved.

- **Smooth animation**: Rapid successive moves continue from each piece’s current displayed position; undo also animates back smoothly.
- **Animation speed**: Choose Slow, Normal, or Fast in Settings. The preference persists across launches.
- **Help panel layout**: The right-side instructions are grouped and wrap automatically; scroll within the panel to read everything in a smaller window.

## Download and run

Download the Windows x64 ZIP for your chosen version from [GitHub Releases](https://github.com/OrangePerfume/SanGuoHuaRongDao/releases). Extract the entire ZIP, then run:

`SanGuoHuaRongDao.exe`

The executable embeds its runtime resources; no separate Python or Qt installation or network access is required. Retain README.md and LICENSE.txt.

Switched Windows distribution to a single-file EXE with a ZIP containing only the executable, README.md and combined LICENSE.txt.

## Running from source / building for Windows

Python 3.12 x64 is recommended:

```bat
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

Run `build.cmd` from the repository root to install build dependencies, execute the tests, and produce `dist\SanGuoHuaRongDao.exe`. Installing dependencies for the first time requires network access. Local builds produce only the EXE and report its measured size; the GitHub Release workflow creates and validates the release ZIP.

## Project layout and verification

| Path | Purpose |
| --- | --- |
| `huarongdao/core.py` | Board rules, collisions, and the puzzle solver |
| `huarongdao/model.py` | Game session, undo, timing, and move counting |
| `huarongdao/gui.py` | PySide6 / Qt user interface |
| `huarongdao/i18n.py` | Simplified Chinese, Traditional Chinese, and English UI text |
| `huarongdao/records.py` | Local best-result storage |
| `huarongdao/assets/` | Character art, wooden textures, and icons |
| `tests/` | Rules, assets, GUI smoke tests, and documentation checks |
| `.github/workflows/` | Windows CI and tag-triggered releases |

Strict test command: `python -X faulthandler tools/run_tests.py --require-qt`. Windows CI covers game rules and the Qt interface; failing checks block the build.

Security and quality gates: CodeQL scans Python source, Ruff checks syntax and selected correctness rules, and pip-audit audits dependencies in the actual Windows build environment. Strict Qt tests, executable startup and archive checks also precede publication.

## License and more information

The project uses the [MIT License](../../LICENSE). See [Third-party notices](THIRD_PARTY_NOTICES.md) for Qt/PySide6 and other dependency obligations. Character artwork was made for this project with AI assistance; no existing movie, television, or game screenshots are included.

[Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Releases](https://github.com/OrangePerfume/SanGuoHuaRongDao/releases)
