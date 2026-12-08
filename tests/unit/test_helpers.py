# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

import errno
import hashlib
import os
import sys
import time

import pytest


@pytest.mark.parametrize('size, expected', [
    (0, '0 B'),
    (1023, '1023 B'),
    (1024, '1.0 KiB'),
    (1536, '1.5 KiB'),
    (1024 ** 2, '1.0 MiB'),
    (1024 ** 3, '1.0 GiB'),
    (1024 ** 4, '1.0 TiB'),
    (1024 ** 5, '1.0 PiB'),
    (1024 ** 6, '1024.0 PiB'),
    # rounds to 1024.0 in the smaller unit, so it is the bigger one
    (1024 ** 2 - 1, '1.0 MiB'),
    (1024 ** 2 - 52, '1023.9 KiB'),
    (1024 ** 3 - 1, '1.0 GiB'),
])
def test_bytes2human(vrfdir, size, expected):
    assert vrfdir.bytes2human(size) == expected


def test_error_reason_is_the_strerror(vrfdir):
    e = OSError(errno.ENOENT, 'No such file or directory', 'some/name')

    assert vrfdir.error_reason(e) == 'No such file or directory'


def test_error_reason_of_a_real_failure(vrfdir, tmp_path):
    with pytest.raises(OSError) as e:
        os.stat(tmp_path / 'missing')

    reason = vrfdir.error_reason(e.value)

    # the text of the operating system, without the error number and
    # the name of str(), on Windows a different text than on POSIX
    assert reason == e.value.strerror
    assert 'missing' not in reason
    assert not reason.startswith('[')


def test_error_reason_without_a_strerror(vrfdir):
    assert vrfdir.error_reason(OSError('something broke')) == \
        'something broke'


@pytest.mark.parametrize('algorithm', ['md5', 'sha256'])
@pytest.mark.parametrize('size', [
    0,
    1,
    1024 * 1024 - 1,
    1024 * 1024,
    5 * 1024 * 1024 + 3,
])
def test_checksum(vrfdir, tmp_path, size, algorithm):
    data = bytes(i % 251 for i in range(size))
    path = tmp_path / 'data'
    path.write_bytes(data)

    assert vrfdir.checksum_and_size(str(path), algorithm)[0] == \
        hashlib.new(algorithm, data).hexdigest()


def test_checksum_known_values(vrfdir, tmp_path):
    path = tmp_path / 'data'

    path.write_bytes(b'')
    assert vrfdir.checksum_and_size(str(path), 'md5')[0] == \
        'd41d8cd98f00b204e9800998ecf8427e'
    assert vrfdir.checksum_and_size(str(path), 'sha256')[0] == \
        'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'

    path.write_bytes(b'a')
    assert vrfdir.checksum_and_size(str(path), 'md5')[0] == \
        '0cc175b9c0f1b6a831c399e269772661'
    assert vrfdir.checksum_and_size(str(path), 'sha256')[0] == \
        'ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb'


def test_checksum_missing(vrfdir, tmp_path):
    with pytest.raises(FileNotFoundError):
        vrfdir.checksum_and_size(str(tmp_path / 'missing'), 'sha256')


def test_checksum_directory(vrfdir, tmp_path):
    with pytest.raises(OSError):
        vrfdir.checksum_and_size(str(tmp_path), 'sha256')


def test_checksum_and_size(vrfdir, tmp_path):
    path = tmp_path / 'data'
    path.write_bytes(b'a')

    # NTFS has the time in units of 100 ns
    os.utime(path, ns=(10 ** 18, 1767225600123456700))

    assert vrfdir.checksum_and_size(str(path), 'sha256') == (
        'ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb',
        1, 1767225600123456700)


def test_checksums_and_size_reads_once(vrfdir, tmp_path, monkeypatch):
    data = bytes(i % 251 for i in range(3 * 1024 * 1024 + 7))
    path = tmp_path / 'data'
    path.write_bytes(data)
    file_digest = hashlib.file_digest
    calls = []

    def counted(*args):
        calls.append(args)
        return file_digest(*args)

    monkeypatch.setattr(hashlib, 'file_digest', counted)

    assert vrfdir.checksums_and_size(str(path), ['sha256', 'md5']) == (
        [hashlib.sha256(data).hexdigest(), hashlib.md5(data).hexdigest()],
        len(data), os.stat(path).st_mtime_ns)
    assert len(calls) == 1


# The file is changed in the middle of the read, after the size was
# taken from the open file.
@pytest.mark.parametrize('change', ['append', 'mtime'])
def test_checksum_and_size_file_changed(vrfdir, tmp_path, monkeypatch,
                                        change):
    path = tmp_path / 'data'
    path.write_bytes(b'a')
    file_digest = hashlib.file_digest

    def change_file(f, algorithm):
        if change == 'append':
            with open(path, 'ab') as g:
                g.write(b'b')
        else:
            mtime = os.stat(path).st_mtime_ns
            os.utime(path, ns=(mtime, mtime - 10 ** 9))

        return file_digest(f, algorithm)

    monkeypatch.setattr(hashlib, 'file_digest', change_file)

    with pytest.raises(vrfdir.FileChangedError) as e:
        vrfdir.checksum_and_size(str(path), 'sha256')

    assert vrfdir.error_reason(e.value) == 'it changed while it was read'


def test_split_checksum(vrfdir):
    assert vrfdir.split_checksum('sha256:abc') == ('sha256', 'abc')
    assert vrfdir.split_checksum('md5:abc') == ('md5', 'abc')


def test_is_md5_entry(vrfdir):
    assert vrfdir.is_md5_entry({'checksum': 'md5:abc', 'size': 1})
    assert not vrfdir.is_md5_entry({'checksum': 'sha256:abc', 'size': 1})


def test_replace_file(vrfdir, tmp_path):
    src = tmp_path / 'src'
    dst = tmp_path / 'dst'
    src.write_text('new')
    dst.write_text('old')

    vrfdir.replace_file(str(src), str(dst))

    assert dst.read_text() == 'new'
    assert not src.exists()


def test_replace_file_missing_source(vrfdir, tmp_path):
    with pytest.raises(FileNotFoundError):
        vrfdir.replace_file(str(tmp_path / 'src'), str(tmp_path / 'dst'))


@pytest.mark.skipif(os.name == 'nt', reason='Windows retries')
def test_replace_file_does_not_retry_on_posix(vrfdir, monkeypatch):
    calls = []

    def replace(src, dst):
        calls.append((src, dst))
        raise PermissionError(errno.EACCES, 'Permission denied')

    monkeypatch.setattr(os, 'replace', replace)

    with pytest.raises(PermissionError):
        vrfdir.replace_file('src', 'dst')

    assert calls == [('src', 'dst')]


# Windows cannot replace a file which another program has open without
# FILE_SHARE_DELETE, and open() of Python does not use it. The file is
# closed during the first wait, so the second try works.
@pytest.mark.skipif(sys.platform != 'win32', reason='Windows retries')
def test_replace_file_retries_while_the_file_is_open(vrfdir, tmp_path,
                                                     monkeypatch):
    src = tmp_path / 'src'
    dst = tmp_path / 'dst'
    src.write_text('new')
    dst.write_text('old')
    sleeps = []

    with open(dst) as f:
        def sleep(seconds):
            sleeps.append(seconds)
            f.close()

        monkeypatch.setattr(time, 'sleep', sleep)

        vrfdir.replace_file(str(src), str(dst))

    assert sleeps == [vrfdir.REPLACE_RETRY_DELAY]
    assert dst.read_text() == 'new'
    assert not src.exists()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows retries')
def test_replace_file_gives_up_when_the_file_stays_open(vrfdir, tmp_path,
                                                        monkeypatch):
    src = tmp_path / 'src'
    dst = tmp_path / 'dst'
    src.write_text('new')
    dst.write_text('old')
    sleeps = []

    monkeypatch.setattr(time, 'sleep', sleeps.append)

    with open(dst):
        with pytest.raises(PermissionError):
            vrfdir.replace_file(str(src), str(dst))

    assert len(sleeps) == vrfdir.REPLACE_RETRIES
    assert dst.read_text() == 'old'
    assert src.read_text() == 'new'


def test_environment_info(vrfdir):
    info = vrfdir.environment_info()
    assert [key for (key, _, _) in info] == [
        'vrfdir', 'python', 'python_build', 'system', 'os', 'fs_encoding',
        'locale_encoding', 'case_insensitive', 'sha256']
    values = {key: value for (key, _, value) in info}
    assert values['vrfdir'] == vrfdir.version_string()
    assert values['python'].startswith('%d.%d.%d ' % sys.version_info[:3])
    assert values['fs_encoding'].startswith(sys.getfilesystemencoding())
    # nothing personal
    for value in values.values():
        assert os.path.expanduser('~') not in value


def test_environment_info_has_the_filesystem_of_a_directory(vrfdir,
                                                            tmp_path):
    info = vrfdir.environment_info(str(tmp_path))
    assert [key for (key, _, _) in info][-1] == 'filesystem'
    values = {key: value for (key, _, value) in info}
    assert values['filesystem']
    # nothing personal
    assert str(tmp_path) not in ''.join(values.values())


MOUNTINFO = r"""
22 28 0:21 / /sys rw,nosuid shared:7 - sysfs sysfs rw
28 1 8:2 / / rw,relatime shared:1 - ext4 /dev/sda2 rw
40 28 0:35 / /mnt/my\040disk rw,relatime - vfat /dev/sdb1 rw
41 28 0:36 / /mnt rw,relatime - tmpfs tmpfs rw
42 28 0:37 / /mntx rw,relatime - xfs /dev/sdc1 rw
broken line
43 28 0:38 / /x rw,relatime -
"""


@pytest.mark.parametrize('path, expected', [
    ('/', 'ext4'),
    ('/home/user', 'ext4'),
    ('/sys', 'sysfs'),
    ('/sys/kernel', 'sysfs'),
    ('/mnt', 'tmpfs'),
    ('/mnt/data', 'tmpfs'),
    ('/mnt/my disk/a', 'vfat'),
    ('/mntx', 'xfs'),
    ('/x', 'ext4'),
])
def test_mountinfo_filesystem(vrfdir, path, expected):
    assert vrfdir.mountinfo_filesystem(MOUNTINFO, path) == expected


def test_mountinfo_filesystem_unknown(vrfdir):
    assert vrfdir.mountinfo_filesystem('', '/a') is None


@pytest.mark.parametrize('release, expected', [
    ({'PRETTY_NAME': 'Debian GNU/Linux 13 (trixie)', 'NAME': 'Debian'},
     'Debian GNU/Linux 13 (trixie)'),
    ({'NAME': 'Arch Linux', 'VERSION_ID': 'rolling'},
     'Arch Linux rolling'),
    ({'NAME': 'Arch Linux'}, 'Arch Linux'),
    ({'ID': 'x'}, None),
])
def test_os_release_name(vrfdir, monkeypatch, release, expected):
    monkeypatch.setattr(vrfdir.platform, 'freedesktop_os_release',
                        lambda: release)
    assert vrfdir.os_release_name() == expected


def test_os_release_name_without_os_release(vrfdir, monkeypatch):
    def missing():
        raise FileNotFoundError('os-release')

    monkeypatch.setattr(vrfdir.platform, 'freedesktop_os_release', missing)
    assert vrfdir.os_release_name() is None


@pytest.mark.skipif(not sys.platform.startswith('linux'),
                    reason='only Linux has mountinfo')
def test_filesystem_name_without_mountinfo(vrfdir, tmp_path):
    assert vrfdir.filesystem_name(
        str(tmp_path), str(tmp_path / 'missing')) == 'unknown'


@pytest.mark.parametrize('version, expected', [
    ('FreeBSD 15.1-RELEASE releng/15.1-n283562-96841ea08dcf GENERIC', None),
    ('GENERIC.MP#84', 'kernel GENERIC.MP#84'),
    ('NetBSD 11.1 (GENERIC) #0: Mon Nov  2 16:34:32 UTC 2026  '
     'mkrepro@mkrepro.NetBSD.org:/usr/src/sys/arch/amd64/compile/GENERIC',
     'NetBSD 11.1 (GENERIC)'),
    ('NetBSD 11.1 (GENERIC) #0: user@host', 'NetBSD 11.1 (GENERIC)'),
    ('user@host #1', None),
    ('line\nline #1', None),
    ('', None),
])
def test_bsd_kernel_name(vrfdir, version, expected):
    assert vrfdir.bsd_kernel_name(version) == expected


def test_os_name_is_never_empty(vrfdir):
    assert vrfdir.os_name()


@pytest.mark.skipif(sys.platform == 'win32', reason='no execute bits')
def test_write_temp_file_is_not_executable(vrfdir, tmp_path):
    old = os.umask(0o002)
    try:
        path = str(tmp_path / 'file.tmp')
        vrfdir.write_temp(str(tmp_path / 'file'), path, 'text\n',
                          what='file')
    finally:
        os.umask(old)

    mode = os.stat(path).st_mode
    assert mode & 0o777 == 0o664


@pytest.mark.parametrize('data, paths', [
    (b'a\0b c\0', ['a', 'b c']),
    # the last one without a NUL
    (b'a\0dir/b', ['a', 'dir/b']),
    (b'new\nline\0', ['new\nline']),
    # an empty path is refused later, like an empty argument
    (b'a\0\0b\0', ['a', '', 'b']),
])
def test_read_files_from(vrfdir, tmp_path, data, paths):
    path = tmp_path / 'list'
    path.write_bytes(data)

    assert vrfdir.read_files_from(str(path)) == paths


@pytest.mark.skipif(sys.platform == 'win32',
                    reason='a name of Windows is not bytes')
def test_read_files_from_bytes(vrfdir, tmp_path):
    path = tmp_path / 'list'
    path.write_bytes(b'\xff\0')

    assert vrfdir.read_files_from(str(path)) == [os.fsdecode(b'\xff')]


@pytest.mark.skipif(sys.platform != 'win32',
                    reason='a name of Windows is not bytes')
def test_read_files_from_not_utf8(vrfdir, tmp_path):
    path = tmp_path / 'list'
    path.write_bytes(b'a\0\xff\0')

    with pytest.raises(vrfdir.VrfdirError) as e:
        vrfdir.read_files_from(str(path))

    assert str(e.value).endswith(': a path is not valid UTF-8')


@pytest.mark.parametrize('data', [b'', b'\0'])
def test_read_files_from_no_paths(vrfdir, tmp_path, data):
    path = tmp_path / 'list'
    path.write_bytes(data)

    with pytest.raises(vrfdir.VrfdirError) as e:
        vrfdir.read_files_from(str(path))

    assert str(e.value).endswith(' has no paths')


def test_read_files_from_missing(vrfdir, tmp_path):
    with pytest.raises(vrfdir.VrfdirError) as e:
        vrfdir.read_files_from(str(tmp_path / 'list'))

    assert str(e.value).startswith('cannot read the list ')
