import datetime
import gzip
import io
import logging
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from module.logger import retention
from module.logger.logger import logger, set_file_logger


class LogRetentionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.owner = SimpleNamespace()

    def test_rotation_keeps_previous_failure_and_uncompressed_active_text(self):
        stream = retention.LogStream(self.root, 'global', self.owner)
        with patch.object(retention, 'SEGMENT_BYTES', 32):
            stream.write('before failure: 页面卡住\n')
            stream.write('saving error report\n')
        active = Path(self.owner.log_file)
        self.assertEqual(active.read_text('utf-8'), 'saving error report\n')
        archive, = self.root.glob('*.gz')
        self.assertEqual(gzip.decompress(archive.read_bytes()).decode(), 'before failure: 页面卡住\n')
        self.assertEqual(retention.error_context(active), ['before failure: 页面卡住\n', 'saving error report\n'])

    def test_midnight_switch_preserves_other_instances_and_foreign_files(self):
        stream = retention.LogStream(self.root, 'global', self.owner)
        stream.write('previous day\n')
        previous = Path(self.owner.log_file)
        foreign = self.root / 'notes.gz'
        foreign.write_bytes(b'keep')
        other = self.root / f'{datetime.date.today()}_cn.txt'
        other.write_bytes(b'other')
        tomorrow = datetime.date.today() + datetime.timedelta(days=1)
        with patch.object(retention.datetime, 'date') as clock:
            clock.today.return_value = tomorrow
            stream.write('new day\n')
        self.assertFalse(previous.exists())
        self.assertEqual(Path(self.owner.log_file).name, f'{tomorrow}_global.txt')
        self.assertEqual(retention.error_context(self.owner.log_file), ['previous day\n', 'new day\n'])
        self.assertEqual(foreign.read_bytes(), b'keep')
        self.assertEqual(other.read_bytes(), b'other')

    def test_archive_age_and_byte_limit_apply_across_instances(self):
        paths = [self.root / f'2026-01-01_{i}.txt.{10**18 + i}.gz' for i in range(3)]
        now = time.time()
        for file, age in zip(paths, (15 * 86400, 100, 5)):
            file.write_bytes(gzip.compress(b'old log'))
            os.utime(file, (now - age, now - age))
        retention.LogStream(self.root, 'global', self.owner).write('first')
        self.assertEqual(set(self.root.glob('*.gz')), set(paths[1:]))
        with patch.object(retention, 'ARCHIVE_BYTES', paths[-1].stat().st_size):
            retention.LogStream(self.root, 'cn', self.owner).write('second')
        self.assertEqual(list(self.root.glob('*.gz')), paths[-1:])

    def test_concurrent_writers_keep_complete_entries(self):
        streams = [retention.LogStream(self.root, 'global', self.owner) for _ in range(2)]
        with patch.object(retention, 'SEGMENT_BYTES', 60), ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda i: streams[i % 2].write(f'entry {i}\n'), range(30)))
        rows = Path(self.owner.log_file).read_text('utf-8').splitlines()
        for path in self.root.glob('*.gz'):
            rows.extend(gzip.decompress(path.read_bytes()).decode().splitlines())
        self.assertCountEqual(rows, [f'entry {i}' for i in range(30)])

    def test_interrupted_compression_keeps_original_and_allows_next_rotation(self):
        stream = retention.LogStream(self.root, 'global', self.owner)
        with patch.object(retention, 'SEGMENT_BYTES', 20):
            stream.write('before failure\n')
            with patch.object(retention.shutil, 'copyfileobj', side_effect=OSError('disk full')), \
                    patch('sys.stderr', io.StringIO()) as stderr:
                stream.write('cannot fit\n')
                self.assertIn('AES log write failed', stderr.getvalue())
            self.assertEqual(Path(self.owner.log_file).read_text('utf-8'), 'before failure\n')
            self.assertFalse(list(self.root.glob('*.tmp')))
            stream.write('after failure\n')
        self.assertEqual(retention.error_context(self.owner.log_file), ['before failure\n', 'after failure\n'])

    def test_real_rich_output_includes_a_single_repeat_warning_and_resumes(self):
        original = logger.handlers[:], logger.filters[:], logger.log_file
        old_dir = Path.cwd()
        try:
            os.chdir(self.root)
            logger.handlers = []
            logger.filters = []
            set_file_logger('global')
            for _ in range(125):
                logger.error('recognition failed')
            logger.info('healthy again')
            logger.rule('Next task')
            text = Path(logger.log_file).read_text('utf-8')
            self.assertEqual(text.count('recognition failed'), 99)
            self.assertEqual(text.count('Repeated warning or error 100 times'), 1)
            self.assertIn('healthy again', text)
            self.assertIn('Next task', text)
        finally:
            logger.handlers, logger.filters, logger.log_file = original
            os.chdir(old_dir)

    def test_volume_alert_rearms_and_original_record_is_preserved(self):
        sink = io.StringIO()
        target = logging.getLogger('aes.test.log_rate')
        with (patch.object(target, 'handlers', [logging.StreamHandler(sink)]),
              patch.object(target, 'filters', []), patch.object(target, 'propagate', False),
              patch.object(retention, 'VOLUME_BYTES', 1024),
              patch.object(retention.time, 'monotonic', side_effect=[0, 1, 2, 61])):
            target.addFilter(retention.LogRate(target))
            message = 'x' * 1024
            for _ in range(3):
                target.warning(message)
        self.assertEqual(sink.getvalue().count('Log volume reached'), 2)
        self.assertEqual(sink.getvalue().count(message), 3)

    def test_snapshot_limits_ignore_unrelated_files_and_keep_latest(self):
        folders = [self.root / str(10**12 + i) for i in range(5)]
        for folder in folders:
            folder.mkdir()
            (folder / 'log.txt').write_bytes(b'log')
        (folders[0] / 'private.txt').write_bytes(b'keep')
        with patch.object(retention, 'ERROR_COUNT', 2):
            retention.prune_snapshots(self.root)
        self.assertEqual(set(self.root.iterdir()), {folders[0], *folders[-2:]})
        with patch.object(retention, 'ERROR_BYTES', 4):
            retention.prune_snapshots(self.root)
        self.assertEqual(set(self.root.iterdir()), {folders[0], folders[-1]})
