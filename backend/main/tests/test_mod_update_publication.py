from types import SimpleNamespace
from unittest.mock import patch
import stat

from django.test import SimpleTestCase

from main.mod_update_files import BackupUncertainError
from main.workaround.ghost_folder import _publish_pinned_update


class PinnedPublicationTests(SimpleTestCase):
    def call_publish(self, roots, *, rename_error=None, result_identity=(7, 11)):
        with (
            patch('main.workaround.ghost_folder.os.stat', return_value=SimpleNamespace(
                st_mode=stat.S_IFDIR | 0o700, st_dev=7, st_ino=11)),
            patch('main.workaround.ghost_folder._open_posix_parent_chain', side_effect=roots),
            patch('main.workaround.ghost_folder._close_posix_descriptors'),
            patch('main.workaround.ghost_folder._renameat2_noreplace', side_effect=rename_error) as rename,
            patch('main.workaround.ghost_folder._posix_identity_at', return_value=result_identity),
        ):
            _publish_pinned_update('root', 1, 2, '123', (7, 3), lambda: None)
            return rename.call_args

    def test_publishes_relative_to_pinned_handles(self):
        call = self.call_publish([[1], [1]])
        self.assertEqual(call.args, (2, 'payload', 1, '123'))

    def test_replaced_root_before_publication_does_not_rename(self):
        with patch('main.workaround.ghost_folder._renameat2_noreplace') as rename:
            with patch('main.workaround.ghost_folder.os.stat', return_value=SimpleNamespace(
                st_mode=stat.S_IFDIR | 0o700, st_dev=7, st_ino=11)):
                with patch('main.workaround.ghost_folder._open_posix_parent_chain', return_value=None):
                    with self.assertRaises(BackupUncertainError):
                        _publish_pinned_update('root', 1, 2, '123', (7, 3), lambda: None)
            rename.assert_not_called()

    def test_replaced_root_after_publication_is_uncertain(self):
        with self.assertRaises(BackupUncertainError):
            self.call_publish([[1], None])

    def test_competing_destination_is_never_replaced(self):
        with self.assertRaises(BackupUncertainError):
            self.call_publish([[1]], rename_error=FileExistsError())

    def test_swapped_published_identity_is_uncertain(self):
        with self.assertRaises(BackupUncertainError):
            self.call_publish([[1]], result_identity=(7, 99))
