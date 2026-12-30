"""Local achievement rules and monotonic unlock storage, independent of Qt."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile

from .storage_io import open_regular_file, regular_or_missing
from .challenge import challenge_specs, stars_for, DIFFICULTIES
from .challenge_records import ChallengeRecords
from .puzzles import PUZZLES
from .records import RecordStore
from .progress import Profile
from .campaign import CampaignRecords


@dataclass(frozen=True)
class Achievement:
    id: str
    tier: str
    target: int


ACHIEVEMENTS = (
    Achievement('first_win', 'bronze', 1),
    Achievement('six_boards', 'silver', 6),
    Achievement('no_assist', 'bronze', 1),
    Achievement('optimal', 'gold', 1),
    Achievement('hundred_wins', 'gold', 100),
    Achievement('speed', 'bronze', 1),
    Achievement('step_master', 'bronze', 1),
    Achievement('dual_master', 'silver', 1),
    Achievement('no_regret', 'silver', 1),
    Achievement('three_stars', 'silver', 1),
    Achievement('all_challenges', 'gold', 78),
    Achievement('campaign', 'gold', 1),
)
_IDS = frozenset(a.id for a in ACHIEVEMENTS)


def achievement_progress(profile, directory):
    """Read verified best records; do not invent historical behavior counts."""
    profile = Profile.from_data(profile.stats, profile.best_scores, profile.fastest_seconds, profile.best_replays)
    wins = sum(r['wins'] for r in profile.stats.values())
    solved = {p for p in PUZZLES if profile.stats[p]['wins'] or
              profile.best_scores.get(p, {}).get('steps', 0) >= PUZZLES[p].minimum_steps}
    for p in PUZZLES:
        if RecordStore.for_puzzle(directory, p).load().get('steps', 0) >= PUZZLES[p].minimum_steps:
            solved.add(p)
    counts = dict.fromkeys(('speed', 'step_master', 'dual_master', 'no_regret', 'three_stars', 'all_challenges'), 0)
    modes = dict(time='speed', steps='step_master', dual='dual_master', no_regret='no_regret')
    for spec in challenge_specs():
        try:
            best = ChallengeRecords(directory, spec).load()
        except (OSError, ValueError):
            continue
        if best:
            counts[modes[spec.mode]] += 1
            counts['all_challenges'] += 1
            counts['three_stars'] += stars_for(spec, best['steps'], best['milliseconds']) == 3
    campaign = 0
    for difficulty in DIFFICULTIES:
        try:
            campaign += bool(CampaignRecords(directory, difficulty).load())
        except (OSError, ValueError):
            continue
    return dict(counts, first_win=max(wins, len(solved)), six_boards=len(solved),
                no_assist=sum(r['unassisted_wins'] for r in profile.stats.values()),
                optimal=sum(r['optimal_wins'] for r in profile.stats.values()),
                hundred_wins=wins, campaign=campaign)


def supported_achievement_ids(progress):
    """Achievements corroborated by the current counters and valid-format scores.

    This is local consistency, not proof of genuine human play.
    """
    return frozenset(a.id for a in ACHIEVEMENTS if progress[a.id] >= a.target)


def partition_unlocks(unlocked, progress):
    """Keep historical flags, but do not count unsupported flags as corroborated."""
    supported = unlocked & supported_achievement_ids(progress)
    return supported, unlocked - supported


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate achievement field')
        result[key] = value
    return result


class AchievementStore:
    """Caller holds the existing single-writer progress lock when updating."""
    def __init__(self, directory):
        self.path = Path(directory) / 'achievements-v1.json'

    def _read_raw(self):
        try:
            with open_regular_file(self.path) as src:
                return src.read(4097)
        except FileNotFoundError:
            return None

    def load(self):
        return self._parse(self._read_raw())

    @staticmethod
    def _parse(raw):
        if raw is None:
            return frozenset()
        if len(raw) > 4096:
            raise ValueError('Achievement file too large')
        try:
            data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        except (ValueError, RecursionError) as exc:
            raise ValueError('Invalid achievement file') from exc
        if (not isinstance(data, dict) or set(data) != {'schema', 'unlocked'}
                or type(data['schema']) is not int or data['schema'] != 1
                or not isinstance(data['unlocked'], list)
                or any(not isinstance(k, str) or k not in _IDS for k in data['unlocked'])
                or len(set(data['unlocked'])) != len(data['unlocked'])):
            raise ValueError('Invalid achievement file')
        return frozenset(data['unlocked'])

    def update(self, profile):
        original = self._read_raw()
        before = self._parse(original)  # Preserve corrupt or unknown files.
        progress = achievement_progress(profile, self.path.parent)
        after = before | supported_achievement_ids(progress)
        if after == before:
            return before, frozenset()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix='.achievements-', suffix='.tmp', delete=False) as dst:
                tmp = Path(dst.name)
                json.dump({'schema': 1, 'unlocked': sorted(after)}, dst)
                dst.flush()
                os.fsync(dst.fileno())
            regular_or_missing(self.path)
            if self._read_raw() != original:
                raise OSError('Achievement file changed during write')
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        return after, after - before
