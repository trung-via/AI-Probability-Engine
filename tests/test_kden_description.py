import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from ape.historical_evidence import read_kden_description, KDEN_DESCRIPTION, KDEN_PROBABILITY
from ape.research_console_v2 import main

UTC = timezone.utc
START = datetime(2022, 5, 15, 12, tzinfo=UTC)


def row(i, temp):
    utc = START + timedelta(minutes=i)
    local = utc.astimezone(timezone(timedelta(hours=-7)))
    return ('03017KDEN DEN' + local.strftime('%Y%m%d%H%M') + utc.strftime('%H%M') + ' ' * 63 + f'{temp:5d}{0:5d}' + ' ' * 10).encode('ascii')


class KdenDescriptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'fixture.raw'

    def read(self, rows):
        data = b'\n'.join(rows) + b'\n'
        self.path.write_bytes(data)
        return read_kden_description(self.path, hashlib.sha256(data).hexdigest())

    def test_utc_boundary_and_zero_not_null(self):
        # Unsorted, midnight UTC roll-over, last valid endpoint; no future use.
        indices = [*range(-3, 2), *range(718, 723), *range(1076, 1081)]
        result = self.read([row(1081, 99), row(-4, 99)] + [row(i, 0) for i in reversed(indices)])
        self.assertEqual(result['valid_windows'], 3)
        self.assertEqual(result['description']['maximum_f'], 0)
        self.assertEqual([x['endpoint_utc'] for x in result['description']['ties']], ['2022-05-15T12:01:00+00:00', '2022-05-16T00:02:00+00:00', '2022-05-16T06:00:00+00:00'])
        self.assertIsNone(result['probability']['p'])

    def test_missing_history_means_no_window(self):
        result = self.read([row(i, 4) for i in range(-2, 2)])
        self.assertEqual(result['excluded_windows'], 1080)
        self.assertIsNone(result['description']['maximum_f'])
        self.assertEqual(result['description']['ties'], [])

    def test_conflict_and_same_temp_duplicates(self):
        rows = [row(i, 8) for i in range(-3, 3)]
        result = self.read(rows + [row(-3, 8), row(-3, 9), row(2, 8)])
        self.assertEqual(result['minute_status']['conflicting_or_invalid'], 1)
        self.assertEqual(result['minute_status']['duplicate_temperature_consensus'], 1)
        self.assertEqual(result['valid_windows'], 1)
        self.assertEqual(result['description']['maximum_f'], 8)
        self.assertEqual(result['description']['ties'][0]['integer_f'], [8]*5)

    def test_missing_dew_does_not_invalidate_temperature(self):
        rows = [row(i, 8) for i in range(-3, 2)]
        rows[1] = rows[1][:97] + b' ' * 5 + rows[1][102:]
        duplicate = rows[0][:97] + b' ' * 5 + rows[0][102:]
        result = self.read(rows + [duplicate])
        self.assertEqual(result['valid_windows'], 1)
        self.assertEqual(result['description']['maximum_f'], 8)
        self.assertEqual(result['minute_status']['duplicate_temperature_consensus'], 1)
        self.assertEqual(result['minute_status']['conflicting_or_invalid'], 0)

    def test_hash_tamper_and_utc_conflict(self):
        raw = row(1, 4)
        self.path.write_bytes(raw + b' ')
        with self.assertRaisesRegex(ValueError, 'SHA mismatch'):
            read_kden_description(self.path, hashlib.sha256(raw).hexdigest())
        with self.assertRaisesRegex(ValueError, 'UTC/month mismatch'):
            self.read([raw[:25] + b'9999' + raw[29:]])

    def test_console_uses_same_reader_and_blocks_job_mode(self):
        from io import StringIO
        from contextlib import redirect_stdout, redirect_stderr
        import json
        expected = self.read([row(i, 5) for i in range(-3, 2)])
        args = ['--kden-raw', str(self.path), '--kden-pin', hashlib.sha256(self.path.read_bytes()).hexdigest()]
        for q in (KDEN_DESCRIPTION, KDEN_PROBABILITY):
            with patch('ape.research_console_v2.ask_shared', side_effect=AssertionError('unexpected dispatch')), redirect_stdout(StringIO()) as out:
                main(args + ['--kden-cli', '--question', q])
            self.assertEqual(json.loads(out.getvalue()), expected)
        with patch('ape.research_console_v2.historical_bundle_gui') as gui:
            main(args)
            gui.assert_called_once_with(expected)
        for more in (['--job-dir', 'jobs'], ['--question', 'unrelated'], ['--ape2-cli'], ['--mode', 'research']):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                main(args + more)
