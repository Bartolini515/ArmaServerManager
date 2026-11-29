"""Fail-closed, same-filesystem backups for shared Workshop updates.

A running job and item must be durable before calling prepare_backup. The
private directory name contains those identifiers so interrupted work remains
operator-visible. POSIX trust assumptions match GhostFolder's cleanup code.
"""
from __future__ import annotations

import os
import re
import stat
import sys
from dataclasses import dataclass
from typing import Callable

from .workaround import ghost_folder as secure


class BackupUncertainError(OSError):
    """Filesystem evidence requires offline inspection before further work."""


def _component(value: object) -> str:
    value = str(value)
    if not re.fullmatch(r'[A-Za-z0-9-]+', value, flags=re.ASCII):
        raise ValueError('Invalid backup identifier')
    return value


def _open_root(root: str, identity: tuple[int, int]) -> list[int]:
    handles = secure._open_posix_parent_chain(root, *identity)
    if not handles:
        raise BackupUncertainError('Cannot verify the mod root')
    return handles


def _entry_directory(parent: int, name: str) -> tuple[int, int]:
    metadata = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISDIR(metadata.st_mode):
        raise OSError('Expected a direct regular directory')
    return metadata.st_dev, metadata.st_ino


def _remove_tree(directory_fd: int, assert_owned: Callable[[], None]) -> None:
    """Remove entries relative to pinned handles, checking ownership per write."""
    parent_device = os.fstat(directory_fd).st_dev
    with os.scandir(directory_fd) as entries:
        for entry in entries:
            metadata = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(metadata.st_mode):
                if metadata.st_dev != parent_device:
                    raise BackupUncertainError('Nested filesystem in backup')
                child = secure._open_posix_directory(
                    directory_fd, entry.name, metadata.st_dev, metadata.st_ino
                )
                if child is None:
                    raise BackupUncertainError('Backup child identity changed')
                try:
                    _remove_tree(child, assert_owned)
                finally:
                    os.close(child)
                if _entry_directory(directory_fd, entry.name) != (metadata.st_dev, metadata.st_ino):
                    raise BackupUncertainError('Backup child identity changed')
                assert_owned()
                os.rmdir(entry.name, dir_fd=directory_fd)
            else:
                assert_owned()
                os.unlink(entry.name, dir_fd=directory_fd)


@dataclass
class ModBackup:
    root: str
    mod_id: str
    backup_name: str
    root_identity: tuple[int, int]
    backup_identity: tuple[int, int]
    mod_identity: tuple[int, int]
    assert_owned: Callable[[], None]

    @property
    def backup_path(self) -> str:
        return os.path.join(self.root, self.backup_name)

    def _open(self):
        handles = _open_root(self.root, self.root_identity)
        try:
            root_fd = handles[-1]
            backup_fd = secure._open_posix_directory(root_fd, self.backup_name, *self.backup_identity)
            if backup_fd is None:
                raise BackupUncertainError('Cannot verify the private backup directory')
            metadata = os.fstat(backup_fd)
            if not secure._private_posix_quarantine_is_safe(backup_fd, metadata, self.root_identity[0]):
                os.close(backup_fd)
                raise BackupUncertainError('Private backup directory is no longer safe')
            return handles, backup_fd
        except BaseException:
            secure._close_posix_descriptors(handles)
            raise

    def restore(self) -> None:
        handles, backup_fd = self._open()
        try:
            root_fd = handles[-1]
            if _entry_directory(backup_fd, 'payload') != self.mod_identity:
                raise BackupUncertainError('Backup identity changed')
            self.assert_owned()
            try:
                secure._renameat2_noreplace(backup_fd, 'payload', root_fd, self.mod_id)
            except OSError as exc:
                raise BackupUncertainError('Cannot safely restore the backup') from exc
            if _entry_directory(root_fd, self.mod_id) != self.mod_identity:
                raise BackupUncertainError('Restored directory identity changed')
            self.assert_owned()
            if secure._posix_identity_at(root_fd, self.backup_name) != self.backup_identity:
                raise BackupUncertainError('Backup directory identity changed')
            os.rmdir(self.backup_name, dir_fd=root_fd)
        except BackupUncertainError:
            raise
        except Exception as exc:
            raise BackupUncertainError('Backup restoration is incomplete') from exc
        finally:
            os.close(backup_fd)
            secure._close_posix_descriptors(handles)

    def discard(self) -> None:
        handles, backup_fd = self._open()
        payload_fd = None
        try:
            root_fd = handles[-1]
            new_identity = _entry_directory(root_fd, self.mod_id)
            if new_identity[0] != self.root_identity[0]:
                raise BackupUncertainError('Published mod is on a different filesystem')
            payload_fd = secure._open_posix_directory(backup_fd, 'payload', *self.mod_identity)
            if payload_fd is None:
                raise BackupUncertainError('Backup identity changed')
            self.assert_owned()
            _remove_tree(payload_fd, self.assert_owned)
            if _entry_directory(root_fd, self.mod_id) != new_identity:
                raise BackupUncertainError('Published mod identity changed')
            if _entry_directory(backup_fd, 'payload') != self.mod_identity:
                raise BackupUncertainError('Backup identity changed')
            self.assert_owned()
            os.rmdir('payload', dir_fd=backup_fd)
            if secure._posix_identity_at(root_fd, self.backup_name) != self.backup_identity:
                raise BackupUncertainError('Backup directory identity changed')
            self.assert_owned()
            os.rmdir(self.backup_name, dir_fd=root_fd)
        except BackupUncertainError:
            raise
        except Exception as exc:
            raise BackupUncertainError('Backup cleanup is incomplete') from exc
        finally:
            if payload_fd is not None:
                os.close(payload_fd)
            os.close(backup_fd)
            secure._close_posix_descriptors(handles)


def prepare_backup(root: str, mod_id: str, job_id: object, item_id: object,
                   assert_owned: Callable[[], None], *,
                   expected_root_identity: tuple[int, int]) -> ModBackup:
    mod_id = str(mod_id)
    if not re.fullmatch(r'[0-9]+', mod_id, flags=re.ASCII):
        raise ValueError('Invalid Workshop ID')
    backup_name = f'.asm-mod-update-{_component(job_id)}-{_component(item_id)}'
    if not sys.platform.startswith('linux'):
        raise BackupUncertainError('Secure mod update backups are unavailable on this platform')
    root = os.path.abspath(os.fspath(root))
    identity = secure._directory_path_identity(root)
    if identity is None or identity != expected_root_identity:
        raise BackupUncertainError('Mod root identity changed')
    handles = _open_root(root, identity)
    backup_fd = None
    created = False
    try:
        root_fd = handles[-1]
        mod_identity = _entry_directory(root_fd, mod_id)
        if mod_identity[0] != identity[0]:
            raise OSError('Mod directory is on a different filesystem')
        assert_owned()
        os.mkdir(backup_name, mode=0o700, dir_fd=root_fd)
        created = True
        backup_identity = _entry_directory(root_fd, backup_name)
        backup_fd = secure._open_posix_directory(root_fd, backup_name, *backup_identity)
        if backup_fd is None or not secure._private_posix_quarantine_is_safe(
            backup_fd, os.fstat(backup_fd), identity[0]
        ):
            raise BackupUncertainError('Cannot establish a private backup directory')
        assert_owned()
        secure._renameat2_noreplace(root_fd, mod_id, backup_fd, 'payload')
        if _entry_directory(backup_fd, 'payload') != mod_identity:
            raise BackupUncertainError('Moved mod identity changed')
        try:
            os.stat(mod_id, dir_fd=root_fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise BackupUncertainError('Mod path was recreated during backup')
        return ModBackup(root, mod_id, backup_name, identity, backup_identity, mod_identity, assert_owned)
    except Exception as exc:
        if created:
            raise BackupUncertainError('Backup preparation requires inspection') from exc
        raise
    finally:
        if backup_fd is not None:
            os.close(backup_fd)
        secure._close_posix_descriptors(handles)
