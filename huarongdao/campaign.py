"""Fixed three-stage offline campaign, reusing immutable challenge results."""
from dataclasses import dataclass
from enum import StrEnum
import time
import json
import os
from pathlib import Path
import tempfile

from .storage_io import open_regular_file, regular_or_missing
from .challenge import ChallengeSession, ChallengeSpec, ChallengeResult, DIFFICULTIES, stars_for

CAMPAIGN_VERSION = 1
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
                or type(data['schema']) is not int or data['schema'] != CAMPAIGN_VERSION
                or data['difficulty'] != self.difficulty or not isinstance(data['stages'], list)
                or len(data['stages']) != len(CAMPAIGN_PUZZLES)):
            raise ValueError('Invalid campaign record')
        for puzzle, stage in zip(CAMPAIGN_PUZZLES, data['stages']):
            if (not isinstance(stage, dict) or set(stage) != {'puzzle', 'steps', 'milliseconds'}
                    or stage['puzzle'] != puzzle or not stars_for(
                        ChallengeSpec(puzzle, 'dual', self.difficulty), stage['steps'], stage['milliseconds'])):
                raise ValueError('Invalid campaign stage')
        return {'steps': sum(s['steps'] for s in data['stages']),
                'milliseconds': sum(s['milliseconds'] for s in data['stages'])}

    @staticmethod
    def _unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate campaign field')
            result[key] = value
        return result

    def load(self):
        try:
            with open_regular_file(self.path) as src:
                raw = src.read(4097)
        except FileNotFoundError:
            return {}
        if len(raw) > 4096:
            raise ValueError('Campaign file too large')
        try:
            return self._validate(json.loads(raw.decode('utf-8'), object_pairs_hook=self._unique))
        except (ValueError, RecursionError) as exc:
            raise ValueError('Invalid campaign record') from exc

    def save_success(self, run):
        if not isinstance(run, CampaignSession) or run.poll() != CampaignStatus.SUCCESS or run.result.difficulty != self.difficulty:
            raise ValueError('Only completed matching campaigns can be recorded')
        data = {'schema': CAMPAIGN_VERSION, 'difficulty': self.difficulty, 'stages': [
            {'puzzle': s.spec.puzzle, 'steps': s.steps, 'milliseconds': s.milliseconds}
            for s in run.result.stages]}
        score = self._validate(data)
        old = self.load()
        if old and (old['steps'], old['milliseconds']) <= (score['steps'], score['milliseconds']):
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix='.campaign-', suffix='.tmp', delete=False) as dst:
                tmp = Path(dst.name)
                json.dump(data, dst)
                dst.flush()
                os.fsync(dst.fileno())
            regular_or_missing(self.path)
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        return True
