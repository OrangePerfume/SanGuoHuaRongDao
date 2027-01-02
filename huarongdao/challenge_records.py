"""Bounded, atomic, separately ranked challenge best results (single writer)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

from .storage_io import open_regular_file, regular_or_missing
from .challenge import ChallengeSession, ChallengeSpec, ChallengeStatus, DailyChallengeSpec, stars_for
from .core import won
from .replay import MAX_REPLAY_ACTIONS, ReplayEvidence, ScoreSummary, verify_replay

LEGACY_MAX_BYTES = 4096
MAX_BYTES = 64 * 1024
REPLAY_SCHEMA = 3
MAX_MS = 10 * 365 * 24 * 60 * 60 * 1000
MAX_STEPS = (1 << 53) - 1


class InvalidChallengeRecord(ValueError):
    pass


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidChallengeRecord('Duplicate challenge record field')
        result[key] = value
    return result


class ChallengeRecords:
    """Caller must hold the application's existing progress.lock to write."""
    def __init__(self, directory: Path, spec: ChallengeSpec | DailyChallengeSpec):
        self.spec = spec
        if isinstance(spec, DailyChallengeSpec):
            filename = f'challenge-daily-r{spec.rule_version}-{spec.day.isoformat()}.json'
        else:
            filename = f'challenge-r{spec.rule_version}-{spec.puzzle}-{spec.mode}-{spec.difficulty}.json'
        self.path = Path(directory) / filename

    def _identity(self) -> dict:
        identity = {'schema': 2, 'rule_version': self.spec.rule_version,
                    'puzzle': self.spec.puzzle, 'mode': self.spec.mode,
                    'difficulty': self.spec.difficulty}
        if isinstance(self.spec, DailyChallengeSpec):
            identity['date'] = self.spec.day.isoformat()
        return identity

    def _validate(self, data: object) -> dict[str, int]:
        if (not isinstance(data, dict) or type(data.get('schema')) is not int
                or data['schema'] not in (2, REPLAY_SCHEMA)
                or type(data.get('rule_version')) is not int
                or any(data.get(k) != v for k, v in self._identity().items() if k != 'schema')):
            raise InvalidChallengeRecord('Unknown challenge record format')
        current = data['schema'] == REPLAY_SCHEMA
        if (current and set(data) != {*self._identity(), 'steps', 'milliseconds', 'replay'}
                or not current and 'replay' in data):
            raise InvalidChallengeRecord('Invalid replay record fields')
        steps, ms = data.get('steps'), data.get('milliseconds')
        if (type(steps) is not int or not self.spec.layout.minimum_steps <= steps <= MAX_STEPS
                or type(ms) is not int or not 0 <= ms <= MAX_MS
                or (self.spec.step_limit is not None and steps > self.spec.step_limit)
                or (self.spec.time_limit is not None and ms >= self.spec.time_limit * 1000)):
            raise InvalidChallengeRecord('Invalid challenge result')
        status = 'legacy'
        if current:
            if data['replay'] is None:
                if steps <= MAX_REPLAY_ACTIONS:
                    raise InvalidChallengeRecord('Missing replay evidence')
                status = 'limited'
            else:
                verify_replay(self.spec.layout, data['replay'], steps, single_cell=True)
                status = 'verified'
        return ScoreSummary({'steps': steps, 'milliseconds': ms}, status)

    def _read_raw(self) -> bytes | None:
        try:
            with open_regular_file(self.path) as source:
                return source.read(MAX_BYTES + 1)
        except FileNotFoundError:
            return None

    def load(self) -> dict[str, int]:
        return self._parse(self._read_raw())

    def _parse(self, raw: bytes | None) -> dict[str, int]:
        return self._parse_with_data(raw)[0]

    def _parse_with_data(self, raw: bytes | None):
        if raw is None:
            return {}, None
        if len(raw) > MAX_BYTES:
            raise InvalidChallengeRecord('Challenge record too large')
        try:
            data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_fields)
            if isinstance(data, dict) and data.get('schema') == 2 and len(raw) > LEGACY_MAX_BYTES:
                raise InvalidChallengeRecord('Legacy record too large')
            best = self._validate(data)
            best.source_digest = hashlib.sha256(raw).digest()
            return best, data
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise InvalidChallengeRecord('Invalid challenge record') from exc

    def _rank(self, result: dict[str, int]) -> tuple[int, ...]:
        steps, ms = result['steps'], result['milliseconds']
        if self.spec.mode == 'dual':
            return (-stars_for(self.spec, steps, ms), steps, ms)
        return (ms, steps) if self.spec.mode == 'time' else (steps, ms)

    def load_replay(self, expected: ScoreSummary) -> tuple[ReplayEvidence, ...]:
        """Re-read the selected snapshot. Never play a replaced record."""
        best, data = self._parse_with_data(self._read_raw())
        if (not best or best.replay_status != 'verified'
                or not isinstance(expected, ScoreSummary)
                or best.source_digest != expected.source_digest or best != expected):
            raise ValueError('Selected record unavailable or changed')
        return (ReplayEvidence(self.spec.layout, data['replay'], best['steps'],
                               best['milliseconds'], single_cell=True),)

    def save_success(self, session: ChallengeSession) -> bool:
        if not isinstance(session, ChallengeSession):
            raise ValueError('Only completed matching challenges can be recorded')
        snapshot = session.result
        if (snapshot is None or snapshot.spec != self.spec
                or snapshot.status != ChallengeStatus.SUCCESS or not won(snapshot.positions)):
            raise ValueError('Only completed matching challenges can be recorded')
        data = {**self._identity(), 'schema': REPLAY_SCHEMA, 'steps': snapshot.steps,
                'milliseconds': snapshot.milliseconds, 'replay': snapshot.replay}
        result = self._validate(data)
        original = self._read_raw()
        old = self._parse(original)  # Corrupt files are preserved, not overwritten.
        if old:
            upgrade = (result == old and result.replay_status == 'verified'
                       and old.replay_status != 'verified')
            if self._rank(result) >= self._rank(old) and not upgrade:
                return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix='.challenge-', suffix='.tmp', delete=False) as dest:
                tmp = Path(dest.name)
                json.dump(data, dest, separators=(',', ':'))
                dest.flush()
                os.fsync(dest.fileno())
            regular_or_missing(self.path)
            if self._read_raw() != original:
                raise OSError('Challenge record changed during write')
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        return True
