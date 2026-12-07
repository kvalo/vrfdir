# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later
#
# .vrfdir/state.json, the times of the checks which --time-limit uses

import argparse
import errno
import json
import logging
import os
import signal

import pytest

from test_repo_walk import MTIME, SHA256_A, make_file


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / '.vrfdir').mkdir()

    return tmp_path


T1 = '2026-01-01T00:00:00Z'
T2 = '2026-01-02T00:00:00Z'
T3 = '2026-01-03T00:00:00Z'


def state_text(files, **extra):
    return json.dumps(dict({'version': 1, 'files': files}, **extra))


@pytest.mark.parametrize('text, seconds', [
    ('0', 0), ('90', 90), ('90s', 90), ('10m', 600), ('2h', 7200),
    ('1h30m', 5400), ('1d', 86400), ('1d2h3m4s', 93784), ('0s', 0),
])
def test_time_limit(vrfdir, text, seconds):
    assert vrfdir.time_limit(text) == seconds


@pytest.mark.parametrize('text', [
    '', 's', '-5', '1.5', '10x', '1m1h', '1h 30m', '1 h', 'm10', '١٢',
    '10M', '1h30',
])
def test_time_limit_rejects(vrfdir, text):
    with pytest.raises(argparse.ArgumentTypeError) as e:
        vrfdir.time_limit(text)

    assert 'invalid time' in str(e.value)


def test_parse_keeps_what_it_does_not_know(vrfdir):
    state = vrfdir.RepoState.parse(state_text(
        {'a': {'checked': T1, 'future': [1]}, 'b': {}}, other='x'))

    assert state.checked('a') == T1
    assert state.checked('b') is None
    assert state.checked('c') is None
    assert state.extra == {'other': 'x'}
    assert state.files['a'] == {'checked': T1, 'future': [1]}


@pytest.mark.parametrize('text, reason', [
    ('', 'it is not valid JSON'),
    ('{', 'it is not valid JSON'),
    ('[]', 'it is not an object'),
    ('{"files": {}}', 'the version is missing'),
    ('{"version": true, "files": {}}', 'the version is missing'),
    ('{"version": 2, "files": {}}', 'it has format version 2 but this '
     'vrfdir knows only version 1'),
    ('{"version": 1}', 'the list of the files is missing'),
    ('{"version": 1, "files": []}', 'the list of the files is missing'),
    ('{"version": 1, "files": {"a": 1}}', 'invalid entry of a'),
    ('{"version": 1, "files": {"a": {"checked": 5}}}',
     'invalid time of the check of a'),
    ('{"version": 1, "files": {"a": {"checked": "yesterday"}}}',
     'invalid time of the check of a'),
    ('{"version": 1, "files": {"a": {"corrupt": true}}}',
     'invalid time of the corruption of a'),
    ('{"version": 1, "files": {"a": {"corrupt": "yesterday"}}}',
     'invalid time of the corruption of a'),
])
def test_parse_refuses(vrfdir, text, reason):
    with pytest.raises(ValueError) as e:
        vrfdir.RepoState.parse(text)

    assert str(e.value) == reason


def test_parse_corrupt(vrfdir):
    state = vrfdir.RepoState.parse(state_text(
        {'a': {'checked': T2, 'corrupt': T1}, 'b': {'checked': T2}}))

    assert state.corrupt('a') == T1
    assert state.corrupt('b') is None
    assert state.corrupt('c') is None


def test_dump_is_sorted_by_the_bytes_and_has_only_the_keys(vrfdir):
    state = vrfdir.RepoState.parse(state_text(
        {'b': {'checked': T2}, '\udcff': {'checked': T1},
         'a': {'checked': T1}, 'gone': {'checked': T3}}, other=1))

    text = state.dump_json({'a', 'b', '\udcff'})

    assert text == (
        '{"version": 1, "other": 1, "files": {\n'
        '"a": {"checked": "%s"},\n'
        '"b": {"checked": "%s"},\n'
        '"\\udcff": {"checked": "%s"}\n'
        '}}\n' % (T1, T2, T1))

    # and it is read back as the same
    again = vrfdir.RepoState.parse(text)
    assert again.files == {k: v for (k, v) in state.files.items()
                           if k != 'gone'}


def test_dump_without_files(vrfdir):
    text = vrfdir.RepoState().dump_json(set())

    assert text == '{"version": 1, "files": {\n}}\n'
    assert vrfdir.RepoState.parse(text).files == {}


def test_load_state_without_the_file(vrfdir, workdir, caplog):
    caplog.set_level(logging.WARNING)

    assert vrfdir.load_state().files == {}
    assert caplog.records == []


@pytest.mark.parametrize('content, message', [
    (b'{', 'the file .vrfdir/state.json is damaged: it is not valid JSON. '
     'The files count as not checked since they were added'),
    (b'\xff', 'the file .vrfdir/state.json is damaged: it is not a text '
     'file. The files count as not checked since they were added'),
])
def test_load_state_with_a_damaged_file(vrfdir, workdir, caplog, content,
                                        message):
    (workdir / '.vrfdir' / 'state.json').write_bytes(content)

    assert vrfdir.load_state().files == {}
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.WARNING, message)]


def test_load_state_which_is_a_directory(vrfdir, workdir, caplog):
    (workdir / '.vrfdir' / 'state.json').mkdir()

    assert vrfdir.load_state().files == {}
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage().startswith(
        'cannot read .vrfdir/state.json: ')


def test_load_state_without_a_warning(vrfdir, workdir, caplog):
    (workdir / '.vrfdir' / 'state.json').write_text('{')
    caplog.set_level(logging.WARNING)

    assert vrfdir.load_state(warn=False).files == {}
    assert caplog.records == []


def repo_of(vrfdir, **added):
    repo = vrfdir.VrfdirRepo()

    for (name, time_added) in added.items():
        repo.files[name] = {'checksum': SHA256_A, 'size': 1, 'mtime': MTIME,
                            'added': time_added}

    return repo


def run_check(vrfdir, repo, state, limit):
    checked = {}
    progress = vrfdir.ProgressMeter('Checking', True)
    result = repo.check(progress, checked, limit, state)

    return result, checked


def test_the_limit_starts_with_the_oldest_check(vrfdir, workdir, capsys):
    for name in ('a', 'b', 'c', 'd'):
        make_file(name, 'x')

    # c was never checked and added first, b was checked last
    repo = repo_of(vrfdir, a=T2, b=T1, c=T1, d=T1)
    state = vrfdir.RepoState.parse(state_text(
        {'a': {'checked': T3}, 'b': {'checked': T3}, 'd': {'checked': T2}}))

    # limit 0: one file, the oldest
    (result, checked) = run_check(vrfdir, repo, state, 0)

    assert result == (1, 0, 0, 0, 3)
    assert capsys.readouterr().out == 'C c\n'
    assert list(checked) == ['c']

    # the order of the names of the rest, which are not older
    state.files['c'] = {'checked': T3}
    (result, checked) = run_check(vrfdir, repo, state, 0)

    assert capsys.readouterr().out == 'C d\n'
    assert list(checked) == ['d']

    # a limit which is not reached checks all of them, the oldest first
    state.files = {}
    (result, checked) = run_check(vrfdir, repo, state, 3600)

    assert result == (4, 0, 0, 0, 0)
    assert capsys.readouterr().out == 'C b\nC c\nC d\nC a\n'
    assert sorted(checked) == ['a', 'b', 'c', 'd']


def test_the_add_is_a_check(vrfdir, workdir, capsys):
    for name in ('a', 'b'):
        make_file(name, 'x')

    # a was added after its last check
    repo = repo_of(vrfdir, a=T3, b=T2)
    state = vrfdir.RepoState.parse(state_text(
        {'a': {'checked': T1}, 'b': {'checked': T1}}))

    run_check(vrfdir, repo, state, 0)

    assert capsys.readouterr().out == 'C b\n'


def test_without_the_limit_the_names_are_the_order(vrfdir, workdir, capsys):
    for name in ('a', 'b'):
        make_file(name, 'x')

    repo = repo_of(vrfdir, a=T3, b=T1)

    (result, checked) = run_check(vrfdir, repo, vrfdir.RepoState(), None)

    assert result == (2, 0, 0, 0, 0)
    assert capsys.readouterr().out == 'C a\nC b\n'
    assert sorted(checked) == ['a', 'b']
    assert set(checked.values()) == {T1}


def test_check_marks_the_corrupt_files(vrfdir, workdir, capsys):
    make_file('good', 'a')
    make_file('bad', 'x')
    make_file('grown', 'ab')

    # the checksum of the entries is the one of a
    repo = repo_of(vrfdir, good=T1, bad=T1, grown=T1)

    marks = {}
    repo.check(vrfdir.ProgressMeter('Checking', True), {}, None,
               vrfdir.RepoState(), marks)

    # the size of grown has changed, it tells nothing
    assert marks == {'bad': T1, 'good': None}


def test_only_a_checked_file_gets_a_time(vrfdir, workdir, capsys):
    make_file('good', 'a')
    make_file('grown', 'ab')
    os.mkdir('dir')

    repo = repo_of(vrfdir, good=T1, grown=T1, dir=T1)

    (result, checked) = run_check(vrfdir, repo, vrfdir.RepoState(), None)

    assert result == (0, 1, 1, 0, 0)
    assert list(checked) == ['good']


def test_save_state_merges_and_drops(vrfdir, workdir):
    path = workdir / '.vrfdir' / 'state.json'
    path.write_text(state_text(
        {'a': {'checked': T3, 'future': 1}, 'b': {'checked': T1},
         'gone': {'checked': T1}}, other=1))
    repo = repo_of(vrfdir, a=T1, b=T1, c=T1)

    # a newer time wins, an older one does not
    vrfdir.save_state(repo, {'a': T2, 'b': T2, 'c': T2})

    assert path.read_text() == (
        '{"version": 1, "other": 1, "files": {\n'
        '"a": {"checked": "%s", "future": 1},\n'
        '"b": {"checked": "%s"},\n'
        '"c": {"checked": "%s"}\n'
        '}}\n' % (T3, T2, T2))
    assert sorted(os.listdir(workdir / '.vrfdir')) == ['lock', 'state.json']


def test_save_state_marks_and_unmarks(vrfdir, workdir):
    path = workdir / '.vrfdir' / 'state.json'
    path.write_text(state_text(
        {'a': {'checked': T1, 'corrupt': T1}, 'b': {'checked': T1}}))
    repo = repo_of(vrfdir, a=T1, b=T1, c=T1)

    # a is right again, b and c are found corrupt
    vrfdir.save_state(repo, {'a': T2, 'b': T2, 'c': T2},
                      marks={'a': None, 'b': T2, 'c': T2})

    assert path.read_text() == (
        '{"version": 1, "files": {\n'
        '"a": {"checked": "%s"},\n'
        '"b": {"checked": "%s", "corrupt": "%s"},\n'
        '"c": {"checked": "%s", "corrupt": "%s"}\n'
        '}}\n' % (T2, T2, T2, T2, T2))

    # found again, the first time stays
    vrfdir.save_state(repo, {'b': T3}, marks={'b': T3})

    assert vrfdir.load_state().files['b'] == {'checked': T3, 'corrupt': T2}


def test_a_newer_check_keeps_its_marks(vrfdir, workdir):
    path = workdir / '.vrfdir' / 'state.json'
    path.write_text(state_text(
        {'a': {'checked': T3, 'corrupt': T3}, 'b': {'checked': T3}}))
    repo = repo_of(vrfdir, a=T1, b=T1)

    # an older check which saves later does not change them
    vrfdir.save_state(repo, {'a': T2, 'b': T2},
                      marks={'a': None, 'b': T2})

    state = vrfdir.load_state()
    assert state.files == {'a': {'checked': T3, 'corrupt': T3},
                           'b': {'checked': T3}}


def test_update_marks_of_refresh_and_upgrade(vrfdir, workdir, monkeypatch):
    path = workdir / '.vrfdir' / 'state.json'
    path.write_text(state_text(
        {'a': {'checked': T3, 'corrupt': T3}, 'b': {'checked': T3}}))
    repo = repo_of(vrfdir, a=T1, b=T1, c=T1)
    monkeypatch.setattr(vrfdir, 'now', lambda: 1767225600 + 86400)

    # without a lock of its own, the caller has it, and also when the
    # check of the file is newer
    with vrfdir.RepoLock():
        vrfdir.update_marks(repo, ['a', 'b'], ['c'])

    assert vrfdir.load_state().files == {'a': {'checked': T3},
                                         'b': {'checked': T3},
                                         'c': {'corrupt': T2}}


def test_update_marks_writes_only_a_change(vrfdir, workdir):
    path = workdir / '.vrfdir' / 'state.json'
    text = state_text({'a': {'checked': T1}})
    path.write_text(text)

    vrfdir.update_marks(repo_of(vrfdir, a=T1), ['a', 'gone'])

    assert path.read_text() == text
    assert sorted(os.listdir(workdir / '.vrfdir')) == ['state.json']


def test_save_state_of_nothing_writes_nothing(vrfdir, workdir):
    vrfdir.save_state(repo_of(vrfdir, a=T1), {})

    assert os.listdir(workdir / '.vrfdir') == []


def test_save_state_failure_is_a_warning(vrfdir, workdir, caplog):
    # a directory cannot be replaced by the file
    (workdir / '.vrfdir' / 'state.json').mkdir()
    (workdir / '.vrfdir' / 'state.json' / 'x').write_text('x')

    vrfdir.save_state(repo_of(vrfdir, a=T1), {'a': T2})

    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    message = caplog.records[0].getMessage()
    assert message.startswith('cannot save .vrfdir/state.json: ')
    assert message.endswith('. The times of the checks are not saved')

    # no temporary file is left
    assert sorted(os.listdir(workdir / '.vrfdir')) == ['lock', 'state.json']


def test_save_state_tells_when_the_directory_cannot_be_flushed(
        vrfdir, workdir, caplog, monkeypatch):
    def fail(path):
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    monkeypatch.setattr(vrfdir, 'fsync_directory', fail)

    vrfdir.save_state(repo_of(vrfdir, a=T1), {'a': T2})

    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.WARNING,
         '.vrfdir/state.json is saved but cannot flush the directory '
         '.vrfdir to the disk: %s. The times of the checks are not saved' %
         os.strerror(errno.EIO))]

    # the file is saved
    assert vrfdir.load_state().checked('a') == T2


# Ctrl-C while the state is saved: the save is finished or its failure
# told, and then the command ends as interrupted
def test_sigint_while_the_state_fails_to_save(vrfdir, workdir, caplog,
                                              monkeypatch):
    before = signal.getsignal(signal.SIGINT)

    def failed_replace(*args):
        signal.raise_signal(signal.SIGINT)
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    monkeypatch.setattr(vrfdir.os, 'replace', failed_replace)

    with pytest.raises(vrfdir.Interrupted):
        vrfdir.save_state(repo_of(vrfdir, a=T1), {'a': T2})

    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.WARNING,
         'cannot save .vrfdir/state.json: %s. The times of the checks are '
         'not saved' % os.strerror(errno.EIO)),
        (logging.ERROR, 'interrupted')]
    assert signal.getsignal(signal.SIGINT) is before
    assert sorted(os.listdir(workdir / '.vrfdir')) == ['lock']


def test_checks_are_parsed_and_written(vrfdir):
    full = {'time': T1, 'duration': 63}
    state = vrfdir.RepoState.parse(state_text(
        {'a': {'checked': T1}}, other=1, checks={'full': full}))

    assert state.checks == {'full': full}
    # checks is not an unknown key which is kept as it is
    assert state.extra == {'other': 1}

    again = vrfdir.RepoState.parse(state.dump_json({'a'}))

    assert again.checks == {'full': full}
    assert again.extra == {'other': 1}


@pytest.mark.parametrize('checks', [
    None, 1, [], {'full': 1}, {'full': {}},
    {'full': {'time': 'yesterday', 'duration': 1}},
    {'full': {'time': T1}},
    {'full': {'time': T1, 'duration': -1}},
    {'full': {'time': T1, 'duration': 1.5}},
    {'full': {'time': T1, 'duration': True}},
    {'full': {'time': 5, 'duration': 1}},
])
def test_invalid_checks_are_dropped(vrfdir, checks):
    state = vrfdir.RepoState.parse(state_text({}, checks=checks))

    assert state.checks == {}


def test_valid_check_stays_beside_an_invalid_one(vrfdir):
    partial = {'time': T2, 'duration': 5}
    state = vrfdir.RepoState.parse(state_text({}, checks={
        'full': {'time': 'x', 'duration': 1}, 'partial': partial,
        'other': partial}))

    assert state.checks == {'partial': partial}


def test_save_state_keeps_the_newer_record(vrfdir, workdir):
    path = workdir / '.vrfdir' / 'state.json'
    repo = repo_of(vrfdir, a=T1)

    vrfdir.save_state(repo, {}, ('full', T2, 7))
    vrfdir.save_state(repo, {}, ('partial', T1, 3))
    # an older run which ended later in the file does not replace it
    vrfdir.save_state(repo, {}, ('full', T1, 99))

    assert path.read_text() == (
        '{"version": 1, "checks": {"full": {"time": "%s", "duration": 7}, '
        '"partial": {"time": "%s", "duration": 3}}, "files": {\n'
        '}}\n' % (T2, T1))

    vrfdir.save_state(repo, {}, ('full', T3, 8))

    assert vrfdir.load_state().checks['full'] == {'time': T3,
                                                  'duration': 8}


@pytest.mark.parametrize('secs, text', [
    (0, '0s'), (59, '59s'), (60, '1m00s'), (63, '1m03s'),
    (3599, '59m59s'), (3600, '1h00m'), (5233, '1h27m'),
    (90000, '25h00m'),
])
def test_duration2human(vrfdir, secs, text):
    assert vrfdir.duration2human(secs) == text
