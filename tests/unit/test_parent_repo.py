# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import sys

import pytest


# os.getcwd() gives the real path, tmp_path is a symbolic link on macOS
@pytest.fixture
def top(tmp_path):
    top = os.path.realpath(tmp_path)
    os.makedirs(os.path.join(top, 'a', 'b'))
    os.mkdir(os.path.join(top, '.vrfdir'))

    return top


def test_find_repo_root_in_the_directory(vrfdir, top):
    assert vrfdir.find_repo_root(top) == top


def test_find_repo_root_in_a_parent(vrfdir, top):
    assert vrfdir.find_repo_root(os.path.join(top, 'a', 'b')) == top


def test_find_repo_root_nearest(vrfdir, top):
    inner = os.path.join(top, 'a')
    os.mkdir(os.path.join(inner, '.vrfdir'))

    assert vrfdir.find_repo_root(os.path.join(inner, 'b')) == inner


def test_find_repo_root_none_below(vrfdir, tmp_path):
    directory = os.path.realpath(tmp_path)
    os.makedirs(os.path.join(directory, 'a', 'b'))

    # what is above tmp_path depends on the machine, only that the
    # search does not stop inside it
    assert (vrfdir.find_repo_root(os.path.join(directory, 'a', 'b')) ==
            vrfdir.find_repo_root(os.path.dirname(directory)))


def test_find_repo_root_dangling_link(vrfdir, tmp_path):
    directory = os.path.realpath(tmp_path)
    try:
        os.symlink('missing', os.path.join(directory, '.vrfdir'))
    except (OSError, NotImplementedError):
        pytest.skip('cannot create symbolic links here')

    # open_repo() tells what is wrong with it
    assert vrfdir.find_repo_root(directory) == directory


def test_enter_repo(vrfdir, top, monkeypatch):
    monkeypatch.setattr(vrfdir, 'cwd_prefix', '.')
    monkeypatch.chdir(os.path.join(top, 'a', 'b'))

    vrfdir.enter_repo()

    assert os.getcwd() == top
    assert vrfdir.cwd_prefix == 'a/b'


def test_enter_repo_top(vrfdir, top, monkeypatch):
    monkeypatch.setattr(vrfdir, 'cwd_prefix', 'x')
    monkeypatch.chdir(top)

    vrfdir.enter_repo()

    assert os.getcwd() == top
    assert vrfdir.cwd_prefix == '.'


@pytest.mark.parametrize('path, name', [
    ('x', 'a/b/x'),
    ('.', 'a/b'),
    ('..', 'a'),
    ('../x', 'a/x'),
    ('../..', '.'),
    ('../../c/./d', 'c/d'),
])
def test_command_name_in_subdirectory(vrfdir, tmp_path, monkeypatch, path,
                                      name):
    # disk_name() looks at the current directory on some systems
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(vrfdir, 'cwd_prefix', 'a/b')

    assert vrfdir.command_name(path, 'add', {}) == name


@pytest.mark.parametrize('path, reason', [
    ('../../..', 'cannot add ../../..: it is outside of the repository'),
    ('../../../x',
     'cannot add ../../../x: it is outside of the repository'),
    ('../../.vrfdir',
     'cannot add .vrfdir: it is inside .vrfdir, the directory of vrfdir '
     'itself'),
])
def test_command_name_in_subdirectory_refuses(vrfdir, tmp_path, monkeypatch,
                                              path, reason):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(vrfdir, 'cwd_prefix', 'a/b')

    with pytest.raises(vrfdir.VrfdirError) as e:
        vrfdir.command_name(path, 'add', {})

    assert str(e.value) == reason


# the black-box test of this is tests/specs-unix/parent-repo, but
# coverage cannot save its data from a removed current directory
@pytest.mark.skipif(sys.platform == 'win32',
                    reason='Windows cannot remove the current directory')
def test_enter_repo_removed_directory(vrfdir, tmp_path, monkeypatch, caplog):
    gone = tmp_path / 'gone'
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()

    with pytest.raises(SystemExit) as e:
        vrfdir.enter_repo()

    assert e.value.code == vrfdir.EXIT_ERROR
    assert caplog.messages == [
        'cannot find the repository of the current directory: No such '
        'file or directory']
