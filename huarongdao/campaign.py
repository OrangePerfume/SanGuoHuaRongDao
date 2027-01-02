"""Fixed three-stage offline campaign, reusing immutable challenge results."""
from dataclasses import dataclass
from enum import StrEnum
import time
import hashlib
import json
import os
from pathlib import Path
import tempfile

from .storage_io import open_regular_file, regular_or_missing
from .challenge import ChallengeSession, ChallengeSpec, ChallengeResult, DIFFICULTIES, stars_for
from .replay import ReplayEvidence, ScoreSummary, verify_replay

CAMPAIGN_VERSION = 1  # Rule version / filename, unchanged.
REPLAY_SCHEMA = 2
CAMPAIGN_PUZZLES = ('first_arrival', 'side_by_side', 'classic')


class CampaignStatus(StrEnum):
    ACTIVE = 'active'
    BETWEEN = 'between'
    SUCCESS = 'success'
    FAILED = 'failed'
    ABANDONED = 'abandoned'


@dataclass(frozen=True)
class CampaignResult:
    difficulty: str
    stages: tuple[ChallengeResult, ...]

    @property
    def steps(self):
        return sum(stage.steps for stage in self.stages)

    @property
    def milliseconds(self):
        return sum(stage.milliseconds for stage in self.stages)


class CampaignSession:
    """No retry or skipped stage; explicit advance starts the next clock."""
    def __init__(self, difficulty: str, clock=time.monotonic):
        if difficulty not in DIFFICULTIES:
            raise ValueError('Invalid campaign difficulty')
        self._difficulty = difficulty
        self._clock = clock
        self._stages = []
        self._status = CampaignStatus.ACTIVE
        self._result = None
        self._session = self._new_stage(0)

    def _new_stage(self, index):
        return ChallengeSession(ChallengeSpec(CAMPAIGN_PUZZLES[index], 'dual', self._difficulty), self._clock)

    @property
    def session(self):
        return self._session

    @property
    def completed_stages(self):
        return tuple(self._stages)

    @property
    def result(self):
        return self._result

    def poll(self):
        if self._status != CampaignStatus.ACTIVE:
            return self._status
        status = self._session.poll()
        if status == 'success':
            self._stages.append(self._session.result)
            if len(self._stages) == len(CAMPAIGN_PUZZLES):
                self._result = CampaignResult(self._difficulty, tuple(self._stages))
                self._status = CampaignStatus.SUCCESS
            else:
                self._status = CampaignStatus.BETWEEN
        elif status != 'active':
            self._status = CampaignStatus.FAILED
        return self._status

    def advance(self, clock=None):
        if self.poll() != CampaignStatus.BETWEEN:
            return False
        if clock is not None:
            self._clock = clock
        self._session = self._new_stage(len(self._stages))
        self._status = CampaignStatus.ACTIVE
        return True

    def abandon(self):
        if self.poll() in (CampaignStatus.ACTIVE, CampaignStatus.BETWEEN):
            self._session.abandon()
            self._status = CampaignStatus.ABANDONED


class CampaignRecords:
    """Independent best campaign score, written only under the progress lock."""
    def __init__(self, directory, difficulty):
        if difficulty not in DIFFICULTIES:
            raise ValueError('Invalid campaign difficulty')
        self.difficulty = difficulty
        self.path = Path(directory) / f'campaign-r{CAMPAIGN_VERSION}-{difficulty}.json'

    def _validate(self, data):
        if (not isinstance(data, dict) or set(data) != {'schema', 'difficulty', 'stages'}
                or type(data['schema']) is not int or data['schema'] not in (CAMPAIGN_VERSION, REPLAY_SCHEMA)
                or data['difficulty'] != self.difficulty or not isinstance(data['stages'], list)
                or len(data['stages']) != len(CAMPAIGN_PUZZLES)):
            raise ValueError('Invalid campaign record')
        current = data['schema'] == REPLAY_SCHEMA
        fields = {'puzzle', 'steps', 'milliseconds', 'replay'} if current else {'puzzle', 'steps', 'milliseconds'}
        for puzzle, stage in zip(CAMPAIGN_PUZZLES, data['stages']):
            spec = ChallengeSpec(puzzle, 'dual', self.difficulty)
            if (not isinstance(stage, dict) or set(stage) != fields
                    or stage['puzzle'] != puzzle or not stars_for(spec, stage['steps'], stage['milliseconds'])):
                raise ValueError('Invalid campaign stage')
            if current:
                verify_replay(spec.layout, stage['replay'], stage['steps'], single_cell=True)
        return ScoreSummary({'steps': sum(s['steps'] for s in data['stages']),
                             'milliseconds': sum(s['milliseconds'] for s in data['stages'])},
                            'verified' if current else 'legacy')

    @staticmethod
    def _unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate campaign field')
            result[key] = value
        return result

    def _read_raw(self):
        try:
            with open_regular_file(self.path) as src:
                return src.read(4097)
        except FileNotFoundError:
            return None

    def load(self):
        return self._parse(self._read_raw())

    def _parse(self, raw):
        return self._parse_with_data(raw)[0]

    def _parse_with_data(self, raw: bytes | None):
        if raw is None:
            return {}, None
        if len(raw) > 4096:
            raise ValueError('Campaign file too large')
        try:
            data = json.loads(raw.decode('utf-8'), object_pairs_hook=self._unique)
            best = self._validate(data)
            best.source_digest = hashlib.sha256(raw).digest()
            return best, data
        except (ValueError, RecursionError) as exc:
            raise ValueError('Invalid campaign record') from exc

    def load_replay(self, expected: ScoreSummary) -> tuple[ReplayEvidence, ...]:
        """Re-read the selected snapshot. Never play a replaced record."""
        best, data = self._parse_with_data(self._read_raw())
        if (not best or best.replay_status != 'verified'
                or not isinstance(expected, ScoreSummary)
                or best.source_digest != expected.source_digest or best != expected):
            raise ValueError('Selected record unavailable or changed')
        return tuple(ReplayEvidence(ChallengeSpec(stage['puzzle'], 'dual', self.difficulty).layout,
                                    stage['replay'], stage['steps'], stage['milliseconds'], single_cell=True)
                     for stage in data['stages'])

    def save_success(self, run):
        if not isinstance(run, CampaignSession) or run.poll() != CampaignStatus.SUCCESS or run.result.difficulty != self.difficulty:
            raise ValueError('Only completed matching campaigns can be recorded')
        data = {'schema': REPLAY_SCHEMA, 'difficulty': self.difficulty, 'stages': [
            {'puzzle': s.spec.puzzle, 'steps': s.steps, 'milliseconds': s.milliseconds, 'replay': s.replay}
            for s in run.result.stages]}
        score = self._validate(data)
        original = self._read_raw()
        old = self._parse(original)
        if old and (old['steps'], old['milliseconds']) <= (score['steps'], score['milliseconds']):
            if score != old or old.replay_status == 'verified':
                return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix='.campaign-', suffix='.tmp', delete=False) as dst:
                tmp = Path(dst.name)
                json.dump(data, dst, separators=(',', ':'))
                dst.flush()
                os.fsync(dst.fileno())
            regular_or_missing(self.path)
            if self._read_raw() != original:
                raise OSError('Campaign record changed during write')
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        return True
