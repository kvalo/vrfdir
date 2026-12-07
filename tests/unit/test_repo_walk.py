# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

import argparse
import io
import logging
import os
import socket
import sys

import pytest

MD5_A = 'md5:0cc175b9c0f1b6a831c399e269772661'
SHA256_A = 'sha256:' \
    'ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb'


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / '.vrfdir').mkdir()

    return tmp_path


# the modification time of the files of make_file(), in nanoseconds
MTIME = 1767225600 * 10 ** 9


def make_file(path, content='a'):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w') as f:
        f.write(content)

    os.utime(path, ns=(MTIME, MTIME))


# The entry of a file which add or refresh stored, with the time of
# conftest.fixed_clock().
def added(checksum, size):
    return {'checksum': checksum, 'size': size, 'mtime': MTIME,
            'added': '2026-01-01T00:00:00Z'}


def make_symlink(target, link):
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip('cannot create symbolic links here')


# A junction is the link to a directory of Windows, Python does not see
# it as a symbolic link.
def make_socket(path):
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(path)


def make_junction(target, link):
    import _winapi

    _winapi.CreateJunction(os.path.abspath(target), link)


def find(vrfdir, directory='.'):
    unreadable = []
    found = list(vrfdir.VrfdirRepo.find_files(directory, unreadable))

    return found, unreadable


def repo_with(vrfdir, **sizes):
    repo = vrfdir.VrfdirRepo()

    for name, size in sizes.items():
        repo.files[name] = {'checksum': MD5_A, 'size': size}

    repo.update_stats()

    return repo


def test_find_files(vrfdir, workdir):
    make_file('top')
    make_file('dir/a')
    make_file('dir/sub/b')
    make_file('empty-file', '')
    os.mkdir('empty-dir')

    found, unreadable = find(vrfdir)

    assert sorted(found) == ['dir/a', 'dir/sub/b', 'empty-file', 'top']
    assert unreadable == []


def test_find_files_in_a_directory(vrfdir, workdir):
    make_file('top')
    make_file('dir/a')
    make_file('dir/sub/b')

    found, unreadable = find(vrfdir, 'dir')

    assert sorted(found) == ['dir/a', 'dir/sub/b']
    assert unreadable == []


def test_find_files_lists_the_directories(vrfdir, workdir):
    make_file('top')
    make_file('dir/sub/b')
    make_file('.vrfdir/manifest.json')
    os.mkdir('empty-dir')

    unreadable = []
    directories = []
    found = list(vrfdir.VrfdirRepo.find_files('.', unreadable, directories))

    assert sorted(found) == ['dir/sub/b', 'top']
    # not the repository
    assert sorted(directories) == ['dir', 'dir/sub', 'empty-dir']
    assert unreadable == []


def test_find_files_skips_the_repository(vrfdir, workdir):
    make_file('.vrfdir/manifest.json')
    make_file('.vrfdir/other')
    make_file('x')

    found, unreadable = find(vrfdir)

    assert found == ['x']


def test_find_files_ignores_a_link_to_a_file(vrfdir, workdir):
    make_file('target')
    make_symlink('target', 'link')

    found, unreadable = find(vrfdir)

    assert found == ['target']
    assert unreadable == []


def test_find_files_does_not_follow_a_link_to_a_directory(vrfdir, workdir):
    make_file('dir/a')
    make_symlink('dir', 'dirlink')

    found, unreadable = find(vrfdir)

    assert found == ['dir/a']


def test_find_files_ignores_a_dangling_link(vrfdir, workdir):
    make_symlink('nothing', 'dangling')
    make_file('x')

    found, unreadable = find(vrfdir)

    assert found == ['x']
    assert unreadable == []


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows junctions')
def test_is_junction(vrfdir, workdir):
    os.mkdir('dir')
    make_junction('dir', 'junction')

    assert vrfdir.is_junction('junction')
    assert not vrfdir.is_junction('dir')
    assert not vrfdir.is_junction('missing')

    # also an entry of os.scandir()
    with os.scandir('.') as entries:
        by_name = {entry.name: entry for entry in entries}

    assert vrfdir.is_junction(by_name['junction'])
    assert not vrfdir.is_junction(by_name['dir'])


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows junctions')
def test_find_files_does_not_follow_a_junction(vrfdir, workdir):
    make_file('dir/a')
    make_junction('dir', 'junction')

    found, unreadable = find(vrfdir)

    assert found == ['dir/a']
    assert unreadable == []


@pytest.mark.skipif(not hasattr(os, 'mkfifo'), reason='no named pipes')
def test_find_files_ignores_a_named_pipe(vrfdir, workdir):
    os.mkfifo('pipe')
    make_file('x')

    found, unreadable = find(vrfdir)

    assert found == ['x']


@pytest.mark.skipif(not hasattr(socket, 'AF_UNIX'), reason='no sockets')
def test_find_files_ignores_a_socket(vrfdir, workdir):
    make_socket('sock')
    make_file('x')

    found, unreadable = find(vrfdir)

    assert found == ['x']
    assert unreadable == []


def test_find_files_missing_directory(vrfdir, workdir):
    found, unreadable = find(vrfdir, 'missing')

    assert found == []
    assert len(unreadable) == 1
    assert unreadable[0][0] == 'missing'
    assert unreadable[0][1].startswith(
        'cannot read the directory missing: ')


def test_walk_repository_classifies_the_files(vrfdir, workdir):
    make_file('ok', 'a')
    make_file('size', 'abc')
    make_file('unknown')
    os.mkdir('conflict')
    repo = repo_with(vrfdir, ok=1, size=1, conflict=1, deleted=1)

    (ok, different, conflicted, deleted, unknown,
     unreadable) = repo.walk_repository('.')

    # with the modification time, which upgrade stores
    assert ok == {'ok': MTIME}
    assert different == ['size']
    assert conflicted == ['conflict']
    assert deleted == ['deleted']
    assert unknown == ['unknown']
    assert unreadable == []


def test_walk_repository_a_link_is_a_conflict(vrfdir, workdir):
    make_file('target', 'a')
    make_symlink('target', 'link')
    make_symlink('nothing', 'dangling')
    repo = repo_with(vrfdir, target=1, link=1, dangling=1)

    (ok, different, conflicted, deleted, unknown,
     unreadable) = repo.walk_repository('.')

    assert ok == {'target': MTIME}
    assert sorted(conflicted) == ['dangling', 'link']
    assert deleted == []
    assert unknown == []


@pytest.mark.skipif(not hasattr(os, 'mkfifo') or
                    not hasattr(socket, 'AF_UNIX'),
                    reason='no named pipes or sockets')
def test_walk_repository_a_special_file_is_a_conflict(vrfdir, workdir):
    # if the walk opened the named pipe, it would block here
    os.mkfifo('pipe')
    make_socket('sock')
    repo = repo_with(vrfdir, pipe=1, sock=1)

    (ok, different, conflicted, deleted, unknown,
     unreadable) = repo.walk_repository('.')

    assert sorted(conflicted) == ['pipe', 'sock']
    assert ok == {}
    assert different == deleted == unknown == unreadable == []


def test_walk_repository_does_not_read_the_content(vrfdir, workdir):
    # the same size and another content is not seen, check does that
    make_file('x', 'b')
    repo = repo_with(vrfdir, x=1)

    assert repo.walk_repository('.')[0] == {'x': MTIME}


def test_walk_repository_foreign_entries_are_deleted(vrfdir, workdir):
    repo = vrfdir.VrfdirRepo()
    repo.foreign['a:b'] = {'checksum': MD5_A, 'size': 1}
    repo.foreign['x\udcffy'] = {'checksum': MD5_A, 'size': 1}

    deleted = repo.walk_repository('.')[3]

    assert deleted == ['a:b', 'x\\xffy']


def test_verify_counts_the_differences(vrfdir, workdir):
    make_file('ok', 'a')
    make_file('size', 'abc')
    make_file('unknown')
    os.mkdir('conflict')
    repo = repo_with(vrfdir, ok=1, size=1, conflict=1, deleted=1)

    changes, unreadable = repo.verify()

    # not the unknown file
    assert changes == {'size': 'size', 'conflict': 'type',
                       'deleted': 'deleted'}
    assert unreadable == []


TOLERANCE = 2 * 10 ** 9


@pytest.mark.parametrize('stored, mtime, changed', [
    (MTIME, MTIME, False),
    (MTIME, MTIME + TOLERANCE, False),
    (MTIME, MTIME - TOLERANCE, False),
    (MTIME, MTIME + TOLERANCE + 1, True),
    (MTIME, MTIME - TOLERANCE - 1, True),
    (-1, 1, False),
    (-TOLERANCE, TOLERANCE + 1, True),
    # an entry of an older version has no time
    (None, MTIME, False),
    (None, 0, False),
])
def test_mtime_changed(vrfdir, stored, mtime, changed):
    entry = {'checksum': MD5_A, 'size': 1}
    if stored is not None:
        entry['mtime'] = stored

    assert vrfdir.MTIME_TOLERANCE_NS == TOLERANCE
    assert vrfdir.mtime_changed(entry, mtime) is changed


# A file with the same size and a new modification time is M with the
# change time, an entry without the time never is.
def test_verify_finds_a_new_modification_time(vrfdir, workdir):
    for name in ('same', 'near', 'touched', 'old', 'grown'):
        make_file(name, 'a')
    make_file('grown', 'ab')
    os.utime('near', ns=(MTIME, MTIME + TOLERANCE))
    # NTFS has the time in units of 100 ns
    os.utime('touched', ns=(MTIME, MTIME + TOLERANCE + 100))
    os.utime('old', ns=(MTIME, MTIME + 10 ** 12))
    os.utime('grown', ns=(MTIME, MTIME + 10 ** 12))
    repo = vrfdir.VrfdirRepo()
    for name in ('same', 'near', 'touched', 'grown'):
        repo.files[name] = added(SHA256_A, 1)
    repo.files['old'] = {'checksum': SHA256_A, 'size': 1}

    ok = repo.walk_repository('.')[0]
    assert sorted(ok) == ['near', 'old', 'same', 'touched']
    assert repo.touched(ok) == ['touched']

    # a new size is the change size, also when the time is new too
    changes, unreadable = repo.verify()
    assert changes == {'touched': 'time', 'grown': 'size'}
    assert unreadable == []


def test_changed_files_kinds(vrfdir):
    assert vrfdir.changed_files(['s'], ['c'], ['d'], ['t']) == \
        {'s': 'size', 'c': 'type', 'd': 'deleted', 't': 'time'}
    assert vrfdir.changed_files(['s'], [], []) == {'s': 'size'}


# the letters are the ones of git, only M has a change
@pytest.mark.parametrize('kind, letter, change', [
    ('size', 'M', 'size'),
    ('time', 'M', 'time'),
    ('deleted', 'D', None),
    ('type', 'T', None),
    ('unknown', '?', None),
    ('corrupt', 'C', None),
    ('badname', 'E', None),
])
def test_file_kinds(vrfdir, capsys, kind, letter, change):
    assert vrfdir.FILE_KINDS[kind] == (letter, change)

    vrfdir.TextOutput().file(kind, 'a')
    assert capsys.readouterr().out == '%s a\n' % letter


def test_check_finds_the_modified_files(vrfdir, workdir, capsys):
    make_file('good', 'a')
    make_file('bad', 'b')
    repo = repo_with(vrfdir, good=1, bad=1)
    progress = vrfdir.ProgressMeter('Checking', True)

    assert repo.check(progress) == (1, 0, 0, 0, 0)
    assert capsys.readouterr().out == 'C bad\n'


# in the order of the bytes of the names, not in the order of the
# entries
def test_check_reads_the_files_in_the_order_of_the_names(vrfdir, workdir,
                                                         capsys):
    for name in ('c', 'a', 'b'):
        make_file(name, 'b')

    repo = repo_with(vrfdir, c=1, a=1, b=1)
    progress = vrfdir.ProgressMeter('Checking', True)

    assert repo.check(progress) == (3, 0, 0, 0, 0)
    assert capsys.readouterr().out == 'C a\nC b\nC c\n'


# The size was compared before check() and the file grew after that.
# It is a difference, not corruption.
# A wrong checksum is corruption, also with a new time, but the files
# with a new time are counted as most likely edited.
def test_check_counts_the_edited_files(vrfdir, workdir, capsys):
    for name in ('corrupt', 'edited', 'touched', 'old'):
        make_file(name, 'b')
    make_file('touched', 'a')
    for name in ('edited', 'touched', 'old'):
        os.utime(name, ns=(MTIME, MTIME + 10 ** 12))
    repo = vrfdir.VrfdirRepo()
    for name in ('corrupt', 'edited', 'touched'):
        repo.files[name] = added(SHA256_A, 1)
    # an entry of an older version has no time
    repo.files['old'] = {'checksum': SHA256_A, 'size': 1}
    progress = vrfdir.ProgressMeter('Checking', True)

    assert repo.check(progress) == (3, 0, 0, 1, 0)
    assert capsys.readouterr().out == 'C corrupt\nC edited\nC old\n'


def test_check_tells_a_changed_size(vrfdir, workdir, capsys):
    make_file('good', 'a')
    make_file('grown', 'ab')
    repo = repo_with(vrfdir, good=1, grown=1)
    progress = vrfdir.ProgressMeter('Checking', True)

    assert repo.check(progress) == (0, 0, 1, 0, 0)
    assert capsys.readouterr().out == 'M grown\n'


def test_check_reports_what_it_cannot_read(vrfdir, workdir, capsys,
                                           caplog):
    # a directory where a file was added, it cannot be read as a file
    os.mkdir('dir')
    make_file('good', 'a')
    repo = repo_with(vrfdir, dir=1, good=1)
    progress = vrfdir.ProgressMeter('Checking', True)

    assert repo.check(progress) == (0, 1, 0, 0, 0)
    assert capsys.readouterr().out == ''
    assert [r.levelno for r in caplog.records] == [logging.ERROR]
    assert caplog.records[0].getMessage().startswith('cannot read dir: ')


def test_check_with_nothing_added(vrfdir, workdir, capsys):
    repo = vrfdir.VrfdirRepo()

    progress = vrfdir.ProgressMeter('Checking', True)

    assert repo.check(progress) == (0, 0, 0, 0, 0)
    assert capsys.readouterr().out == ''


def add(vrfdir, repo, *paths):
    progress = vrfdir.ProgressMeter('Adding', True)

    return repo.add_paths(list(paths), progress)


def test_add_paths_adds_files_and_directories(vrfdir, workdir):
    make_file('top', 'a')
    make_file('dir/a', 'abc')
    make_file('dir/sub/b', '')
    repo = vrfdir.VrfdirRepo()

    errors = add(vrfdir, repo, 'top', './dir/')

    assert errors == 0
    assert repo.files == {
        'top': added(SHA256_A, 1),
        'dir/a': added('sha256:ba7816bf8f01cfea414140de5dae2223b00361'
                       'a396177a9cb410ff61f20015ad', 3),
        'dir/sub/b': added('sha256:e3b0c44298fc1c149afbf4c8996fb924'
                           '27ae41e4649b934ca495991b7852b855', 0),
    }
    assert repo.get_stats()['Files'] == 3
    assert repo.get_stats()['Size'] == 4


def test_add_paths_adds_a_file_once(vrfdir, workdir):
    make_file('x', 'a')
    repo = vrfdir.VrfdirRepo()

    add(vrfdir, repo, 'x', './x', '.')

    assert list(repo.files) == ['x']
    assert repo.get_stats()['Files'] == 1


def test_add_paths_keeps_the_added_files(vrfdir, workdir):
    make_file('x', 'a')
    repo = repo_with(vrfdir, x=1)
    repo.files['x']['checksum'] = 'recorded'

    add(vrfdir, repo, 'x')

    assert repo.files['x']['checksum'] == 'recorded'


@pytest.mark.parametrize('path, reason', [
    ('link', 'cannot add link: it is a symbolic link'),
    ('dirlink', 'cannot add dirlink: it is a symbolic link'),
    ('dangling', 'cannot add dangling: it is a symbolic link'),
    ('dirlink/a', 'cannot add dirlink/a: dirlink is a symbolic link'),
    ('dir/sub/dirlink/a',
     'cannot add dir/sub/dirlink/a: dir/sub/dirlink is a symbolic link'),
])
def test_add_paths_refuses_a_link(vrfdir, workdir, path, reason):
    make_file('target', 'a')
    make_file('dir/a', 'a')
    os.mkdir('dir/sub')
    make_symlink('target', 'link')
    make_symlink('dir', 'dirlink')
    make_symlink('../../dir', 'dir/sub/dirlink')
    make_symlink('nothing', 'dangling')
    repo = vrfdir.VrfdirRepo()

    with pytest.raises(vrfdir.VrfdirError) as e:
        add(vrfdir, repo, 'target', path)

    assert str(e.value) == reason
    assert repo.files == {}


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows junctions')
@pytest.mark.parametrize('path, reason', [
    ('junction', 'cannot add junction: it is a junction'),
    ('junction/a', 'cannot add junction/a: junction is a junction'),
])
def test_add_paths_refuses_a_junction(vrfdir, workdir, path, reason):
    make_file('dir/a')
    make_junction('dir', 'junction')
    repo = vrfdir.VrfdirRepo()

    with pytest.raises(vrfdir.VrfdirError) as e:
        add(vrfdir, repo, path)

    assert str(e.value) == reason
    assert repo.files == {}


@pytest.mark.parametrize('path, reason', [
    ('', "cannot add '': empty file name"),
    ('..', 'cannot add ..: it is outside of the repository'),
    ('../x', 'cannot add ../x: it is outside of the repository'),
    ('/etc/passwd',
     'cannot add /etc/passwd: it is outside of the repository'),
    ('.vrfdir',
     'cannot add .vrfdir: it is inside .vrfdir, the directory of vrfdir '
     'itself'),
    ('.vrfdir/manifest.json',
     'cannot add .vrfdir/manifest.json: it is inside .vrfdir, the '
     'directory of vrfdir itself'),
    ('missing', 'cannot add missing: it does not exist'),
    ('missing/x', 'cannot add missing/x: it does not exist'),
])
def test_add_paths_refuses(vrfdir, workdir, path, reason):
    repo = vrfdir.VrfdirRepo()

    with pytest.raises(vrfdir.VrfdirError) as e:
        add(vrfdir, repo, path)

    assert str(e.value) == reason
    assert repo.files == {}


@pytest.mark.skipif(not hasattr(os, 'mkfifo'), reason='no named pipes')
def test_add_paths_refuses_a_named_pipe(vrfdir, workdir):
    os.mkfifo('pipe')

    with pytest.raises(vrfdir.VrfdirError) as e:
        add(vrfdir, vrfdir.VrfdirRepo(), 'pipe')

    assert str(e.value) == 'cannot add pipe: it is not a file or a directory'


@pytest.mark.skipif(not hasattr(socket, 'AF_UNIX'), reason='no sockets')
def test_add_paths_refuses_a_socket(vrfdir, workdir):
    make_socket('sock')

    with pytest.raises(vrfdir.VrfdirError) as e:
        add(vrfdir, vrfdir.VrfdirRepo(), 'sock')

    assert str(e.value) == 'cannot add sock: it is not a file or a directory'


def test_add_paths_refuses_before_adding_anything(vrfdir, workdir):
    make_file('x', 'a')
    repo = vrfdir.VrfdirRepo()

    with pytest.raises(vrfdir.VrfdirError):
        add(vrfdir, repo, 'x', 'missing')

    assert repo.files == {}


def test_add_paths_reports_an_unreadable_file_and_adds_the_rest(
        vrfdir, workdir, caplog, monkeypatch):
    make_file('bad', 'a')
    make_file('good', 'a')
    repo = vrfdir.VrfdirRepo()
    checksum_and_size = vrfdir.checksum_and_size

    def fail_for_bad(name, algorithm):
        if name == 'bad':
            raise PermissionError(13, 'Permission denied', name)

        return checksum_and_size(name, algorithm)

    monkeypatch.setattr(vrfdir, 'checksum_and_size', fail_for_bad)

    errors = add(vrfdir, repo, '.')

    assert errors == 1
    assert list(repo.files) == ['good']
    assert [r.getMessage() for r in caplog.records] == [
        'cannot add bad: Permission denied']


def test_write_replaces_hashes_json(vrfdir, workdir):
    repo = repo_with(vrfdir, a=1)
    repo.write()

    repo.files['b'] = {'checksum': MD5_A, 'size': 1}
    repo.write()

    assert sorted(os.listdir('.vrfdir')) == ['manifest.json',
                                             'manifest.json.bak']
    assert sorted(vrfdir.VrfdirRepo.open().files) == ['a', 'b']


def test_failed_write_keeps_the_old_file(vrfdir, workdir, monkeypatch):
    repo = repo_with(vrfdir, a=1)
    repo.write()
    with open('.vrfdir/manifest.json') as f:
        before = f.read()

    def fail(fd):
        raise OSError(28, 'No space left on device')

    monkeypatch.setattr(os, 'fsync', fail)
    repo.files['b'] = {'checksum': MD5_A, 'size': 1}

    # the backup is written first, it is the file which fails
    with pytest.raises(vrfdir.SaveError, match='cannot write '
                       r'\.vrfdir/manifest\.json\.bak: No space left'):
        repo.write()

    # no partial temporary file either
    assert os.listdir('.vrfdir') == ['manifest.json']
    with open('.vrfdir/manifest.json') as f:
        assert f.read() == before


def test_open_warns_about_the_temporary_file(vrfdir, workdir, caplog):
    repo = repo_with(vrfdir, a=1)
    repo.write()
    make_file('.vrfdir/manifest.json.tmp', 'partial')

    opened = vrfdir.VrfdirRepo.open()

    assert list(opened.files) == ['a']
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert caplog.records[0].getMessage().startswith(
        '.vrfdir/manifest.json.tmp exists: ')
    # not removed, it can belong to another vrfdir
    assert os.path.exists('.vrfdir/manifest.json.tmp')


def test_open_without_a_repository(vrfdir, workdir):
    os.rmdir('.vrfdir')

    with pytest.raises(FileNotFoundError):
        vrfdir.VrfdirRepo.open()


def test_open_binary_file(vrfdir, workdir):
    with open('.vrfdir/manifest.json', 'wb') as f:
        f.write(b'\xff\xfe\x00')

    with pytest.raises(vrfdir.VrfdirError) as e:
        vrfdir.VrfdirRepo.open()

    assert str(e.value).endswith('is damaged: it is not a text file')


@pytest.mark.parametrize('paths,selected', [
    (['.'], ['a', 'dir-x', 'dir.y', 'dir/b', 'dir/sub/c', 'gone']),
    (['dir'], ['dir/b', 'dir/sub/c']),
    (['dir/'], ['dir/b', 'dir/sub/c']),
    (['dir/b'], ['dir/b']),
    # a deleted file can be named
    (['gone'], ['gone']),
    (['a', 'dir/sub'], ['a', 'dir/sub/c']),
    # the names which sort between dir and dir/ are not below it
    (['dir', 'dir-x'], ['dir-x', 'dir/b', 'dir/sub/c']),
])
def test_refresh_selection(vrfdir, workdir, paths, selected):
    make_file('a')
    make_file('dir/b')
    make_file('dir/sub/c')
    repo = repo_with(vrfdir, **{'a': 1, 'dir/b': 1, 'dir/sub/c': 1,
                                'gone': 1, 'dir-x': 1, 'dir.y': 1})

    assert sorted(repo.refresh_selection(paths)) == selected


# the entries of a repository, which count how often they are gone
# through
class CountedFiles(dict):
    walks = 0

    def __iter__(self):
        self.walks += 1
        return super().__iter__()


# A path for every added file, like --files-from of a program gives,
# does not go through all the names for every path.
def test_refresh_selection_of_many_paths(vrfdir, workdir):
    names = ['dir%d/file%d' % (i % 10, i) for i in range(1000)]
    repo = repo_with(vrfdir, **dict.fromkeys(names, 1))
    repo.files = CountedFiles(repo.files)

    assert repo.refresh_selection(names + ['dir7']) == set(names)
    assert repo.files.walks == 1


@pytest.mark.parametrize('path,reason', [
    # only whole names, not the start of one
    ('di', 'it has no added files'),
    ('new', 'it has no added files'),
    ('', 'empty file name'),
    ('../x', 'it is outside of the repository'),
    ('.vrfdir/manifest.json', 'it is inside .vrfdir'),
])
def test_refresh_selection_refuses(vrfdir, workdir, path, reason):
    make_file('dir/b')
    make_file('new')
    repo = repo_with(vrfdir, **{'dir/b': 1})

    with pytest.raises(vrfdir.VrfdirError) as e:
        repo.refresh_selection(['dir', path])

    assert ': %s' % reason in str(e.value)


def test_rehash_updates_the_entries(vrfdir, workdir, caplog):
    make_file('a')
    make_file('b', 'bb')
    repo = repo_with(vrfdir, a=2, b=1, gone=1)
    updated = []

    failed = repo.rehash(['a', 'gone'], vrfdir.ProgressMeter('', True),
                         updated)

    assert updated == ['a']
    assert failed == 1
    # an MD5 checksum becomes SHA-256, with the times of an add
    assert repo.files['a'] == added(SHA256_A, 1)
    # the others keep their entries
    assert repo.files['b'] == {'checksum': MD5_A, 'size': 1}
    assert repo.files['gone'] == {'checksum': MD5_A, 'size': 1}
    # a replaced entry is not counted twice
    assert repo.get_stats()['Files'] == 3
    assert repo.get_stats()['Size'] == 3
    # the reason depends on the system
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage().startswith('cannot refresh gone: ')


# refresh reads a file with a new time again, the new content and time
# replace the old ones
def test_rehash_of_a_file_with_a_new_time(vrfdir, workdir):
    make_file('a', 'b')
    os.utime('a', ns=(MTIME, MTIME + 10 ** 12))
    repo = vrfdir.VrfdirRepo()
    repo.files['a'] = added(SHA256_A, 1)
    updated = []

    failed = repo.rehash(['a'], vrfdir.ProgressMeter('', True), updated)

    assert failed == 0
    assert updated == ['a']
    assert repo.files['a']['mtime'] == MTIME + 10 ** 12
    assert repo.files['a']['checksum'] != SHA256_A
    assert repo.touched(repo.walk_repository('.')[0]) == []


# refresh --times-only and upgrade store only the time, the rest of the
# entry stays and the keys keep the order in which they are written
def test_set_mtime_keeps_the_rest_of_the_entry(vrfdir):
    repo = vrfdir.VrfdirRepo()
    repo.files['a'] = {'checksum': SHA256_A, 'size': 1,
                       'added': '2026-01-01T00:00:00Z'}
    repo.files['b'] = added(MD5_A, 1)

    repo.set_mtime('a', 5)
    repo.set_mtime('b', -5)

    assert list(repo.files['a'].items()) == [
        ('checksum', SHA256_A), ('size', 1), ('mtime', 5),
        ('added', '2026-01-01T00:00:00Z')]
    assert repo.files['b'] == dict(added(MD5_A, 1), mtime=-5)


def test_add_ignores_the_foreign_entries(vrfdir, workdir, monkeypatch):
    # Only Windows has foreign names, here the entry is put in by hand.
    # walk_repository() gives it in the deleted list, but it is not a
    # change which stops add.
    repo = repo_with(vrfdir, a=1)
    repo.foreign['x:y'] = {'checksum': MD5_A, 'size': 1}
    make_file('a')
    make_file('b')

    monkeypatch.setattr(vrfdir, 'open_repo', lambda locked=False: repo)
    vrfdir.add_files(argparse.Namespace(files=['b'], quiet=True))

    assert sorted(repo.files) == ['a', 'b']
    assert repo.foreign == {'x:y': {'checksum': MD5_A, 'size': 1}}


def test_refresh_keeps_the_foreign_entries(vrfdir, workdir, monkeypatch):
    # Only Windows has foreign names, here the entry is put in by hand.
    # walk_repository() gives it in the deleted list.
    repo = repo_with(vrfdir, a=1, gone=1)
    repo.foreign['x:y'] = {'checksum': MD5_A, 'size': 1}
    make_file('a')

    monkeypatch.setattr(vrfdir, 'open_repo', lambda locked=False: repo)
    vrfdir.refresh_repo(argparse.Namespace(files=['.'], quiet=True,
                                           dry_run=False, times_only=False))

    assert sorted(repo.files) == ['a']
    assert repo.foreign == {'x:y': {'checksum': MD5_A, 'size': 1}}
    with open('.vrfdir/manifest.json') as f:
        assert '"x:y"' in f.read()


# The meter of refresh counts the new sizes, which are read, not the
# old ones of the entries. A missing file counts with its old size.
def test_rehash_meter_counts_the_new_sizes(vrfdir, workdir):
    class Terminal(io.StringIO):
        def isatty(self):
            return True

    make_file('grown', 'x' * 10)
    repo = repo_with(vrfdir, grown=1, gone=3)
    stream = Terminal()

    repo.rehash(['grown', 'gone'], vrfdir.ProgressMeter('Refreshing', False,
                                                        stream), [])

    assert stream.getvalue().split('\r')[-1].startswith(
        'Refreshing: 100% (2/2 files, 13 B of 13 B')
