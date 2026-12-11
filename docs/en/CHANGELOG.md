[简体中文](../../CHANGELOG.md) · [繁體中文](../../docs/zh-TW/CHANGELOG.md) · [English](../../docs/en/CHANGELOG.md)

# Changelog

## V1.0.0

- Open **Puzzles → Practice calendar** to practice today’s puzzle or a past daily puzzle, even without a completed challenge. Practice does not write daily challenge scores.
- Solve today’s daily puzzle in practice to mark the date on the calendar. The calendar shows the days checked in out of the total days in the month. Check-ins are saved locally, counted once per day, and still visible after restarting the game.
- Past daily puzzles remain available for practice. Past puzzles, random practice, and official daily challenges do not count toward today’s check-in.
- Copy a daily puzzle’s opening code in practice. Use **Open by code** to replay the same layout offline.

## V0.15.0 — 2026-12-07

- Copy or paste an offline puzzle code in random practice to reopen the exact starting layout at its matching difficulty.
- An invalid code or a cancelled switch preserves the current practice session. Opening a puzzle resets the move counter and timer.
- Open a shared layout directly from **Puzzles → Open by code**. Paste a code and correct errors in the same dialog.

## V0.14.0 — 2026-12-06

- Show current and longest streaks in Daily records and open the original puzzle for practice from a valid historical score.
- Add a **Daily records** tab to **Challenge records** with the best move count, time, and rating for each saved date. It reads records created by V0.13.0.
- Add **Replay puzzle** to random practice. It resets the move counter and timer for the current layout.
- Add Ctrl+Z and R shortcuts to random and historical puzzle practice, and release challenge record windows after closing them.

## V0.13.0 — 2026-12-03

- Add an offline daily challenge with a shared puzzle for each calendar date, retries, star ratings, and a separate daily best.
- Add random puzzles in four difficulty levels based on the minimum number of single-cell moves, with hints, undo, and a new-puzzle action.
- Integrate both features into all three languages and preserve classic saves when switching modes.

## V0.12.0 — 2026-11-30

- Add 12 local achievements with bronze, silver and gold seal medallions, unlock progress, qualifying historical records and unlock notices.
- Add a three-stage campaign (First to the Goal, Side by Side, Heng Dao Li Ma) in four difficulty levels, with independent dual limits per stage. Any failure ends the run; between-stage waiting is excluded.
- Save campaign total moves and time separately, ranked by moves then time, only after completing all stages. Classic and ordinary challenge scores are unaffected.
- Use separate versioned achievement and campaign files, atomic writes and the existing single-writer lock. Invalid files are preserved; missing historical behavior is not invented.
- Keep the main language menu; move animation speed into Settings with background dimming and Restore defaults.
- Separate puzzle progress from game and achievement features with four equally styled buttons in a two-by-two grid.
- Unify dialog, settings, table, progress bar, button and scrollbar styles with the warm Red Cliffs palette; compact alternating challenge-record rows and match the About project link to the body text color while retaining its underline.
- Fix horizontal overflow from two-column feature buttons in narrow English windows with adaptive text wrapping; run build tests and executable smoke checks offscreen and retain diagnostic logs.
- Isolate previous build outputs; local builds produce only the EXE, while GitHub Release retains atomic ZIP packaging and validation; strengthen packaged smoke-test callback diagnostics and stop campaign timers when a stage ends.
- Local builds report each stage and its failure exit code, pause by default to keep diagnostics visible, and support `--no-pause` for unattended builds.
- Replace header controls with icon-only buttons and themed tooltips, show the current language in the tooltip and menu, and distinguish the selected puzzle checkmark from a completed-puzzle text suffix.
- Add adjustable board-surface opacity (0–100%) with live preview, cancel restoration and persisted settings; pieces, frame and text remain opaque.
- Extend achievement, campaign, data-integrity, settings-layout and theme regression tests while retaining existing security and quality gates.

## V0.11.0 — 2026-11-29

- Add dual challenges with simultaneous time and move caps, four difficulty levels per puzzle, and deadline precedence if the time cap is reached.
- Add one no-regret challenge per puzzle without a time or move cap; pause, undo and solution hints remain disabled.
- Rate successful time challenges at 3 stars within 50% of the cap and 2 within 75%; move and no-regret challenges earn 3 at the theoretical minimum and 2 within 120% of it (rounded up). Dual takes the lower rating. Other wins earn 1 star.
- Preserve existing time and move rankings. Rank no-regret by moves first and dual by stars, moves and time in order. Derive ratings from valid best results without migrating old record files.
- Add separate time and move progress indicators and low-budget warnings for dual challenges; show stars at settlement and in the overview for all 78 combinations.
- Extend regression coverage of both constraints, no-regret, rating boundaries, legacy records and GUI integration while retaining security and quality gates.

## V0.10.0 — 2026-11-27

- Add a separate challenge entry for time and move challenges across all six classic puzzles.
- Offer Beginner, Standard, Expert and Extreme limits scaled to each puzzle’s minimum single-cell move count.
- Start the countdown after interface preparation; disable pause, undo and solution hints. Every cell moved per piece counts, including group moves.
- Fail at the time deadline or upon exhausting moves without solving; solving on the final allowed move succeeds.
- Show the outcome and independent best result. Rank time challenges by time first and move challenges by moves first, breaking ties by the other metric.
- Store results by puzzle, mode and difficulty with atomic writes, bounded validation and the existing single-writer lock; preserve invalid files and support retries.
- Active challenges are not resumable and never modify classic saves, undo history or personal statistics. Return to the preserved classic game.
- Localize challenge controls in all three languages, extend rule, isolation, boundary, GUI and executable smoke tests, and retain existing security and quality gates.
- Add a challenge progress card, low-budget warning and separate result dialog using immutable results, with retry and return actions.
- Add a record overview for all 48 combinations, distinguishing missing and unreadable records.
- Protect classic saves before entering challenges with retry and cancel options; confirm read-only play and archive invalid records only with consent.
- Start timing after interface preparation, constrain group-move previews and distinguish record read and write errors.


## V0.9.0 — 2026-11-27

- Add versioned local autosaves preserving the active puzzle, steps, elapsed time, undo history and assist counters; resume unfinished games paused without counting offline time.
- Add a personal records window for all puzzles with earlier best scores, completions, unassisted and unassisted optimal completions, moves, undos and hints.
- Prepare statistics for future challenges and achievements, count each attempt only once across undo and re-completion, and retain legacy best scores.
- Use atomic writes, file locking, bounded file and history sizes, and legal-history replay validation; preserve unreadable or incompatible saves.
- Introduce CodeQL, Ruff, dependency vulnerability auditing and dependency consistency checks alongside strict functional, executable startup and archive gates.
- Separate build and release privileges, pin the release source commit, harden local best-score validation, and extend persistence and statistics regression tests.
- Protect exit on save failure; archive unreadable saves before rebuilding, add manual backups and a data-folder shortcut, and display read-only statistics in other windows.
- Commit best scores atomically with statistics, retry legacy score synchronization, and skip unchanged snapshots.
- Redesign the personal records dashboard, add fastest completions, total completed-game time, shortest-path gaps and new-best notifications.
- Upgrade and pin Pillow 13.0.0 to address known dependency vulnerabilities.

## V0.8.0 — 2026-11-27

- Add six classic one-horizontal-general layouts and a top-bar puzzle menu.
- Display solver-verified shortest paths using the single-cell move-counting rule.
- Confirm discarding progress before switching; clear timer, undo, selection and hint state; restart the current puzzle.
- Store best scores per puzzle and preserve the original classic record.
- Localize puzzle names, prompts and menus in three languages; add solvability and switching regression tests.

## V0.7.0 — 2026-11-26

- Introduced an original Red Cliffs scene with Sun–Liu alliance banners, retaining the illustrated pieces and wooden board.
- Redesigned the main window with language, settings and about controls, a selection plaque and a dedicated hint card.
- Placed undo and pause side by side; added a separate clear-hint control and collapsible gameplay instructions.
- Added a settings dialog for background dimming, animation speed and interface language, with persistent preferences.
- Added an About dialog with version, license and project link.
- Improved responsive three-language layouts while preserving game rules, movement and score logic.

## V0.6.0 — 2026-11-26

- Added a Next move button that recommends one legal single-cell slide using the existing shortest-path solver, without moving pieces automatically.
- Highlighted the recommended piece with a gold outline and explained its location and direction in the footer, independently of the green destination hints.
- Added manual hint clearing and invalidated stale hints after board changes, undo, pause, or restart.
- Localized hints in Simplified Chinese, Traditional Chinese, and English while preserving puzzle state and move counts during language changes.
- Added regression tests for hint legality, puzzle state, three-language display, and window layout.

## V0.5.0 — 2026-11-26

- Fixed hit testing during piece animations by sharing visual geometry with rendering and preserving clickable piece margins (PR #5).
- Checked both visual and logical vacancy during animation to prevent unintended movement on mouse release.
- Fixed potential duplicate completion notifications after rapid undo and re-completion; notifications wait for animation completion and are canceled on undo, restart, or window closure.
- Fixed keyboard focus trapping on the board: Q / E select pieces, Tab / Shift+Tab navigate controls, and arrows / WASD still move pieces.
- Added regression tests for completion notifications, animation speed, consecutive dragging, multi-selection, undo, and keyboard focus navigation.

## V0.4.0 — 2026-11-25

- Fixed horizontal overflow in the English sidebar at smaller window sizes and improved wrapping and sidebar width adaptation across all three languages.
- Added a language-switching button in the upper-right corner: Simplified Chinese, Traditional Chinese, and English, updated immediately.
- Localized board labels, character names, controls, records, timers, help text, speed settings, and confirmation dialogs.
- Saved the chosen UI language across launches; switching languages preserves the puzzle, undo history, timer, and animation speed.
- Preserved full-shape destination hints and responsive layout, with improved fitting of longer English character names on piece labels.
- Added regression checks for translation coverage, formatting arguments, persistence, and window geometry.
- Merged overlapping destination outlines in the same direction into one uniformly filled rectangle while preserving legal movement distances.
- Switched Windows distribution to a single-file EXE with a ZIP containing only the executable, README.md and combined LICENSE.txt.

## V0.3.0 — 2026-11-21

- Improved fast consecutive moves: animations continue from the current on-screen position rather than restarting from an outdated cell.
- Added smooth visual undo for single pieces and grouped moves, including during ongoing animations.
- Added persistent Slow, Normal, and Fast animation speed choices in the right-hand panel.
- Reported measured sizes of the EXE, application folder, and Windows release ZIP during local builds and GitHub Actions.
- Improved automated GitHub Releases: preserve a downloadable Windows build artifact; update assets when the version Release already exists.
- Added regression tests for animation continuity, undo, speed presets, and build-size measurement.

## V0.2.0 — 2026-11-20

- Improved the right-side help panel with grouped instructions, automatic wrapping, and an independently scrollable area to prevent clipped text on smaller windows.

- Added selecting a piece and clicking a legal destination cell to slide along an unobstructed straight path.
- Added Ctrl+click multi-selection and synchronized movement by dragging, clicking a destination cell, or pressing direction keys.
- Applied group-level collision and boundary checks with equal direction and distance. Steps remain proportional to pieces × cells; one group operation can be undone together.
- Rendered destination hints using each piece's complete footprint: one 2×2 square for Cao Cao, a 2×1 rectangle for the horizontal general, 1×2 rectangles for vertical generals, and 1×1 squares for soldiers.
- Cleared selection and green hints after successful mouse moves, preserved them after invalid moves, and kept keyboard selection while hiding destination hints.
- Added group movement, hint geometry, and Qt interaction regression tests.

## V0.1.0 — 2026-11-04

- Implemented the classic 4×5 *Heng Dao Li Ma* puzzle, collision and boundary checks, and the win condition.
- Added painted Three Kingdoms characters, a wooden board, and parchment-themed controls.
- Supported single-piece drag movement (including legal multi-cell straight moves), arrow/WASD keys, undo, restart, and pause.
- Started the timer on the first valid move, counted one step per piece per cell, and stored local best scores after a win.
- Included rules, session, record, asset, and basic GUI tests, along with the Windows build script.

