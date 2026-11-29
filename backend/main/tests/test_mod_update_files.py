import os
import tempfile
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

from main.mod_update_files import BackupUncertainError, prepare_backup


@skipUnless(os.name == 'posix' and hasattr(os, 'listxattr'), 'requires secure POSIX primitives')
class ModUpdateFilesystemTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.mod = self.root / '123'
        self.mod.mkdir()
        (self.mod / 'old').write_text('old')

    def prepare(self):
        return prepare_backup(str(self.root), '123', 'job1', 'item1', lambda: None, expected_root_identity=(self.root.stat().st_dev, self.root.stat().st_ino))

    def test_restore_original(self):
        backup = self.prepare()
        self.assertFalse(self.mod.exists())
        backup.restore()
        self.assertEqual((self.mod / 'old').read_text(), 'old')

    def test_discard_after_publication(self):
        backup = self.prepare()
        self.mod.mkdir()
        (self.mod / 'new').write_text('new')
        backup.discard()
        self.assertTrue((self.mod / 'new').exists())
        self.assertFalse(Path(backup.backup_path).exists())

    def test_occupied_restore_preserves_both(self):
        backup = self.prepare()
        self.mod.mkdir()
        (self.mod / 'new').write_text('new')
        with self.assertRaises(BackupUncertainError):
            backup.restore()
        self.assertTrue((self.mod / 'new').exists())
        self.assertTrue((Path(backup.backup_path) / 'payload' / 'old').exists())

    def test_reject_non_numeric_and_symlink(self):
        with self.assertRaises(ValueError):
            prepare_backup(str(self.root), '../123', 'job1', 'item1', lambda: None, expected_root_identity=(self.root.stat().st_dev, self.root.stat().st_ino))
        self.mod.rename(self.root / 'other')
        self.mod.symlink_to(self.root / 'other', target_is_directory=True)
        with self.assertRaises(OSError):
            self.prepare()
        self.assertTrue((self.root / 'other' / 'old').exists())

class ModUpdatePlatformTests(SimpleTestCase):
    def test_invalid_identifiers_are_rejected_before_filesystem_access(self):
        for mod_id, job_id in [('1/2', 'job'), ('１２３', 'job'), ('123', '../job')]:
            with self.subTest(mod_id=mod_id, job_id=job_id):
                with self.assertRaises(ValueError):
                    prepare_backup('unused', mod_id, job_id, 'item', lambda: None, expected_root_identity=(7, 2))

    def test_unsupported_platform_fails_before_mutation(self):
        from unittest.mock import patch
        with patch('main.mod_update_files.sys.platform', 'win32'):
            with patch('main.mod_update_files.os.mkdir') as mkdir:
                with self.assertRaises(BackupUncertainError):
                    prepare_backup('unused', '123', 'job', 'item', lambda: None, expected_root_identity=(7, 2))
                mkdir.assert_not_called()

class FakeBackupOperations:
    """Small in-memory model of pinned directory names and atomic rename."""
    def __init__(self):
        self.entries = {1: {'123': (7, 11)}, 2: {}}
        self.backup_name = '.asm-mod-update-job-item'
        self.on_rename = None
        self.removed = []
        self.cleaned = []
        self.symlink = False

    def entry(self, fd, name):
        if self.symlink and fd == 1 and name == '123':
            raise OSError('not a directory')
        try:
            return self.entries[fd][name]
        except KeyError:
            raise FileNotFoundError(name)

    def mkdir(self, name, mode, dir_fd):
        self.entries[dir_fd][name] = (7, 90)

    def rename(self, source_fd, source, target_fd, target):
        if target in self.entries[target_fd]:
            raise FileExistsError(target)
        self.entries[target_fd][target] = self.entries[source_fd].pop(source)
        if self.on_rename:
            self.on_rename()

    def rmdir(self, name, dir_fd):
        self.removed.append((dir_fd, name))
        del self.entries[dir_fd][name]

    def open_directory(self, fd, name, dev, ino):
        if self.entries[fd].get(name) != (dev, ino):
            return None
        return 2 if fd == 1 else 3

    def remove_tree(self, fd):
        self.cleaned.append(fd)
        return True


class ModUpdateFakePosixTests(SimpleTestCase):
    def setUp(self):
        from contextlib import ExitStack
        from unittest.mock import patch
        from main import mod_update_files as m
        self.ops = FakeBackupOperations()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(m.sys, 'platform', 'linux'))
        stack.enter_context(patch.object(m, '_open_root', return_value=[1]))
        stack.enter_context(patch.object(m, '_entry_directory', side_effect=self.ops.entry))
        stack.enter_context(patch.object(m.secure, '_directory_path_identity', return_value=(7, 2)))
        stack.enter_context(patch.object(m.secure, '_open_posix_directory', side_effect=self.ops.open_directory))
        stack.enter_context(patch.object(m.secure, '_private_posix_quarantine_is_safe', return_value=True))
        stack.enter_context(patch.object(m.secure, '_renameat2_noreplace', side_effect=self.ops.rename))
        stack.enter_context(patch.object(m, '_remove_tree', side_effect=lambda fd, callback: self.ops.remove_tree(fd)))
        stack.enter_context(patch.object(m.secure, '_posix_identity_at', side_effect=lambda fd, name: self.ops.entries[fd].get(name)))
        stack.enter_context(patch.object(m.secure, '_close_posix_descriptors'))
        stack.enter_context(patch.object(m.os, 'mkdir', side_effect=self.ops.mkdir))
        stack.enter_context(patch.object(m.os, 'rmdir', side_effect=self.ops.rmdir))
        stack.enter_context(patch.object(m.os, 'fstat', return_value=object()))
        stack.enter_context(patch.object(m.os, 'close'))
        stack.enter_context(patch.object(m.os, 'stat', side_effect=lambda name, dir_fd, follow_symlinks: self.ops.entry(dir_fd, name)))

    def prepare(self):
        return prepare_backup('unused', '123', 'job', 'item', lambda: None, expected_root_identity=(7, 2))

    def test_successful_restore_and_discard(self):
        backup = self.prepare()
        self.assertNotIn('123', self.ops.entries[1])
        backup.restore()
        self.assertEqual(self.ops.entries[1]['123'], (7, 11))
        backup = self.prepare()
        self.ops.entries[1]['123'] = (7, 12)
        backup.discard()
        self.assertEqual(self.ops.entries[1]['123'], (7, 12))
        self.assertEqual(self.ops.cleaned, [3])

    def test_preclaim_replacement_retains_evidence_without_cleanup(self):
        def swap():
            self.ops.entries[2]['payload'] = (7, 99)
        self.ops.on_rename = swap
        with self.assertRaises(BackupUncertainError):
            self.prepare()
        self.assertEqual(self.ops.entries[2]['payload'], (7, 99))
        self.assertEqual(self.ops.cleaned, [])

    def test_source_recreated_during_rename_is_uncertain(self):
        self.ops.on_rename = lambda: self.ops.entries[1].__setitem__('123', (7, 99))
        with self.assertRaises(BackupUncertainError):
            self.prepare()
        self.assertEqual(self.ops.entries[2]['payload'], (7, 11))
        self.assertEqual(self.ops.entries[1]['123'], (7, 99))

    def test_symlink_rejected_before_move(self):
        self.ops.symlink = True
        with self.assertRaises(OSError):
            self.prepare()
        self.assertEqual(self.ops.entries[1]['123'], (7, 11))
        self.assertEqual(self.ops.entries[2], {})

    def test_restore_occupied_and_discard_missing_preserve_backup(self):
        backup = self.prepare()
        self.ops.entries[1]['123'] = (7, 12)
        with self.assertRaises(BackupUncertainError):
            backup.restore()
        del self.ops.entries[1]['123']
        with self.assertRaises(BackupUncertainError):
            backup.discard()
        self.assertEqual(self.ops.entries[2]['payload'], (7, 11))
        self.assertEqual(self.ops.cleaned, [])


    def test_substituted_symlink_after_move_retains_evidence(self):
        def swap():
            self.ops.entries[2]['payload'] = (7, 99)
            self.ops.symlink = True
        self.ops.on_rename = swap
        with self.assertRaises(BackupUncertainError):
            self.prepare()
        self.assertEqual(self.ops.entries[2]['payload'], (7, 99))
        self.assertEqual(self.ops.cleaned, [])

    def test_partial_cleanup_preserves_private_directory(self):
        from unittest.mock import patch
        backup = self.prepare()
        self.ops.entries[1]['123'] = (7, 12)
        with patch('main.mod_update_files._remove_tree', side_effect=OSError('failure')):
            with self.assertRaises(BackupUncertainError):
                backup.discard()
        self.assertEqual(self.ops.entries[2]['payload'], (7, 11))
        self.assertIn(self.ops.backup_name, self.ops.entries[1])

    def test_replaced_admitted_root_is_rejected(self):
        from unittest.mock import patch
        with patch('main.mod_update_files.secure._directory_path_identity', return_value=(7, 99)):
            with self.assertRaises(BackupUncertainError):
                self.prepare()
        self.assertEqual(self.ops.entries[1]['123'], (7, 11))
