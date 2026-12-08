# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

# tools/dist, the archives of a release

import os
import subprocess
import tarfile
import zipfile

import pytest

from conftest import SRCDIR, load_script


@pytest.fixture(scope='module')
def dist():
    return load_script('dist', os.path.join(SRCDIR, 'tools', 'dist'))


def git_show(path):
    return subprocess.run(['git', '-C', SRCDIR, 'show', 'HEAD:' + path],
                          check=True, stdout=subprocess.PIPE).stdout


@pytest.fixture(scope='module')
def archives(dist, tmp_path_factory):
    return dist.build('HEAD', str(tmp_path_factory.mktemp('dist')))


def top(dist):
    return 'vrfdir-%s' % dist.version_of(git_show('src/vrfdir'))


def test_names(dist, archives):
    tar, zip_ = archives

    assert os.path.basename(tar) == '%s.tar.gz' % top(dist)
    assert os.path.basename(zip_) == '%s-windows.zip' % top(dist)


def test_tar(dist, archives):
    with tarfile.open(archives[0]) as tar:
        members = {m.name: m for m in tar.getmembers()}

        assert sorted(members) == ['%s/%s' % (top(dist), name) for name in (
            'LICENSES/GPL-3.0-or-later.txt', 'README.md',
            'doc/CHANGELOG.md', 'doc/MANUAL.md', 'vrfdir', 'vrfdir-gui')]
        for source, name, _, program in dist.FILES:
            member = members['%s/%s' % (top(dist), name)]
            assert member.isfile()
            assert member.mode == (0o755 if program else 0o644)
            assert (member.uid, member.gid) == (0, 0)
            assert tar.extractfile(member).read() == git_show(source)


# the names of Windows: vrfdir-gui runs the vrfdir.py next to it
def test_zip(dist, archives):
    with zipfile.ZipFile(archives[1]) as z:
        names = z.namelist()

        assert sorted(names) == ['%s/%s' % (top(dist), name) for name in (
            'LICENSES/GPL-3.0-or-later.txt', 'README.md',
            'doc/CHANGELOG.md', 'doc/MANUAL.md', 'vrfdir-gui.pyw',
            'vrfdir.py')]
        for source, _, name, _ in dist.FILES:
            assert z.read('%s/%s' % (top(dist), name)) == git_show(source)


def test_same_bytes_every_time(dist, archives, tmp_path):
    again = dist.build('HEAD', str(tmp_path))

    for first, second in zip(archives, again):
        with open(first, 'rb') as f1, open(second, 'rb') as f2:
            assert f1.read() == f2.read()


def test_no_version(dist):
    with pytest.raises(SystemExit) as e:
        dist.version_of(b"VERSION = 1\n")

    assert e.value.code == 'dist: no VERSION in src/vrfdir'
