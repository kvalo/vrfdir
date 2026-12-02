# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

import errno
import json
import os
import signal
import stat
import sys

import pytest

SHA256_A = 'ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb'
MD5_A = '0cc175b9c0f1b6a831c399e269772661'


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / '.vrfdir').mkdir()

    return tmp_path


def entry(checksum='sha256:' + SHA256_A, size=1):
    return {'checksum': checksum, 'size': size}


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def test_new_repository_has_no_backup(vrfdir, workdir):
    vrfdir.VrfdirRepo().write()

    assert (workdir / vrfdir.VRFDIR_MANIFEST_PATH).exists()
    assert not (workdir / vrfdir.VRFDIR_BACKUP_PATH).exists()


def test_backup_is_the_previous_file(vrfdir, workdir):
    vrfdir.VrfdirRepo().write()
    before = read(vrfdir.VRFDIR_MANIFEST_PATH)

    repo = vrfdir.VrfdirRepo.open()
    repo.files['a'] = entry()
    repo.write()

    assert read(vrfdir.VRFDIR_BACKUP_PATH) == before
    assert read(vrfdir.VRFDIR_MANIFEST_PATH) != before


def test_unchanged_repository_keeps_the_backup(vrfdir, workdir):
    vrfdir.VrfdirRepo().write()
    repo = vrfdir.VrfdirRepo.open()
    repo.files['a'] = entry()
    repo.write()
    backup = read(vrfdir.VRFDIR_BACKUP_PATH)

    vrfdir.VrfdirRepo.open().write()

    assert read(vrfdir.VRFDIR_BACKUP_PATH) == backup


# The time of the last change is the one of the save which changed the
# content, a save which changes nothing keeps it.
def test_modified_is_the_time_of_the_last_change(vrfdir, workdir,
                                                 monkeypatch):
    def modified():
        return json.loads(read(vrfdir.VRFDIR_MANIFEST_PATH))['modified']

    vrfdir.VrfdirRepo().write()
    assert modified() == {'time': '2026-01-01T00:00:00Z', 'writer': 'test'}
    first = read(vrfdir.VRFDIR_MANIFEST_PATH)

    monkeypatch.setenv('VRFDIR_TEST_NOW', str(1767225600 + 3600))
    monkeypatch.setenv('VRFDIR_TEST_WRITER', 'other')
    vrfdir.VrfdirRepo.open().write()
    assert read(vrfdir.VRFDIR_MANIFEST_PATH) == first
    assert not os.path.exists(vrfdir.VRFDIR_BACKUP_PATH)

    repo = vrfdir.VrfdirRepo.open()
    repo.files['a'] = entry()
    repo.write()
    assert modified() == {'time': '2026-01-01T01:00:00Z', 'writer': 'other'}
    assert read(vrfdir.VRFDIR_BACKUP_PATH) == first


# A new repository which has the times of init keeps them.
def test_new_repository_keeps_its_times(vrfdir, workdir):
    repo = vrfdir.VrfdirRepo()
    repo.created = {'time': '2025-12-31T23:59:59Z', 'writer': '0.3.0',
                    'version': 4}
    repo.modified = {'time': '2025-12-31T23:59:59Z', 'writer': '0.3.0'}
    repo.write()

    j = json.loads(read(vrfdir.VRFDIR_MANIFEST_PATH))
    assert j['created'] == repo.created
    assert j['modified'] == repo.modified


def test_second_write_backs_up_the_first(vrfdir, workdir):
    vrfdir.VrfdirRepo().write()
    repo = vrfdir.VrfdirRepo.open()
    repo.files['a'] = entry()
    repo.write()
    first = read(vrfdir.VRFDIR_MANIFEST_PATH)

    repo.files['b'] = entry()
    repo.write()

    assert read(vrfdir.VRFDIR_BACKUP_PATH) == first


def test_legacy_backup_is_a_manifest(vrfdir, workdir):
    legacy = '[{"version": 0, "files": {"a": {"md5sum": "%s", ' \
        '"size": 1}}}]\n' % MD5_A
    with open(vrfdir.VRFDIR_LEGACY_PATH, 'w', encoding='utf-8') as f:
        f.write(legacy)

    repo = vrfdir.VrfdirRepo.open()
    repo.files['b'] = entry()
    repo.write()

    assert not (workdir / vrfdir.VRFDIR_LEGACY_PATH).exists()
    assert not (workdir / (vrfdir.VRFDIR_LEGACY_PATH + '.bak')).exists()

    # the old file converted, it has no times
    backup = vrfdir.VrfdirRepo(read(vrfdir.VRFDIR_BACKUP_PATH))
    assert backup.version == vrfdir.MANIFEST_VERSION
    assert backup.files == {'a': entry('md5:' + MD5_A)}
    assert backup.created is None
    assert backup.modified is None

    j = json.loads(read(vrfdir.VRFDIR_MANIFEST_PATH))
    assert j['files'] == {'a': entry('md5:' + MD5_A), 'b': entry()}
    assert j['created'] is None
    assert j['modified'] == {'time': '2026-01-01T00:00:00Z',
                             'writer': 'test'}


def test_no_temporary_files_are_left(vrfdir, workdir):
    vrfdir.VrfdirRepo().write()
    repo = vrfdir.VrfdirRepo.open()
    repo.files['a'] = entry()
    repo.write()

    assert sorted(p.name for p in (workdir / '.vrfdir').iterdir()) == \
        ['manifest.json', 'manifest.json.bak']


# os.pwrite() is not on Windows
@pytest.mark.skipif(sys.platform == 'win32', reason='needs os.pwrite()')
def test_write_which_does_not_read_back_keeps_the_old_file(
        vrfdir, workdir, monkeypatch):
    vrfdir.VrfdirRepo().write()
    before = read(vrfdir.VRFDIR_MANIFEST_PATH)
    repo = vrfdir.VrfdirRepo.open()
    repo.files['a'] = entry()

    real_fsync = vrfdir.os.fsync

    # the file changes after it was written
    def corrupt(fd):
        vrfdir.os.pwrite(fd, b'X', 0)
        real_fsync(fd)

    monkeypatch.setattr(vrfdir.os, 'fsync', corrupt)

    with pytest.raises(vrfdir.SaveError):
        repo.write()

    assert read(vrfdir.VRFDIR_MANIFEST_PATH) == before
    assert sorted(p.name for p in (workdir / '.vrfdir').iterdir()) == \
        ['manifest.json']


def test_write_with_a_wrong_checksum_keeps_the_old_file(
        vrfdir, workdir, monkeypatch):
    vrfdir.VrfdirRepo().write()
    before = read(vrfdir.VRFDIR_MANIFEST_PATH)
    repo = vrfdir.VrfdirRepo.open()
    repo.files['a'] = entry()

    # The file is written as it was meant to be, but the checksum in
    # it is not the one of the content, like with a bug in dump_json().
    real_dump = vrfdir.VrfdirRepo.dump_json

    def wrong_dump(self):
        buf = real_dump(self)
        right = self.checksum
        self.checksum = right[:-1] + ('0' if right[-1] != '0' else '1')
        return buf.replace(right, self.checksum, 1)

    monkeypatch.setattr(vrfdir.VrfdirRepo, 'dump_json', wrong_dump)

    with pytest.raises(vrfdir.SaveError):
        repo.write()

    assert read(vrfdir.VRFDIR_MANIFEST_PATH) == before
    assert not (workdir / vrfdir.VRFDIR_MANIFEST_TMP_PATH).exists()


def directory_fsyncs(vrfdir, monkeypatch, error=None):
    real_fsync = vrfdir.os.fsync
    calls = []

    def fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            calls.append(os.fstat(fd).st_ino)
            if error is not None:
                raise OSError(error, os.strerror(error))
        real_fsync(fd)

    monkeypatch.setattr(vrfdir.os, 'fsync', fsync)

    return calls


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX directories')
def test_write_flushes_the_directory(vrfdir, workdir, monkeypatch):
    calls = directory_fsyncs(vrfdir, monkeypatch)

    vrfdir.VrfdirRepo().write()

    assert calls == [os.stat('.vrfdir').st_ino]


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX directories')
def test_directory_which_cannot_be_flushed_is_ignored(vrfdir, workdir,
                                                      monkeypatch):
    calls = directory_fsyncs(vrfdir, monkeypatch, errno.EINVAL)

    vrfdir.VrfdirRepo().write()

    assert len(calls) == 1
    assert (workdir / vrfdir.VRFDIR_MANIFEST_PATH).exists()


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX directories')
def test_directory_flush_error_says_the_file_is_saved(vrfdir, workdir,
                                                      monkeypatch):
    directory_fsyncs(vrfdir, monkeypatch, errno.EIO)

    with pytest.raises(vrfdir.VrfdirError, match='is saved in'):
        vrfdir.VrfdirRepo().write()

    assert vrfdir.VrfdirRepo.open().files == {}


# Three saves: the backup has the first, manifest.json the second and
# the repository has the third to save. The rename of dst fails.
def third_save(vrfdir, monkeypatch, dst):
    vrfdir.VrfdirRepo().write()
    repo = vrfdir.VrfdirRepo.open()
    repo.files['a'] = entry()
    repo.write()
    first = read(vrfdir.VRFDIR_BACKUP_PATH)
    second = read(vrfdir.VRFDIR_MANIFEST_PATH)

    real_replace = vrfdir.os.replace

    # not PermissionError, which is tried again on Windows
    def replace(src, target):
        if target == dst:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        real_replace(src, target)

    monkeypatch.setattr(vrfdir.os, 'replace', replace)
    repo.files['b'] = entry()

    return (repo, first, second)


def test_manifest_which_cannot_be_replaced_keeps_the_backup(
        vrfdir, workdir, monkeypatch):
    (repo, first, second) = third_save(vrfdir, monkeypatch,
                                       vrfdir.VRFDIR_MANIFEST_PATH)

    with pytest.raises(vrfdir.SaveError, match='cannot save the '
                       r'repository \.vrfdir/manifest\.json: '):
        repo.write()

    # nothing changed, the backup is not a copy of manifest.json
    assert read(vrfdir.VRFDIR_MANIFEST_PATH) == second
    assert read(vrfdir.VRFDIR_BACKUP_PATH) == first
    assert sorted(p.name for p in (workdir / '.vrfdir').iterdir()) == \
        ['manifest.json', 'manifest.json.bak']


def test_backup_which_cannot_be_replaced_is_told(vrfdir, workdir,
                                                 monkeypatch):
    (repo, first, second) = third_save(vrfdir, monkeypatch,
                                       vrfdir.VRFDIR_BACKUP_PATH)

    with pytest.raises(vrfdir.VrfdirError) as e:
        repo.write()

    # not SaveError, the repository is saved
    assert type(e.value) is vrfdir.VrfdirError
    assert str(e.value).startswith(
        'the repository is saved in .vrfdir/manifest.json but cannot save '
        'its backup .vrfdir/manifest.json.bak: ')

    assert vrfdir.VrfdirRepo.open().files == {'a': entry(), 'b': entry()}
    assert read(vrfdir.VRFDIR_BACKUP_PATH) == first
    assert sorted(p.name for p in (workdir / '.vrfdir').iterdir()) == \
        ['manifest.json', 'manifest.json.bak']


# Ctrl-C while saving: the save is finished and then the command ends
# as interrupted. The handler of SIGINT is the same afterwards.
def test_sigint_while_saving_finishes_the_save(vrfdir, workdir,
                                               monkeypatch):
    replace = os.replace
    before = signal.getsignal(signal.SIGINT)

    def interrupted_replace(*args):
        signal.raise_signal(signal.SIGINT)
        return replace(*args)

    monkeypatch.setattr(vrfdir.os, 'replace', interrupted_replace)

    with pytest.raises(vrfdir.Interrupted):
        vrfdir.VrfdirRepo().write()

    assert (workdir / vrfdir.VRFDIR_MANIFEST_PATH).exists()
    assert not (workdir / vrfdir.VRFDIR_MANIFEST_TMP_PATH).exists()
    assert signal.getsignal(signal.SIGINT) is before


# A save which fails is told, not the interrupt.
def test_sigint_while_a_failed_save_tells_the_failure(
        vrfdir, workdir, monkeypatch):
    def failed_replace(*args):
        signal.raise_signal(signal.SIGINT)
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    monkeypatch.setattr(vrfdir.os, 'replace', failed_replace)

    with pytest.raises(vrfdir.SaveError):
        vrfdir.VrfdirRepo().write()


# A SIGINT which was ignored when vrfdir was started stays ignored.
def test_ignored_sigint_stays_ignored(vrfdir, workdir, monkeypatch):
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)

    try:
        with vrfdir.DeferredSigint():
            assert signal.getsignal(signal.SIGINT) is signal.SIG_IGN
            signal.raise_signal(signal.SIGINT)

        assert signal.getsignal(signal.SIGINT) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGINT, previous)


# Ctrl-C and then the backup cannot be replaced: the repository is
# saved, the error is told and the command still ends as interrupted,
# so that a shell stops its script.
def test_sigint_and_a_failed_backup_is_interrupted(vrfdir, workdir,
                                                   monkeypatch, caplog):
    (repo, first, second) = third_save(vrfdir, monkeypatch,
                                       vrfdir.VRFDIR_BACKUP_PATH)
    replace = vrfdir.os.replace

    def interrupted_replace(src, dst):
        signal.raise_signal(signal.SIGINT)
        return replace(src, dst)

    monkeypatch.setattr(vrfdir.os, 'replace', interrupted_replace)

    with pytest.raises(vrfdir.Interrupted):
        vrfdir.write_repo(repo, 'the added files were not saved')

    assert vrfdir.VrfdirRepo.open().files == {'a': entry(), 'b': entry()}
    messages = [r.getMessage() for r in caplog.records]
    assert messages[0].startswith(
        'the repository is saved in .vrfdir/manifest.json but cannot save '
        'its backup .vrfdir/manifest.json.bak: ')
    assert messages[1:] == ['interrupted']


# The same when nothing could be saved, with the note of the command.
def test_sigint_and_a_failed_save_is_interrupted(vrfdir, workdir,
                                                 monkeypatch, caplog):
    (repo, first, second) = third_save(vrfdir, monkeypatch,
                                       vrfdir.VRFDIR_MANIFEST_PATH)
    replace = vrfdir.os.replace

    def interrupted_replace(src, dst):
        signal.raise_signal(signal.SIGINT)
        return replace(src, dst)

    monkeypatch.setattr(vrfdir.os, 'replace', interrupted_replace)

    with pytest.raises(vrfdir.Interrupted):
        vrfdir.write_repo(repo, 'the added files were not saved')

    assert read(vrfdir.VRFDIR_MANIFEST_PATH) == second
    messages = [r.getMessage() for r in caplog.records]
    assert messages[0].endswith(', the added files were not saved')
    assert messages[1:] == ['interrupted']


# Without Ctrl-C a failed save is an error, exit code 3.
def test_failed_save_without_sigint_is_an_error(vrfdir, workdir,
                                                monkeypatch):
    (repo, first, second) = third_save(vrfdir, monkeypatch,
                                       vrfdir.VRFDIR_MANIFEST_PATH)

    with pytest.raises(SystemExit) as e:
        vrfdir.write_repo(repo)

    assert e.value.code == vrfdir.EXIT_ERROR


@pytest.mark.skipif(sys.platform != 'darwin', reason='F_FULLFSYNC of macOS')
def test_flush_to_disk_uses_full_fsync(vrfdir, tmp_path, monkeypatch):
    import fcntl

    real_fcntl = fcntl.fcntl
    commands = []

    def counted(fd, command, *args):
        commands.append(command)
        return real_fcntl(fd, command, *args)

    monkeypatch.setattr(fcntl, 'fcntl', counted)

    with open(tmp_path / 'file', 'w') as f:
        vrfdir.flush_to_disk(f.fileno())

    assert commands == [fcntl.F_FULLFSYNC]


# a filesystem which cannot do it has had the fsync(), other errors are
# errors of the disk
@pytest.mark.skipif(sys.platform != 'darwin', reason='F_FULLFSYNC of macOS')
@pytest.mark.parametrize('error, raised', [
    (errno.ENOTSUP, False),
    (errno.EINVAL, False),
    (errno.EIO, True),
])
def test_flush_to_disk_full_fsync_errors(vrfdir, tmp_path, monkeypatch,
                                         error, raised):
    import fcntl

    def failing(*args):
        raise OSError(error, os.strerror(error))

    monkeypatch.setattr(fcntl, 'fcntl', failing)

    with open(tmp_path / 'file', 'w') as f:
        if raised:
            with pytest.raises(OSError):
                vrfdir.flush_to_disk(f.fileno())
        else:
            vrfdir.flush_to_disk(f.fileno())


def test_flush_to_disk_fsyncs(vrfdir, tmp_path, monkeypatch):
    fsync = os.fsync
    calls = []

    def counted(fd):
        calls.append(fd)
        return fsync(fd)

    monkeypatch.setattr(vrfdir.os, 'fsync', counted)

    with open(tmp_path / 'file', 'w') as f:
        vrfdir.flush_to_disk(f.fileno())
        fd = f.fileno()

    assert calls == [fd]
