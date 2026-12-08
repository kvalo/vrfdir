# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later
#
# vrfdir-gui, with the offscreen platform of Qt. The window runs the
# real vrfdir of the source directory in a repository of tmp_path; a
# fake vrfdir, a Python script of the test, gives what the real one
# cannot give when the test wants it: a crash, output which is not
# JSON, and a command which waits for the cancel.

import hashlib
import os
import re
import runpy
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

from conftest import SRCDIR

VRFDIR = os.path.join(SRCDIR, 'src', 'vrfdir')

# how long a command may take before the test fails
TIMEOUT = 60


@pytest.fixture
def gui(vrfdir_gui, monkeypatch, tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    # never the settings of the user
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope,
                      str(tmp_path / 'settings'))

    # not the time zone of the machine
    monkeypatch.setattr(vrfdir_gui, 'LOCAL_ZONE', timezone.utc)

    app = QApplication.instance() or QApplication([])
    vrfdir_gui.app = app
    return vrfdir_gui


# Deliver the signals of QProcess until the window has nothing running,
# also not the reading of the files after a command.
def wait(gui, runner):
    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        gui.app.processEvents()
        if not runner.running():
            gui.app.processEvents()
            if not runner.running():
                return
        time.sleep(0.005)

    raise AssertionError('vrfdir did not end')


def vrfdir(*args, cwd):
    return subprocess.run([sys.executable, VRFDIR] + list(args), cwd=cwd,
                          capture_output=True).returncode


def write(path, text, stamp=1767225600):
    path.parent.mkdir(parents=True, exist_ok=True)
    # the same bytes on Windows, no \r\n
    path.write_bytes(text.encode())
    os.utime(path, (stamp, stamp))


@pytest.fixture
def repo(tmp_path):
    data = tmp_path / 'data'
    write(data / 'a', 'aaaa\n')
    write(data / 'dir' / 'b', 'bbbb\n')
    assert vrfdir('init', cwd=data) == 0
    assert vrfdir('add', '.', cwd=data) == 0
    return data


class Window:
    '''The main window, its answers to the dialogs and what it shows.'''

    def __init__(self, gui, monkeypatch, runner=None):
        self.gui = gui
        self.window = gui.MainWindow(runner)
        # check answers a full check unless the test says another thing
        self.answers = {'yes_no': [], 'directory': [], 'refresh': [],
                        'check': []}
        self.asked = []

        def answer(kind):
            def ask(*args):
                self.asked.append((kind,) + args)
                if kind == 'check' and not self.answers[kind]:
                    return ['check']
                return self.answers[kind].pop(0)
            return ask

        for kind in self.answers:
            monkeypatch.setattr(self.window, 'ask_' + kind, answer(kind))

    def __getattr__(self, name):
        return getattr(self.window, name)

    # w.root = ... is for the window
    def __setattr__(self, name, value):
        if name in ('gui', 'window', 'answers', 'asked'):
            super().__setattr__(name, value)
        else:
            setattr(self.window, name, value)

    def wait(self):
        wait(self.gui, self.window.runner)

    def do(self, action):
        getattr(self.window, 'action_' + action)()
        self.wait()

    def rows(self):
        model = self.window.model
        return [tuple(self.cell(row, column)
                      for column in range(model.columnCount()))
                for row in range(model.rowCount())]

    def cell(self, row, column, role=None):
        model = self.window.model
        index = model.index(row, column)
        if role is None:
            return model.data(index)
        return model.data(index, role)

    def files(self):
        return [(row[0], row[1]) for row in self.rows()]

    def messages(self):
        return [self.window.messages.item(i).text()
                for i in range(self.window.messages.count())]

    def set_rows(self, *rows):
        self.window.model.set_rows(rows)

    # Show the tab key and select its files of names, or all of them.
    def select(self, key, *names):
        from PySide6.QtCore import QItemSelection, QItemSelectionModel

        self.window.show_tab(key)
        model = self.window.model
        selection = QItemSelection()
        for (i, row) in enumerate(model.visible):
            if not names or row.name in names:
                selection.select(model.index(i, 0), model.index(i, 0))
        self.window.table.selectionModel().select(
            selection, QItemSelectionModel.Select | QItemSelectionModel.Rows)

    # the messages, the file of --files-from is LIST
    def commands(self):
        return [re.sub('--files-from .*', '--files-from LIST', text)
                for text in self.messages()]

    def result(self):
        return self.window.result.text()

    def info(self, key):
        return self.window.info[key].text()

    def enabled(self):
        return {key for (key, action) in self.window.actions.items()
                if action.isEnabled()}


# The windows are hidden at the end: one which is still shown when the
# garbage collector frees it crashes Python.
@pytest.fixture
def window(gui, monkeypatch):
    made = []

    def make(runner=None):
        made.append(Window(gui, monkeypatch, runner))
        return made[-1]

    yield make

    for w in made:
        w.window.hide()


# A vrfdir which runs this Python code instead. The reading of the
# files after each command has only the end, unless reading is False.
def fake(gui, tmp_path, code, reading=True):
    steps = '("info", "list", "status")' if reading else '()'
    script = tmp_path / 'fake-vrfdir'
    script.write_text('import json, sys\n'
                      'if sys.argv[-1] in ' + steps + ':\n'
                      '    print(json.dumps({"event": "end", "exit": 0}))\n'
                      '    sys.exit(0)\n' + code)
    return gui.Runner([sys.executable, str(script)])


def event(kind, **fields):
    line = dict(event=kind, **fields)
    return 'print(json.dumps(%r), flush=True)\n' % line


# a limit of 0 checks one file, the dialog does not offer it
PARTIAL = ['check', '--time-limit', '0']

PROGRESS = dict(title='Checking', files=1, files_total=2, size=5,
                size_total=10, unread=0, elapsed=0.5, left=None, limit=None,
                speed=None, file='a/b.txt', percent=50, done=False)


# the helpers

def test_version_string(gui, monkeypatch):
    with open(os.path.join(SRCDIR, 'src', 'vrfdir-gui'), 'rb') as f:
        digest = hashlib.sha256(f.read()).hexdigest()[:8]
    monkeypatch.setattr(gui, 'VERSION', '1.2.3+git')
    assert gui.version_string() == '1.2.3+git.' + digest

    monkeypatch.setattr(gui, '__file__', os.path.join(SRCDIR, 'no-such'))
    assert gui.version_string() == '1.2.3+git.nohash'

    monkeypatch.setattr(gui, 'VERSION', '1.2.3')
    assert gui.version_string() == '1.2.3'


@pytest.mark.parametrize('option', ['-V', '--version'])
def test_version_option(gui, capsys, option):
    with pytest.raises(SystemExit) as e:
        gui.main([option])

    assert e.value.code == 0
    assert capsys.readouterr().out == \
        'vrfdir-gui %s\n' % gui.version_string()


def test_find_repo_root(gui, repo):
    assert gui.find_repo_root(str(repo)) == str(repo)
    assert gui.find_repo_root(str(repo / 'dir')) == str(repo)


def test_find_repo_root_without_a_repository(gui, tmp_path):
    # tmp_path is not inside a repository on any test system
    assert gui.find_repo_root(str(tmp_path)) is None


@pytest.mark.parametrize('name, shown', [
    ('a', 'a'),
    ('dir/\xe4', 'dir/\xe4'),
    ('new\nline\r', 'new\\nline\\r'),
    ('bad \udcff', 'bad \\xff'),
])
def test_display_name(gui, name, shown):
    assert gui.display_name(name) == shown


@pytest.mark.skipif(sys.platform == 'win32',
                    reason='Windows has no names which are not UTF-8')
def test_name_to_path(gui):
    assert os.fsencode(gui.name_to_path('\xe4 \udcff')) == b'\xc3\xa4 \xff'


def test_name_to_path_utf8(gui):
    assert gui.name_to_path('dir/\xe4') == 'dir/\xe4'


@pytest.mark.parametrize('value, text', [
    (0, '0 B'), (1023, '1023 B'), (1024, '1.0 KiB'),
    (1048575, '1.0 MiB'), (5 * 1024 ** 3, '5.0 GiB'),
])
def test_format_size(gui, value, text):
    assert gui.format_size(value) == text


def test_format_time(gui):
    assert gui.format_time('2026-01-02T03:04:05Z') == '2026-01-02 03:04:05'
    assert gui.format_time(None) == ''


def test_format_time_in_another_zone(gui, monkeypatch):
    monkeypatch.setattr(gui, 'LOCAL_ZONE', timezone(timedelta(hours=-5)))

    assert gui.format_time('2026-01-02T03:04:05Z') == '2026-01-01 22:04:05'


# the zone of the system, with summer time
@pytest.mark.skipif(sys.platform == 'win32', reason='Windows has no tzset')
def test_format_time_of_the_system(gui, monkeypatch):
    monkeypatch.setattr(gui, 'LOCAL_ZONE', None)
    with monkeypatch.context() as m:
        m.setenv('TZ', 'EET-2EEST,M3.5.0/3,M10.5.0/4')
        time.tzset()
        winter = gui.format_time('2026-01-02T03:04:05Z')
        summer = gui.format_time('2026-07-02T03:04:05Z')
    time.tzset()

    assert (winter, summer) == ('2026-01-02 05:04:05', '2026-07-02 06:04:05')


# the system cannot tell the local time of it
@pytest.mark.parametrize('error', [OSError, OverflowError, ValueError])
def test_format_time_which_cannot_be_converted(gui, monkeypatch, error):
    class Broken(datetime):
        def astimezone(self, zone=None):
            raise error()

    monkeypatch.setattr(gui, 'datetime', Broken)

    assert gui.format_time('1601-01-02T03:04:05Z') == \
        '1601-01-02 03:04:05 UTC'


@pytest.mark.parametrize('secs, text', [(3, '3s'), (63, '1m03s'),
                                        (5220, '1h27m')])
def test_format_duration(gui, secs, text):
    assert gui.format_duration(secs) == text


@pytest.mark.parametrize('command, code, text', [
    ('check', 0, 'All checksums match'),
    ('export', 0, 'Done'),
    ('refresh', 0, 'Repository refreshed'),
    ('status', 1, 'Differences found'),
    ('check', 2, 'Corruption found'),
    ('add', 1, 'New files not added'),
    ('add', 3, 'Error'),
    ('add', 64, 'Wrong command line, this is a bug in vrfdir-gui'),
    ('check', 130, 'Cancelled'),
    ('check', 7, 'Ended with exit code 7'),
])
def test_describe(gui, command, code, text):
    assert gui.describe(command, code) == text


@pytest.mark.parametrize('count, text', [(0, '0 files'), (1, '1 file'),
                                         (2, '2 files')])
def test_plural(gui, count, text):
    assert gui.plural(count, 'file') == text


def test_progress_text(gui):
    assert gui.progress_text(PROGRESS) == \
        'Checking: %p% (1/2 files, 5 B of 10 B)'
    assert gui.progress_text(dict(PROGRESS, limit=60)) == \
        'Checking: %p% (1 files, 5 B)'
    assert gui.progress_text(dict(PROGRESS, left=3.5)) == \
        'Checking: %p% (1/2 files, 5 B of 10 B, 3s left)'
    assert gui.progress_text(dict(PROGRESS, speed=2048, left=3.5)) == \
        'Checking: %p% (1/2 files, 5 B of 10 B, 2.0 KiB/s, 3s left)'
    assert gui.progress_text(dict(PROGRESS, limit=60, left=59)) == \
        'Checking: %p% (1 files, 5 B, 59s left)'


# the runner

def run(gui, runner, args, cwd):
    events = []
    finished = []
    runner.event.connect(events.append)
    runner.finished.connect(lambda code, problem:
                            finished.append((code, problem)))

    runner.start(args, str(cwd))
    assert runner.running()
    wait(gui, runner)

    return (events, finished)


def test_runner(gui, repo):
    (events, finished) = run(gui, gui.Runner(), ['status'], repo)

    assert events == [{'event': 'end', 'exit': 0}]
    assert finished == [(0, '')]


def test_runner_one_command_at_a_time(gui, tmp_path):
    runner = fake(gui, tmp_path, 'sys.stdin.readline()\n' +
                  event('end', exit=130))
    runner.start([], str(tmp_path))

    with pytest.raises(AssertionError):
        runner.start([], str(tmp_path))

    runner.cancel()
    wait(gui, runner)


# a crash: no end, the stacktrace on stderr
def test_runner_without_an_end(gui, tmp_path):
    runner = fake(gui, tmp_path, event('file', code='C', name='a') +
                  'sys.exit("Traceback: a bug")\n')

    (events, finished) = run(gui, runner, ['check'], tmp_path)

    assert events == [{'event': 'file', 'code': 'C', 'name': 'a'}]
    assert finished == [(1, 'vrfdir ended without a result (exit code 1)'
                         '\nTraceback: a bug')]


def test_runner_output_which_is_not_json(gui, tmp_path):
    # bytes, print() on Windows writes \r\n and the code page
    runner = fake(gui, tmp_path, 'sys.stdout.buffer.write('
                  'b"garbage \\xc3\\xa4\\n[1]\\n{}\\n")\n'
                  'sys.stdout.flush()\n' + event('end', exit=0))

    (events, finished) = run(gui, runner, ['check'], tmp_path)

    assert events == [{'event': 'end', 'exit': 0}]
    assert finished == [(0, 'vrfdir ended without a result (exit code 0), '
                         'it wrote: garbage \xe4\n[1]\n{}\n')]


def test_runner_cancel(gui, tmp_path):
    runner = fake(gui, tmp_path, 'line = sys.stdin.readline()\n' +
                  event('message', level='error', text='interrupted') +
                  'assert line == "cancel\\n"\n' + event('end', exit=130) +
                  'sys.exit(130)\n')

    events = []
    runner.event.connect(events.append)
    runner.start(['check'], str(tmp_path))
    runner.cancel()
    wait(gui, runner)

    assert events[-1] == {'event': 'end', 'exit': 130}


def test_runner_cancel_when_nothing_runs(gui):
    gui.Runner().cancel()


# vrfdir is ending, its stdin is closed
def test_runner_cancel_after_the_end(gui, tmp_path):
    runner = fake(gui, tmp_path, 'import time\nsys.stdin.close()\n' +
                  event('end', exit=0) + 'time.sleep(0.5)\n')
    finished = []
    runner.finished.connect(lambda code, problem:
                            finished.append((code, problem)))
    runner.start([], str(tmp_path))
    runner.process.waitForReadyRead(-1)

    runner.cancel()

    wait(gui, runner)
    assert finished == [(0, '')]


# killed, also without an end
@pytest.mark.skipif(sys.platform == 'win32', reason='no signals on Windows')
def test_runner_crash(gui, tmp_path):
    runner = fake(gui, tmp_path, 'import os, signal\n'
                  'os.kill(os.getpid(), signal.SIGKILL)\n')

    (events, finished) = run(gui, runner, ['check'], tmp_path)

    assert events == []
    assert finished == [(3, 'vrfdir ended without a result (it crashed)')]


def test_runner_last_line_without_a_newline(gui, tmp_path):
    runner = fake(gui, tmp_path, 'sys.stdout.write(json.dumps('
                  '{"event": "end", "exit": 0}))\n')

    (events, finished) = run(gui, runner, ['check'], tmp_path)

    assert events == [{'event': 'end', 'exit': 0}]
    assert finished == [(0, '')]


# vrfdir runs in the directory, the one of the GUI stays
def test_runner_working_directory(gui, tmp_path):
    runner = fake(gui, tmp_path, 'import os\n' +
                  'print(json.dumps({"event": "cwd", "cwd": os.getcwd()}))\n' +
                  event('end', exit=0))
    home = os.getcwd()

    (events, finished) = run(gui, runner, [], tmp_path)

    assert os.path.samefile(events[0]['cwd'], tmp_path)
    assert os.getcwd() == home

    with pytest.raises(FileNotFoundError):
        runner.start([], str(tmp_path / 'missing'))
    assert os.getcwd() == home
    assert not runner.running()


# a QString cannot have the bytes, only the data can have such a name
def test_runner_program_which_is_not_utf8(gui, tmp_path):
    runner = gui.Runner(['/bin\udcff/python3'])

    with pytest.raises(OSError) as e:
        runner.start([], str(tmp_path))

    assert str(e.value) == '/bin\\xff/python3 is not valid UTF-8'
    assert not runner.running()


# the top directory is not given to QProcess as a QString
@pytest.mark.skipif(sys.platform in ('win32', 'darwin'),
                    reason='a name is not bytes there')
def test_repository_which_is_not_utf8(window, tmp_path):
    data = tmp_path / os.fsdecode(b'data \xff')
    write(data / 'a', 'aaaa\n')
    assert vrfdir('init', cwd=data) == 0
    assert vrfdir('add', '.', cwd=data) == 0
    write(data / 'new', 'new\n')
    w = window()

    w.open_directory(str(data))
    w.wait()
    assert w.files() == [('', 'a'), ('?', 'new')]
    w.select('new')
    w.do('add')

    assert w.result() == 'Files added'
    assert w.info('files') == '2'


def test_runner_wait(gui, tmp_path):
    runner = fake(gui, tmp_path, event('end', exit=0))
    runner.wait()

    finished = []
    runner.finished.connect(lambda code, problem:
                            finished.append((code, problem)))
    runner.start([], str(tmp_path))
    runner.wait()
    assert not runner.running()
    assert finished == [(0, '')]

    # nothing is delivered a second time
    gui.app.processEvents()
    assert finished == [(0, '')]


# the names which are not valid UTF-8 are surrogates in the events
def test_runner_name_with_a_surrogate(gui, tmp_path):
    runner = fake(gui, tmp_path, event('file', code='?', name='bad \udcff') +
                  event('end', exit=1) + 'sys.exit(1)\n')

    (events, finished) = run(gui, runner, ['check'], tmp_path)

    assert events[0]['name'] == 'bad \udcff'
    assert finished == [(1, '')]


# the window

def test_window_before_a_directory(window):
    w = window()

    assert w.enabled() == {'open', 'quit'}


def test_open(window, repo):
    w = window()
    w.answers['directory'] = [str(repo / 'dir')]

    w.do('open')

    assert w.root == str(repo)
    assert w.windowTitle() == '%s - vrfdir' % repo
    assert w.info('directory') == str(repo)
    assert w.info('format') == '4'
    assert w.info('files') == '2'
    assert w.info('size') == '10 B'
    assert w.info('checksums') == '2 SHA-256, 0 MD5'
    assert w.info('duplicates') == '0 (0 B)'
    assert w.info('created') == '2026-01-01 00:00:00 by vrfdir test'
    assert w.info('full_check') == 'never'
    assert w.enabled() == {'open', 'reload', 'check', 'upgrade', 'quit'}
    # the files are there without a command
    assert w.result() == 'No differences'
    assert w.files() == [('', 'a'), ('', 'dir/b')]
    assert w.messages() == []
    assert w.dialog.isHidden()


def test_open_cancelled(window):
    w = window()
    w.answers['directory'] = ['']

    w.do('open')

    assert w.directory is None


def test_open_without_a_repository(window, tmp_path):
    w = window()
    w.answers['yes_no'] = [False]

    w.open_directory(str(tmp_path))
    w.wait()

    assert w.root is None
    assert w.info('directory') == '%s (no repository)' % tmp_path
    assert w.enabled() == {'open', 'init', 'quit'}
    assert not (tmp_path / '.vrfdir').exists()


def test_open_and_init(window, tmp_path):
    w = window()
    w.answers['yes_no'] = [True]

    w.open_directory(str(tmp_path))
    w.wait()

    assert w.root == str(tmp_path)
    assert w.result() == 'Repository created'
    assert w.info('files') == '0'
    assert 'check' in w.enabled()


# init in a directory inside another repository fails, nothing changes
def test_init_fails(window, repo):
    w = window()
    w.directory = str(repo / 'dir')

    w.do('init')

    assert w.root is None
    assert w.result() == 'Error'
    assert w.messages()[0] == 'vrfdir init'
    assert w.messages()[1] == ('Error: cannot create the repository: this '
                               'directory is inside the repository in %s'
                               % repo)


# the entries of list and the letters of status in one table, in the
# order of the names
def test_files(window, repo):
    from PySide6.QtCore import Qt

    write(repo / 'new', 'new\n')
    (repo / 'a').unlink()
    w = window()

    w.open_directory(str(repo))
    w.wait()

    assert [row[:3] for row in w.rows()] == [
        ('D', 'a', '5 B'), ('', 'dir/b', '5 B'), ('?', 'new', '')]
    assert w.rows()[1][3] == '2026-01-01 00:00:00'
    assert w.rows()[1][4] == 'never'
    assert w.rows()[1][5].startswith('sha256:')
    assert w.result() == 'Differences found'
    assert w.messages() == []
    assert w.cell(0, 0, Qt.ToolTipRole) == 'the file is deleted'
    assert w.cell(1, 0, Qt.ToolTipRole) is None


# changes made outside of the window are read with Reload
def test_reload(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.add_message('old', 'summary')
    write(repo / 'new', 'new\n')

    w.do('reload')

    assert w.files() == [('', 'a'), ('', 'dir/b'), ('?', 'new')]
    assert w.result() == 'Differences found'
    assert w.messages() == []
    assert w.actions['reload'].shortcut().toString() == 'F5'


def test_reload_keeps_the_view(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()
    click(w, 'Name')
    w.table.selectRow(0)
    w.filter.setText('b')
    w.filter.setText('')
    w.table.selectRow(0)
    write(repo / 'c', 'c\n')

    w.do('reload')

    assert [row[1] for row in w.rows()] == ['dir/b', 'c', 'a']
    assert [row.name for row in w.selected_rows()] == ['dir/b']


# damaged: nothing in the table is known anymore
def test_reload_of_a_damaged_repository(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()
    (repo / '.vrfdir' / 'manifest.json').write_text('garbage')

    w.do('reload')

    assert w.files() == []
    assert w.result() == 'Error'
    assert len(w.messages()) == 1
    assert w.messages()[0].startswith('Error: ')


# a command and the reading after it tell the same error once
def test_error_is_told_once(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()
    (repo / '.vrfdir' / 'manifest.json').write_text('garbage')

    w.do('check')

    assert len(w.messages()) == 2
    assert w.files() == []


# status could not read everything, the rest is shown
def test_reload_with_an_error_of_status(window, gui, tmp_path):
    runner = fake(gui, tmp_path,
                  'if sys.argv[-1] == "status":\n' +
                  '    ' + event('file', code='?', name='new') +
                  '    ' + event('message', level='error', text='unreadable') +
                  '    ' + event('end', exit=3) +
                  '    sys.exit(3)\n' + event('end', exit=0),
                  reading=False)
    w = window(runner)
    w.root = str(tmp_path)

    w.do('reload')

    assert w.files() == [('?', 'new')]
    assert w.messages() == ['Error: unreadable']
    assert w.result() == 'Error'


# the table stays as it was, and nothing is tried again
@pytest.mark.parametrize('code, result', [
    ('sys.exit("Traceback: a bug")\n', 'vrfdir failed'),
    (event('end', exit=130) + 'sys.exit(130)\n', 'Cancelled'),
])
def test_reload_which_does_not_end(window, gui, tmp_path, code, result):
    w = window(fake(gui, tmp_path, code, reading=False))
    w.root = str(tmp_path)
    w.set_rows(gui.Row('old'))

    w.do('reload')

    assert w.files() == [('', 'old')]
    assert w.result() == result
    assert len(w.messages()) == 1
    assert w.window.reading is None
    assert 'reload' in w.enabled()


# the cancel comes when the step is already done
def test_cancel_of_a_reload(window, gui, tmp_path):
    runner = fake(gui, tmp_path, 'sys.stdin.readline()\n' +
                  event('end', exit=0), reading=False)
    w = window(runner)
    w.root = str(tmp_path)

    w.action_reload()
    assert w.enabled() == {'quit'}
    assert w.dialog.label.text() == 'Reading the files…'
    w.dialog.cancel_button.click()
    w.wait()

    assert w.result() == 'Cancelled'
    assert w.messages() == ['Warning: the files were not read, press F5 to '
                            'read them']
    assert w.dialog.isHidden()


def test_close_during_a_reload(window, gui, tmp_path):
    from PySide6.QtGui import QCloseEvent

    runner = fake(gui, tmp_path, 'sys.stdin.readline()\n' +
                  event('end', exit=130) + 'sys.exit(130)\n', reading=False)
    w = window(runner)
    w.root = str(tmp_path)
    w.action_reload()

    close = QCloseEvent()
    w.closeEvent(close)

    # no question, and nothing runs after it
    assert close.isAccepted()
    assert w.asked == []
    assert not w.runner.running()


def test_filter(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()

    w.filter.setText('DIR')
    assert [row[1] for row in w.rows()] == ['dir/b']

    w.filter.setText('')
    assert [row[1] for row in w.rows()] == ['a', 'dir/b']


def test_sort(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()

    # at the start the table is already sorted by the name
    click(w, 'Name')
    assert [row[1] for row in w.rows()] == ['dir/b', 'a']
    click(w, 'Name')
    assert [row[1] for row in w.rows()] == ['a', 'dir/b']


# the selected files stay selected when the table is sorted or filtered
def test_selection_stays(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.table.selectRow(1)

    click(w, 'Name')
    click(w, 'Name')
    assert [row.name for row in w.selected_rows()] == ['dir/b']

    w.filter.setText('b')
    assert [row.name for row in w.selected_rows()] == ['dir/b']

    w.filter.setText('a')
    assert w.selected_rows() == []


def test_scroll_stays(window, gui):
    w = window()
    w.show()
    w.set_rows(*[gui.Row('%03d' % i) for i in range(200)])
    gui.app.processEvents()
    w.table.verticalScrollBar().setValue(100)

    click(w, 'Name')
    gui.app.processEvents()

    assert w.model.visible[w.table.rowAt(0)].name == '100'
    w.close()


def test_new_rows_with_a_filter(window, gui):
    w = window()
    w.filter.setText('x')

    w.set_rows(gui.Row('a'), gui.Row('x'))

    assert [row[1] for row in w.rows()] == ['x']


def tab_titles(w):
    return [w.tabs.tabText(i) for i in range(w.tabs.count())]


# the rows of the tab key, without changing the current one
def tab_files(w, key):
    model = w.models[key]
    return [(model.data(model.index(i, 0)), model.data(model.index(i, 1)))
            for i in range(model.rowCount())]


# the changed files and the new ones also have a tab of their own
def test_tabs(window, repo):
    write(repo / 'new', 'new\n')
    write(repo / 'dir' / 'other', 'other\n')
    (repo / 'a').unlink()
    os.utime(repo / 'dir' / 'b', (1767312000, 1767312000))
    w = window()

    w.open_directory(str(repo))
    w.wait()

    assert tab_titles(w) == ['All files (4)', 'Changed (2)', 'New (2)',
                             'Corrupt (0)']
    assert tab_files(w, 'all') == [('D', 'a'), ('M', 'dir/b'),
                                   ('?', 'dir/other'), ('?', 'new')]
    assert tab_files(w, 'changed') == [('D', 'a'), ('M', 'dir/b')]
    assert tab_files(w, 'new') == [('?', 'dir/other'), ('?', 'new')]

    # the filter is for every tab, the titles count all the files
    w.filter.setText('dir')
    assert tab_files(w, 'changed') == [('M', 'dir/b')]
    assert tab_files(w, 'new') == [('?', 'dir/other')]
    assert tab_titles(w) == ['All files (4)', 'Changed (2)', 'New (2)',
                             'Corrupt (0)']


# refresh does not change a file which is corrupt, it is only in the
# tab of the corrupt files
def test_tabs_of_a_corrupt_file(window, gui):
    w = window()

    w.window.set_rows([gui.Row('a', code='C'),
                       gui.Row('b', code='M', change='time')])

    assert tab_files(w, 'all') == [('C', 'a'), ('M', 'b')]
    assert tab_files(w, 'changed') == [('M', 'b')]
    assert tab_files(w, 'new') == []
    assert tab_files(w, 'corrupt') == [('C', 'a')]
    assert tab_titles(w) == ['All files (2)', 'Changed (1)', 'New (0)',
                             'Corrupt (1)']


# the tab of the corrupt files has only its text, Check is for all the
# files and not for the selected ones
def test_panel_of_the_corrupt_files(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()
    panel = w.panels['corrupt']
    assert panel.count is None
    assert panel.text.text() == w.gui.TAB_TEXTS['corrupt'][1]

    write(repo / 'a', 'xxxx\n')
    w.do('check')
    assert tab_files(w, 'corrupt') == [('C', 'a')]
    assert panel.text.text() == w.gui.TAB_TEXTS['corrupt'][0]
    w.select('corrupt')
    assert w.make_context_menu().isEmpty()


def test_show_tab(window, gui):
    w = window()

    for (key, index) in (('corrupt', 3), ('new', 2), ('changed', 1),
                         ('all', 0)):
        w.menu_actions['show_' + key].trigger()
        assert w.tabs.currentIndex() == index
        assert w.current_key() == key
        assert w.table is w.tables[key]
        assert w.model is w.models[key]


# each tab has its own selection and its own order
def test_tabs_keep_their_view(window, gui):
    w = window()
    w.window.set_rows([gui.Row('a', code='?'), gui.Row('b'),
                       gui.Row('c', code='?')])

    w.show_tab('new')
    w.table.selectRow(1)
    click(w, 'Name')
    assert [row[1] for row in w.rows()] == ['c', 'a']

    w.show_tab('all')
    assert [row[1] for row in w.rows()] == ['a', 'b', 'c']
    assert w.selected_rows() == []
    w.menu_actions['select_all'].trigger()
    assert len(w.selected_rows()) == 3

    w.show_tab('new')
    assert [row.name for row in w.selected_rows()] == ['c']
    assert [row[1] for row in w.rows()] == ['c', 'a']


# the sort menu shows and changes the order of the current tab
def test_sort_menu_of_the_tabs(window, gui):
    from PySide6.QtCore import Qt

    w = window()
    w.window.set_rows([gui.Row('a', code='?'), gui.Row('b', code='?')])

    def checked():
        return [a.text() for group in (w.sort_columns, w.sort_orders)
                for a in group.actions() if a.isChecked()]

    w.show_tab('new')
    click(w, 'Name')
    assert checked() == ['Name', '&Descending']

    # the order of another tab does not change the menu
    w.show_tab('all')
    assert checked() == ['Name', '&Ascending']
    w.tables['new'].horizontalHeader().setSortIndicator(
        gui_column(w, 'Size'), Qt.AscendingOrder)
    assert checked() == ['Name', '&Ascending']

    w.show_tab('new')
    assert checked() == ['Size', '&Ascending']
    w.sort_orders.actions()[1].trigger()
    assert w.tables['new'].horizontalHeader().sortIndicatorOrder() == \
        Qt.DescendingOrder
    assert w.tables['all'].horizontalHeader().sortIndicatorOrder() == \
        Qt.AscendingOrder


# a reload keeps the tab, another directory starts from All files
def test_tab_after_reload_and_open(window, repo):
    write(repo / 'new', 'new\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.show_tab('new')

    w.do('reload')
    assert w.current_key() == 'new'
    assert w.files() == [('?', 'new')]

    w.open_directory(str(repo))
    assert w.current_key() == 'all'
    w.wait()


def test_model_headers(gui):
    from PySide6.QtCore import Qt

    model = gui.FilesModel()

    assert model.headerData(1, Qt.Horizontal) == 'Name'
    assert model.headerData(1, Qt.Vertical) is None


# every column both ways, and another column starts ascending
def test_sort_by_clicks(window, gui):
    from PySide6.QtCore import Qt

    w = window()
    w.set_rows(gui.Row('a', size=2, mtime='2026-01-02T00:00:00Z'),
               gui.Row('b', size=1, mtime='2026-01-03T00:00:00Z'),
               gui.Row('c', size=3, mtime='2026-01-01T00:00:00Z'))
    header = w.table.horizontalHeader()

    def names():
        return ''.join(row[1] for row in w.rows())

    # at the start the order of the names
    assert header.sortIndicatorSection() == gui_column(w, 'Name')
    assert header.sortIndicatorOrder() == Qt.AscendingOrder

    seen = []
    for title in ('Name', 'Name', 'Name', 'Size', 'Size', 'Modified',
                  'Modified', 'Name'):
        click(w, title)
        seen.append(names())

    assert seen == ['cba', 'abc', 'cba', 'bac', 'cab', 'cab', 'bac', 'abc']


def gui_column(w, title):
    return w.gui.COLUMNS.index(title)


# A real click on the title of a column, QtTest is not everywhere
def click(w, title):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    w.show()
    w.gui.app.processEvents()
    header = w.table.horizontalHeader()
    column = gui_column(w, title)
    # the middle, the edges resize
    position = QPointF(header.sectionViewportPosition(column) +
                       header.sectionSize(column) / 2, header.height() / 2)
    on_screen = header.viewport().mapToGlobal(position)
    for (kind, buttons) in ((QEvent.MouseButtonPress, Qt.LeftButton),
                            (QEvent.MouseButtonRelease, Qt.NoButton)):
        QApplication.sendEvent(header.viewport(), QMouseEvent(
            kind, position, on_screen, Qt.LeftButton, buttons,
            Qt.NoModifier))
    w.gui.app.processEvents()


# the units of vrfdir info, sorted by the bytes
def test_sizes(window, gui):
    from PySide6.QtCore import Qt

    w = window()
    w.set_rows(gui.Row('big', size=3 * 1024 ** 2), gui.Row('small', size=900),
               gui.Row('middle', size=2048), gui.Row('new', code='?'))
    column = gui_column(w, 'Size')

    click(w, 'Size')

    assert [(row[1], row[column]) for row in w.rows()] == [
        ('new', ''), ('small', '900 B'), ('middle', '2.0 KiB'),
        ('big', '3.0 MiB')]
    assert w.cell(0, column, Qt.ToolTipRole) is None
    assert w.cell(3, column, Qt.ToolTipRole) == '3145728 bytes'


def widths(w):
    return [w.table.columnWidth(column)
            for column in range(w.model.columnCount())]


def test_columns(window, gui, repo):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QHeaderView

    w = window()
    w.show()
    w.open_directory(str(repo))
    w.wait()
    header = w.table.horizontalHeader()
    checksum = gui_column(w, 'Checksum')
    name = gui_column(w, 'Name')

    assert all(header.sectionResizeMode(column) == QHeaderView.Interactive
               for column in range(w.model.columnCount()))
    # all of the checksum is visible
    font = w.cell(0, checksum, Qt.FontRole)
    assert (w.table.columnWidth(checksum) >
            QFontMetrics(font).horizontalAdvance(w.rows()[0][checksum]))

    # the name follows the window, which is made wide enough for all
    # the columns, as the fonts differ between the systems
    others = sum(widths(w)) - widths(w)[name]
    wide = others + gui.NAME_WIDTH + 200
    w.resize(wide, 800)
    gui.app.processEvents()
    before = widths(w)
    w.resize(wide + 300, 800)
    gui.app.processEvents()
    after = widths(w)
    assert after[name] > before[name]
    assert after[checksum] == before[checksum]
    assert sum(after) == w.table.viewport().width()

    # until the user has resized a column
    header.resizeSection(checksum, 200)
    w.resize(wide + 100, 800)
    gui.app.processEvents()
    assert widths(w)[name] == after[name]

    # the widths stay when the files are read again
    w.do('reload')
    assert widths(w)[checksum] == 200
    assert widths(w)[name] == after[name]
    w.close()


def test_columns_of_a_narrow_window(window, gui):
    w = window()
    w.show()
    w.resize(500, 500)
    gui.app.processEvents()

    assert w.table.columnWidth(gui_column(w, 'Name')) == gui.NAME_WIDTH
    w.close()


def test_sort_by_the_letters(window, repo):
    write(repo / 'new', 'new\n')
    (repo / 'dir' / 'b').unlink()
    w = window()
    w.open_directory(str(repo))
    w.wait()

    click(w, '')

    assert [row[0] for row in w.rows()] == ['', '?', 'D']


def menus(w):
    return {title: [a.text() for a in menu.actions() if not a.isSeparator()]
            for (title, menu) in w.menus.items()}


def test_menus(window):
    w = window()

    assert [a.text() for a in w.menuBar().actions()] == list(w.menus)
    assert menus(w) == {
        '&File': ['Open…', 'Open &Recent', 'Init', 'Quit'],
        '&Edit': ['Copy &Name', 'Copy &Checksum', 'Select &All', '&Find'],
        '&Repository': ['Check…', 'Upgrade'],
        '&View': ['Reload', '&All Files', '&Changed', '&New', 'C&orrupt',
                  '&Sort By'],
        '&Help': ['&About vrfdir-gui', 'About &Qt'],
    }
    shortcuts = {key: a.shortcut().toString()
                 for (key, a) in w.menu_actions.items()}
    assert shortcuts['find'] == 'Ctrl+F'
    assert shortcuts['copy_name'] == 'Ctrl+C'
    assert [shortcuts['show_' + key] for key in ('all', 'changed', 'new')] \
        == ['Ctrl+1', 'Ctrl+2', 'Ctrl+3']


def test_sort_menu(window, gui):
    w = window()
    w.set_rows(gui.Row('a', size=2), gui.Row('b', size=1))

    def checked():
        return [a.text() for group in (w.sort_columns, w.sort_orders)
                for a in group.actions() if a.isChecked()]

    def choose(group, text):
        (a,) = [a for a in group.actions() if a.text() == text]
        a.trigger()

    assert checked() == ['Name', '&Ascending']

    choose(w.sort_columns, 'Size')
    assert [row[1] for row in w.rows()] == ['b', 'a']
    choose(w.sort_orders, '&Descending')
    assert [row[1] for row in w.rows()] == ['a', 'b']
    choose(w.sort_columns, 'Name')
    assert [row[1] for row in w.rows()] == ['b', 'a']
    choose(w.sort_orders, '&Ascending')
    assert [row[1] for row in w.rows()] == ['a', 'b']
    assert w.sort_columns.actions()[0].text() == 'Status'

    # the menu follows the titles
    click(w, 'Size')
    assert checked() == ['Size', '&Ascending']


def test_copy(window, gui):
    clipboard = gui.app.clipboard()
    w = window()
    w.set_rows(gui.Row('a', checksum='sha256:1'), gui.Row('new\nline'))
    clipboard.setText('before')

    # nothing selected, the clipboard stays
    w.menu_actions['copy_name'].trigger()
    assert clipboard.text() == 'before'

    w.menu_actions['select_all'].trigger()
    w.menu_actions['copy_name'].trigger()
    assert clipboard.text() == 'a\nnew\\nline'
    w.menu_actions['copy_checksum'].trigger()
    assert clipboard.text() == 'sha256:1'


def test_find(window, gui):
    w = window()
    w.show()
    w.filter.setText('abc')

    w.menu_actions['find'].trigger()

    assert w.filter.selectedText() == 'abc'
    assert w.window.focusWidget() is w.window.filter


# Init, Upgrade and Quit are rare, they are only in the menus
def test_toolbar(window, gui):
    from PySide6.QtWidgets import QToolBar

    w = window()
    toolbar = w.window.findChild(QToolBar)

    assert [a.text() for a in toolbar.actions() if not a.isSeparator()] == [
        'Open…', 'Reload', 'Check…']
    assert not toolbar.actions()[-1].isSeparator()


def test_toolbar_icons(window, gui):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QToolBar

    w = window()
    toolbar = w.window.findChild(QToolBar)

    assert toolbar.toolButtonStyle() == Qt.ToolButtonTextUnderIcon
    # also on a system without an icon theme
    for a in toolbar.actions():
        assert a.isSeparator() or not a.icon().isNull(), a.text()


# the icon of the system when it has one, else the one of the style
@pytest.mark.parametrize('found', [True, False])
def test_theme_icon(gui, monkeypatch, found):
    from PySide6.QtGui import QIcon, QPixmap
    from PySide6.QtWidgets import QStyle

    pixmap = QPixmap(8, 8)
    pixmap.fill()
    asked = []

    def from_theme(name):
        asked.append(name)
        if found and name == 'dialog-ok-apply-symbolic':
            return QIcon(pixmap)
        return QIcon()

    class Style:
        def standardIcon(self, which):
            assert which == QStyle.SP_DialogApplyButton
            return 'of the style'

    monkeypatch.setattr(gui.QIcon, 'fromTheme', from_theme)

    icon = gui.theme_icon('check', Style())

    names = ['object-select-symbolic', 'object-select',
             'dialog-ok-apply-symbolic', 'dialog-ok-apply']
    assert asked == (names[:3] if found else names)
    assert (icon == 'of the style') is not found


# the icon of the platform after the names of the themes
def test_theme_icon_of_the_platform(gui, monkeypatch):
    from PySide6.QtGui import QIcon

    asked = []

    def from_theme(name):
        asked.append(name)
        return QIcon()

    class Themed:
        ListAdd = 'of the platform'

    monkeypatch.setattr(gui.QIcon, 'fromTheme', from_theme)
    monkeypatch.setattr(gui.QIcon, 'ThemeIcon', Themed, raising=False)

    gui.theme_icon('add', gui.QApplication.style())

    assert asked == ['list-add-symbolic', 'list-add', 'of the platform']


# every name of ICONS exists in this Qt
def test_icons(gui):
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QStyle

    for (_, member, fallback) in gui.ICONS.values():
        assert hasattr(QStyle, fallback)
        if member is not None and hasattr(QIcon, 'ThemeIcon'):
            assert hasattr(QIcon.ThemeIcon, member)


def test_about_qt(window, gui, monkeypatch):
    shown = []
    monkeypatch.setattr(gui.QMessageBox, 'aboutQt', shown.append)
    w = window()

    w.menu_actions['about_qt'].trigger()

    assert shown == [w.window]


def test_about(gui):
    dialog = gui.AboutDialog(gui.Runner().command)
    fields = dict(dialog.fields)
    printed = subprocess.run([sys.executable, VRFDIR, '--version'],
                             capture_output=True, text=True,
                             encoding='utf-8').stdout

    assert fields['vrfdir-gui'] == gui.version_string()
    assert printed.startswith('vrfdir %s\n' % fields['vrfdir'])
    # the labels of vrfdir --version
    for label in gui.ENVIRONMENT.values():
        assert '  %s:' % label in printed, label
        assert fields[label], label
    assert fields['Qt'] and fields['PySide6']
    assert dialog.problem.isHidden()
    assert 'href="https://github.com/kvalo/vrfdir"' in dialog.links.text()

    dialog.copy_button.click()
    assert gui.app.clipboard().text() == dialog.text()
    assert 'vrfdir-gui: %s\n' % gui.version_string() in dialog.text()


@pytest.mark.parametrize('code, problem', [
    (event('end', exit=0), 'vrfdir did not tell its version'),
    ('sys.exit("Traceback: a bug")\n',
     'vrfdir ended without a result (exit code 1)\nTraceback: a bug'),
])
def test_about_without_the_version(gui, tmp_path, code, problem):
    dialog = gui.AboutDialog(fake(gui, tmp_path, code).command)

    assert dict(dialog.fields)['vrfdir'] == 'unknown'
    assert dialog.problem.text() == problem


def test_about_when_vrfdir_cannot_be_run(gui, tmp_path):
    dialog = gui.AboutDialog([str(tmp_path / 'no-such-program')])

    assert dict(dialog.fields)['vrfdir'] == 'unknown'
    assert dialog.problem.text().startswith('cannot run vrfdir: ')


def test_about_menu(window, gui, monkeypatch):
    shown = []
    monkeypatch.setattr(gui.AboutDialog, 'exec',
                        lambda dialog: shown.append(dialog.windowTitle()))

    window().menu_actions['about'].trigger()

    assert shown == ['About vrfdir-gui']


def test_check_corruption(window, repo):
    write(repo / 'a', 'xxxx\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    assert w.files() == [('', 'a'), ('', 'dir/b')]

    w.do('check')

    assert w.files() == [('C', 'a'), ('', 'dir/b')]
    assert w.messages() == ['vrfdir check', 'C a', '1 file(s) corrupt']
    assert w.result() == 'Corruption found'
    assert w.info('full_check') == '2026-01-01 00:00:00, took 0s'

    # status shows what the check found
    w.do('reload')
    assert w.files() == [('C', 'a'), ('', 'dir/b')]
    assert w.result() == 'Corrupt files found by the last check'
    # nothing to add or refresh
    w.table.selectRow(0)
    assert w.make_context_menu().isEmpty()

    # the repository keeps it, also for another window
    other = window()
    other.open_directory(str(repo))
    other.wait()
    assert other.files() == [('C', 'a'), ('', 'dir/b')]


# a check with a time limit changes the marks of the files it has read
def test_marks_of_checks(window, repo):
    write(repo / 'a', 'xxxx\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.do('check')
    # repaired, with the old time
    write(repo / 'a', 'aaaa\n')

    # the time limit reads only a, the first of the oldest checks
    w.answers['check'] = [PARTIAL]
    write(repo / 'dir' / 'b', 'yyyy\n')
    w.do('check')
    assert w.files() == [('', 'a'), ('', 'dir/b')]

    w.do('check')
    assert w.files() == [('', 'a'), ('C', 'dir/b')]


# edited: the check marks it, but status shows only M with a new time,
# the refresh accepts the file and the mark is gone
def test_mark_is_gone_after_a_refresh(window, repo):
    from PySide6.QtCore import Qt

    write(repo / 'a', 'xxxx\n', stamp=1767312000)
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.do('check')
    assert w.files()[0] == ('M', 'a')
    assert w.cell(0, 0, Qt.ToolTipRole) == w.gui.CODES['time']
    w.answers['refresh'] = ['all']
    w.select('changed')

    w.do('refresh')

    assert tab_files(w, 'all') == [('', 'a'), ('', 'dir/b')]


# when each file was last checked, read again after the check
def test_last_checked(window, repo):
    write(repo / 'new', 'new\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    column = gui_column(w, 'Last checked')

    def checked():
        return [(row[1], row[column]) for row in w.rows()]

    assert checked() == [('a', 'never'), ('dir/b', 'never'), ('new', '')]

    # a limit of 0 checks one file
    w.answers['check'] = [PARTIAL]
    w.do('check')
    assert checked() == [('a', '2026-01-01 00:00:00'),
                         ('dir/b', 'never'), ('new', '')]

    # the never checked before the others
    click(w, 'Last checked')
    assert [row[1] for row in w.rows()] == ['dir/b', 'new', 'a']

    w.do('check')
    assert [row[column] for row in w.rows()].count(
        '2026-01-01 00:00:00') == 2


def test_check_with_a_time_limit(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.answers['check'] = [PARTIAL]

    w.do('check')

    assert w.messages() == ['vrfdir check --time-limit 0',
                            'time limit reached: 1 file(s) not checked']
    assert w.result() == 'All checksums match'
    assert w.info('partial_check') == '2026-01-01 00:00:00, took 0s'
    # one file was checked, the others still have the time of the add
    assert w.info('oldest_check') == '2026-01-01 00:00:00'


def test_add(window, repo):
    write(repo / 'new', 'new\n')
    write(repo / 'other', 'other\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.select('new', 'new')

    w.do('add')

    assert w.commands() == ['vrfdir add --files-from LIST']
    assert w.result() == 'Files added'
    assert w.info('files') == '3'
    assert tab_files(w, 'all') == [('', 'a'), ('', 'dir/b'), ('', 'new'),
                                   ('?', 'other')]
    assert w.files() == [('?', 'other')]


# Select All with a filter adds the files which the filter shows
def test_add_with_a_filter(window, repo):
    write(repo / 'new' / 'c', 'c\n')
    write(repo / 'new' / 'd', 'd\n')
    write(repo / 'e', 'e\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.filter.setText('new/')
    w.select('new')
    w.panels['new'].select_all.click()
    assert w.panels['new'].count.text() == '2 of 2 selected'

    w.do('add')

    assert w.info('files') == '4'
    w.filter.setText('')
    assert w.files() == [('?', 'e')]


# the names go in a file of their own, also names which the command
# line would not take
def test_add_names_of_any_kind(window, repo):
    names = ['-new', 'with space', 'percent %s', 'ä']
    if sys.platform != 'win32':
        names.append('new\nline')
    for name in names:
        write(repo / name, 'x\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.select('new')

    w.do('add')

    assert w.result() == 'Files added'
    assert w.info('files') == str(2 + len(names))
    assert tab_titles(w) == ['All files (%d)' % (2 + len(names)),
                             'Changed (0)', 'New (0)', 'Corrupt (0)']


def test_add_many_files(window, repo):
    for i in range(3000):
        write(repo / 'many' / ('file-with-a-long-name-%04d' % i), 'x\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.select('new')

    w.do('add')

    assert w.result() == 'Files added'
    assert w.info('files') == '3002'


def test_list_file(gui, tmp_path, monkeypatch):
    monkeypatch.setattr(gui.tempfile, 'tempdir', str(tmp_path))
    # A name which is not valid UTF-8 has its bytes. On Windows it is a
    # lone surrogate of UTF-16, the only kind of such a name there.
    if sys.platform == 'win32':
        (odd, odd_bytes) = ('x\udced\udcb2\udc80', b'x\xed\xb2\x80')
    else:
        (odd, odd_bytes) = ('x\udcff', b'x\xff')

    path = gui.write_list(['a', 'dir/b', 'new\nline', odd])

    assert os.path.dirname(path) == str(tmp_path)
    with open(path, 'rb') as f:
        assert f.read() == b'a\0dir/b\0new\nline\0' + odd_bytes + b'\0'


# the file of the names is removed after the command
def test_list_file_is_removed(window, repo, gui, tmp_path, monkeypatch):
    temp = tmp_path / 'temp'
    temp.mkdir()
    monkeypatch.setattr(gui.tempfile, 'tempdir', str(temp))
    write(repo / 'new', 'new\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.select('new')

    w.action_add()
    assert w.list_file is not None
    assert os.listdir(temp) == [os.path.basename(w.list_file)]
    w.wait()

    assert w.list_file is None
    assert os.listdir(temp) == []

    # already gone, nothing to tell
    w.list_file = str(temp / 'gone')
    w.remove_list()
    assert w.list_file is None


def test_list_file_cannot_be_written(window, repo, gui, tmp_path,
                                     monkeypatch):
    monkeypatch.setattr(gui.tempfile, 'tempdir', str(tmp_path / 'missing'))
    write(repo / 'new', 'new\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.select('new')

    w.do('add')

    assert w.messages()[0].startswith(
        'Error: cannot write the list of the files: ')
    assert w.result() == 'Error'
    assert w.info('files') == '2'
    assert not w.runner.running()


def test_list_file_when_vrfdir_cannot_be_run(window, repo, gui, tmp_path,
                                             monkeypatch):
    temp = tmp_path / 'temp'
    temp.mkdir()
    monkeypatch.setattr(gui.tempfile, 'tempdir', str(temp))
    write(repo / 'new', 'new\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.select('new')
    w.runner.command = [str(tmp_path / 'no-such-vrfdir')]

    w.do('add')

    assert w.result() == 'Error'
    assert w.list_file is None
    assert os.listdir(temp) == []


def test_add_from_the_context_menu(window, repo):
    write(repo / '-new', 'new\n')
    write(repo / 'other', 'other\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.select('new', '-new')

    menu = w.make_context_menu()
    assert [a.text() for a in menu.actions()] == ['Add 1 file(s)']
    menu.actions()[0].trigger()
    w.wait()

    assert w.commands()[0] == 'vrfdir add --files-from LIST'
    assert w.info('files') == '3'
    assert w.files() == [('?', 'other')]


# add adds nothing while added files have changed
@pytest.mark.parametrize('answer, tab', [(True, 'changed'), (False, 'new')])
@pytest.mark.parametrize('deleted, text', [
    (['a'], '1 file which was added before has changed or is deleted'),
    (['a', 'dir/b'],
     '2 files which were added before have changed or are deleted'),
])
def test_add_refused(window, repo, answer, tab, deleted, text):
    write(repo / 'new', 'new\n')
    for name in deleted:
        (repo / name).unlink()
    w = window()
    w.dialog.delay = 0
    w.open_directory(str(repo))
    w.wait()
    w.answers['yes_no'] = [answer]
    w.select('new')
    shown = []
    ask = w.window.ask_yes_no

    def ask_yes_no(*args):
        shown.append(w.dialog.isVisible())
        return ask(*args)

    w.window.ask_yes_no = ask_yes_no

    w.do('add')

    assert w.asked == [('yes_no', 'New files not added',
                        'The new files were not added, because %s. Look at '
                        'the changed files first?' % text)]
    assert shown == [False]
    assert w.result() == 'New files not added'
    assert w.current_key() == tab
    assert w.info('files') == '2'


# nothing is selected, nothing to do
@pytest.mark.parametrize('action', ['add', 'refresh'])
def test_nothing_selected(window, repo, action):
    write(repo / 'new', 'new\n')
    (repo / 'a').unlink()
    w = window()
    w.open_directory(str(repo))
    w.wait()

    w.do(action)

    assert w.messages() == []
    assert w.asked == []
    assert w.info('files') == '2'


def test_refresh(window, repo):
    (repo / 'a').unlink()
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.answers['refresh'] = ['all']
    w.select('changed')

    w.do('refresh')

    assert [(kind, [row.name for row in rows])
            for (kind, rows) in w.asked] == [('refresh', ['a'])]
    assert tab_files(w, 'all') == [('', 'dir/b')]
    assert w.commands() == ['vrfdir refresh --files-from LIST', 'D a',
                            '1 file(s) removed, 0 file(s) updated']
    assert w.result() == 'Repository refreshed'
    assert w.info('files') == '1'


def test_refresh_only_the_times(window, repo):
    os.utime(repo / 'a', (1767312000, 1767312000))
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.answers['refresh'] = ['times']
    w.select('changed')

    w.do('refresh')

    assert w.commands() == [
        'vrfdir refresh --times-only --files-from LIST', 'M a',
        '1 file(s) got a new modification time']
    assert tab_files(w, 'all') == [('', 'a'), ('', 'dir/b')]


def test_refresh_cancelled(window, repo):
    (repo / 'a').unlink()
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.answers['refresh'] = [None]
    w.select('changed')

    w.do('refresh')

    assert w.messages() == []
    assert w.result() == 'Differences found'
    assert w.info('files') == '2'


# the file was put back before the refresh
def test_refresh_nothing_to_do(window, repo):
    os.utime(repo / 'a', (1767312000, 1767312000))
    w = window()
    w.open_directory(str(repo))
    w.wait()
    os.utime(repo / 'a', (1767225600, 1767225600))
    w.answers['refresh'] = ['all']
    w.select('changed')

    w.do('refresh')

    assert w.result() == 'Repository refreshed'
    assert w.files() == []


def test_refresh_from_the_context_menu(window, repo):
    (repo / 'a').unlink()
    (repo / 'dir' / 'b').unlink()
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.answers['refresh'] = ['all']
    w.select('changed', 'dir/b')

    menu = w.make_context_menu()
    assert [a.text() for a in menu.actions()] == ['Refresh 1 file(s)…']
    menu.actions()[0].trigger()
    w.wait()

    assert w.commands()[0] == 'vrfdir refresh --files-from LIST'
    assert w.info('files') == '1'
    assert w.files() == [('D', 'a')]


# the button of the tab is the action, enabled when files are selected
def test_panels(window, repo):
    write(repo / 'new', 'new\n')
    (repo / 'a').unlink()
    w = window()
    w.open_directory(str(repo))
    w.wait()

    for (key, action) in (('new', 'add'), ('changed', 'refresh')):
        panel = w.panels[key]
        assert panel.text.text() == w.gui.TAB_TEXTS[key][0]
        assert panel.button.defaultAction() is w.actions[action]
        assert panel.count.text() == '0 of 1 selected'
        assert not w.actions[action].isEnabled()
        assert not panel.button.isEnabled()
        assert panel.select_all.isEnabled()

        w.select(key)
        assert panel.count.text() == '1 of 1 selected'
        assert w.actions[action].isEnabled()
        assert panel.button.isEnabled()

        # not while a command runs
        w.runner.process = object()
        w.update_actions()
        assert not w.actions[action].isEnabled()
        w.runner.process = None

        # the filter hides the file
        w.filter.setText('x')
        assert panel.count.text() == '0 of 0 selected'
        assert not w.actions[action].isEnabled()
        assert not panel.select_all.isEnabled()
        w.filter.setText('')

    # a tab without files says so, its buttons stay but are disabled
    w.window.set_rows([w.gui.Row('a', code='D')])
    w.update_actions()
    panel = w.panels['new']
    assert panel.text.text() == 'No new files.'
    assert panel.count.text() == '0 of 0 selected'
    for widget in (panel.count, panel.select_all, panel.button):
        assert not widget.isHidden()
    assert not panel.select_all.isEnabled()
    assert not panel.button.isEnabled()
    assert w.panels['changed'].select_all.isEnabled()


class Menu:
    def __init__(self, empty):
        self.empty = empty
        self.shown = []

    def isEmpty(self):
        return self.empty

    def exec(self, position):
        self.shown.append(position)


@pytest.mark.parametrize('empty, shown', [(True, 0), (False, 1)])
def test_context_menu(window, monkeypatch, empty, shown):
    w = window()
    menu = Menu(empty)
    monkeypatch.setattr(w.window, 'make_context_menu', lambda: menu)

    w.context_menu(w.table.rect().center())

    assert len(menu.shown) == shown


def test_context_menu_without_a_repository(window, repo):
    w = window()

    assert w.make_context_menu().isEmpty()


def test_context_menu_without_a_selection(window, repo):
    write(repo / 'new', 'new\n')
    w = window()
    w.open_directory(str(repo))
    w.wait()

    assert w.make_context_menu().isEmpty()


# an unchanged file has no letter, there is nothing to do with it
def test_context_menu_of_an_unchanged_file(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()

    w.table.selectRow(0)

    assert w.make_context_menu().isEmpty()


def test_upgrade(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()

    w.do('upgrade')

    assert w.result() == 'Repository is up to date'


# the file events of a command are in the messages
def test_file_event_of_a_command(window):
    w = window()

    w.on_event({'event': 'file', 'code': '?', 'name': 'bad \udcff'})
    w.on_event({'event': 'entry', 'name': 'a'})

    assert w.messages() == ['? bad \\xff']
    assert w.files() == []


def test_info_of_an_old_repository(window, gui):
    w = window()

    w.show_info({'event': 'info', 'format': 1, 'manifest': None,
                 'files': 3, 'size': 2048, 'sha256': 1, 'md5': 2,
                 'foreign': 1, 'duplicates': 1, 'duplicates_size': 1024,
                 'created': None, 'modified': None,
                 'full_check': None, 'partial_check': None,
                 'oldest_check': None, 'env': None})

    assert w.info('format') == '1'
    assert w.info('oldest_check') == 'unknown'
    assert w.info('checksums') == \
        '1 SHA-256, 2 MD5 (run Upgrade), 1 of another system'
    assert w.info('duplicates') == '1 (1.0 KiB)'
    assert w.info('size') == '2.0 KiB'
    assert w.info('created') == 'unknown'
    assert w.info('modified') == 'unknown'


# the events which the window does not need, also of a newer vrfdir
def test_unknown_events(window):
    w = window()

    w.on_event({'event': 'end', 'exit': 0})
    w.on_event({'event': 'something new'})

    assert w.files() == [] and w.messages() == []


def test_warning(window):
    w = window()

    w.on_event({'event': 'message', 'level': 'warning', 'text': 'careful'})

    assert w.messages() == ['Warning: careful']


# Process the events until condition() is true.
def wait_for(gui, condition):
    deadline = time.monotonic() + TIMEOUT
    while not condition():
        assert time.monotonic() < deadline
        gui.app.processEvents()
        time.sleep(0.005)


def press_cancel(dialog):
    dialog.cancel_button.click()


def press_escape(dialog):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    QApplication.sendEvent(
        dialog, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))


def close_dialog(dialog):
    assert not dialog.close()


@pytest.mark.parametrize('stop', [press_cancel, press_escape, close_dialog])
def test_progress_and_cancel(window, gui, tmp_path, stop):
    runner = fake(gui, tmp_path, event('progress', **PROGRESS) +
                  'sys.stdin.readline()\n' +
                  event('message', level='error', text='interrupted') +
                  event('end', exit=130) + 'sys.exit(130)\n')
    w = window(runner)
    w.root = str(tmp_path)
    w.update_actions()
    w.dialog.delay = 0

    w.action_check()
    assert w.enabled() == {'quit'}
    assert w.dialog.isModal()
    assert w.dialog.label.text() == 'Checking…'
    # busy until vrfdir tells how far it is
    assert w.dialog.bar.maximum() == 0

    wait_for(gui, lambda: w.dialog.isVisible() and
             w.dialog.bar.maximum() == 100)
    assert w.dialog.bar.value() == 50
    assert w.dialog.bar.format() == 'Checking: %p% (1/2 files, 5 B of 10 B)'
    assert w.dialog.label.text() == 'Checking… a/b.txt'

    stop(w.dialog)
    # it stays until vrfdir has ended
    assert w.dialog.isVisible()
    assert w.dialog.label.text() == 'Cancelling…'
    assert not w.dialog.cancel_button.isEnabled()
    assert w.result() == 'Cancelling…'
    w.wait()

    assert w.dialog.isHidden()
    assert w.result() == 'Cancelled'
    assert w.messages() == ['vrfdir check', 'Error: interrupted']


def test_progress_dialog_shortens_the_name(gui):
    d = gui.ProgressDialog()
    d.begin('Checking…')
    d.show()
    name = 'directory/' * 30 + 'file.txt'

    d.show_progress(dict(PROGRESS, file=name))
    shown = d.label.text()
    assert shown.startswith('Checking… directory/')
    assert '…' in shown[len('Checking…'):]
    assert shown.endswith('file.txt')
    assert len(shown) < len('Checking… ' + name)

    # a name with a byte which is not UTF-8 and one line
    d.show_progress(dict(PROGRESS, file='a\udcffb'))
    assert d.label.text() == 'Checking… a\\xffb'

    # no name in the last event, and while busy
    d.show_progress(dict(PROGRESS, file=None))
    assert d.label.text() == 'Checking…'
    d.show_progress(dict(PROGRESS, file='x'))
    d.busy()
    assert d.label.text() == 'Checking…'

    # the name is shortened again when the dialog gets wider
    d.show_progress(dict(PROGRESS, file=name))
    before = d.label.text()
    d.resize(d.width() + 300, d.height())
    assert len(d.label.text()) > len(before)

    # no name after the cancel
    d.reject()
    assert d.label.text() == 'Cancelling…'


# also vrfdir saves after the last progress event
def test_progress_when_done(gui):
    dialog = gui.ProgressDialog()
    dialog.show_progress(PROGRESS)
    assert dialog.bar.maximum() == 100

    dialog.show_progress(dict(PROGRESS, done=True))

    assert dialog.bar.maximum() == 0


# one dialog over the command and the reading of the files after it
def test_progress_over_the_reading(window, gui, tmp_path):
    runner = fake(gui, tmp_path, 'if sys.argv[-1] == "list":\n'
                  '    sys.stdin.readline()\n' + event('end', exit=0),
                  reading=False)
    w = window(runner)
    w.root = str(tmp_path)
    w.dialog.delay = 0

    w.action_upgrade()
    assert w.dialog.label.text() == 'Upgrading…'
    wait_for(gui, lambda: w.runner.running() and w.command == 'list')

    assert w.dialog.isVisible()
    assert w.dialog.label.text() == 'Reading the files…'
    w.dialog.cancel_button.click()
    w.wait()
    assert w.dialog.isHidden()


def test_no_progress_for_a_quick_command(window, repo):
    w = window()
    # longer than the test may take
    w.dialog.delay = 10 * TIMEOUT * 1000

    w.open_directory(str(repo))
    assert w.dialog.timer.isActive()
    w.wait()

    assert w.dialog.isHidden()
    assert not w.dialog.timer.isActive()


# the dialog is closed for the question
def test_no_progress_over_the_refresh_question(window, repo, monkeypatch):
    (repo / 'a').unlink()
    w = window()
    w.dialog.delay = 0
    w.open_directory(str(repo))
    w.wait()
    shown = []

    def ask(rows):
        shown.append((w.dialog.isVisible(), w.dialog.timer.isActive(),
                      w.runner.running()))

    monkeypatch.setattr(w.window, 'ask_refresh', ask)
    w.select('changed')

    w.do('refresh')

    assert shown == [(False, False, False)]
    assert w.dialog.isHidden()


# init fails, there is nothing to read after it
def test_progress_is_closed_without_a_repository(window, repo):
    w = window()
    w.dialog.delay = 0
    w.directory = str(repo / 'dir')

    w.do('init')

    assert w.dialog.isHidden()
    assert not w.dialog.timer.isActive()


def test_vrfdir_cannot_be_run(window, gui, tmp_path):
    w = window(gui.Runner([str(tmp_path / 'no-such-program')]))
    w.root = str(tmp_path)

    w.action_check()

    assert w.messages()[0] == 'vrfdir check'
    assert w.messages()[1].startswith('Error: cannot run vrfdir: ')
    assert w.result() == 'Error'
    assert not w.runner.running()
    assert w.dialog.isHidden()
    assert not w.dialog.timer.isActive()


def test_close(window, gui):
    from PySide6.QtGui import QCloseEvent

    w = window()
    close = QCloseEvent()
    w.closeEvent(close)

    assert close.isAccepted()


def test_close_while_running(window, gui, tmp_path):
    from PySide6.QtGui import QCloseEvent

    runner = fake(gui, tmp_path, 'sys.stdin.readline()\n' +
                  event('end', exit=130) + 'sys.exit(130)\n')
    w = window(runner)
    w.root = str(tmp_path)
    w.answers['yes_no'] = [False, True]
    w.action_check()

    close = QCloseEvent()
    w.closeEvent(close)
    assert not close.isAccepted()
    assert w.runner.running()

    close = QCloseEvent()
    w.closeEvent(close)
    assert close.isAccepted()
    assert not w.runner.running()
    assert w.result() == 'Cancelled'

    # no information is read after the close
    gui.app.processEvents()
    assert not w.runner.running()


def test_quit(window):
    w = window()
    w.show()

    w.actions['quit'].trigger()

    assert not w.isVisible()
    assert w.actions['quit'].shortcut().toString() == 'Ctrl+Q'


def test_quit_while_running(window, gui, tmp_path):
    runner = fake(gui, tmp_path, 'sys.stdin.readline()\n' +
                  event('end', exit=130) + 'sys.exit(130)\n')
    w = window(runner)
    w.root = str(tmp_path)
    w.answers['yes_no'] = [False, True]
    w.show()
    w.action_check()

    w.actions['quit'].trigger()
    assert w.isVisible()
    assert w.runner.running()

    w.actions['quit'].trigger()
    assert not w.isVisible()
    assert not w.runner.running()


# the real dialogs, answered without the screen


def test_check_dialog(gui):
    dialog = gui.CheckDialog(None)

    assert dialog.full.isChecked()
    assert dialog.last.text() == 'No full check has been done yet.'
    assert not dialog.hours.isEnabled()
    assert dialog.check_button.isEnabled()
    assert not dialog.check_button.icon().isNull()
    assert dialog.check_button.isDefault()
    assert dialog.arguments() == ['check']

    dialog.partial.setChecked(True)
    assert dialog.hours.isEnabled()
    assert dialog.arguments() == ['check', '--time-limit', '10m']

    dialog.minutes.setValue(0)
    assert not dialog.check_button.isEnabled()
    # a full check needs no time
    dialog.full.setChecked(True)
    assert dialog.check_button.isEnabled()


@pytest.mark.parametrize('hours, minutes, limit', [
    (1, 30, '1h30m'), (2, 0, '2h'), (0, 5, '5m'),
])
def test_check_dialog_limit(gui, repo, hours, minutes, limit):
    dialog = gui.CheckDialog(None)
    dialog.partial.setChecked(True)
    dialog.hours.setValue(hours)
    dialog.minutes.setValue(minutes)

    assert dialog.arguments() == ['check', '--time-limit', limit]
    # vrfdir takes it
    assert vrfdir(*dialog.arguments(), cwd=repo) == 0


def test_check_dialog_with_a_last_full_check(gui):
    dialog = gui.CheckDialog({'time': '2026-01-02T03:04:05Z',
                              'duration': 5220})

    assert dialog.last.text() == \
        'The last full check took 1h27m (2026-01-02 03:04:05).'


@pytest.mark.parametrize('button, answer', [(True, ['check']),
                                            (False, None)])
def test_ask_check(gui, monkeypatch, button, answer):
    def exec_(dialog):
        if button:
            dialog.check_button.click()
        else:
            dialog.reject()
        return dialog.result()

    monkeypatch.setattr(gui.CheckDialog, 'exec', exec_)

    assert gui.MainWindow().ask_check(None) == answer


# the dialog gets the last full check of the repository
def test_check_asks(window, repo):
    w = window()
    w.open_directory(str(repo))
    w.wait()
    w.answers['check'] = [None]

    w.do('check')
    assert w.asked == [('check', None)]
    assert w.info('full_check') == 'never'

    w.do('check')
    w.do('check')
    assert w.asked[-1] == ('check', {'time': '2026-01-01T00:00:00Z',
                                     'duration': 0})


def test_ask_directory(gui, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    monkeypatch.setattr(QFileDialog, 'getExistingDirectory',
                        lambda parent, title, start: start + '/x')

    assert gui.MainWindow().ask_directory('title', '/start') == '/start/x'


@pytest.mark.parametrize('button, answer', [('Yes', True), ('No', False)])
def test_ask_yes_no(gui, monkeypatch, button, answer):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, 'question',
                        lambda parent, title, text:
                        getattr(QMessageBox, button))

    assert gui.MainWindow().ask_yes_no('title', 'text') is answer


# the rows of the codes, size and time are M with that change
def refresh_dialog(gui, *codes):
    def row(i, code):
        if code in ('size', 'time'):
            return gui.Row('file%d' % i, code='M', change=code)
        return gui.Row('file%d' % i, code=code)

    return gui.RefreshDialog([row(i, code)
                              for (i, code) in enumerate(codes)])


def test_refresh_dialog(gui):
    from PySide6.QtCore import Qt

    dialog = refresh_dialog(gui, 'D', 'size', 'size')

    assert dialog.windowTitle() == 'Refresh'
    assert dialog.summary.text() == (
        '2 changed files will be read again and get new checksums. '
        '1 deleted file will be removed from the repository.')
    assert [dialog.files.item(i).text()
            for i in range(dialog.files.count())] == [
        'D  file0', 'M  file1', 'M  file2']
    assert dialog.files.item(0).data(Qt.ToolTipRole) == gui.CODES['D']
    assert dialog.files.item(1).data(Qt.ToolTipRole) == gui.CODES['size']
    assert dialog.warning.text().startswith('Refresh only the changes')
    # only for the files with M and a new time
    assert dialog.times.isHidden()
    assert dialog.refresh_button.isDefault()
    assert not dialog.refresh_button.icon().isNull()
    assert dialog.choice() == 'all'


@pytest.mark.parametrize('code, text', [
    ('size', '1 changed file will be read again and get new checksums.'),
    ('time', '1 changed file will be read again and get new checksums.'),
    ('T', '1 deleted file will be removed from the repository.'),
])
def test_refresh_dialog_of_one_kind(gui, code, text):
    assert refresh_dialog(gui, code).summary.text() == text


def test_refresh_dialog_only_the_times(gui):
    dialog = refresh_dialog(gui, 'time', 'time', 'D')
    assert not dialog.times.isHidden()
    assert dialog.summary.text() == (
        '2 changed files will be read again and get new checksums. '
        '1 deleted file will be removed from the repository.')

    dialog.times.setChecked(True)

    assert dialog.choice() == 'times'
    assert dialog.summary.text() == (
        'The new modification time of 2 files will be stored, the '
        'checksums stay. The other 1 file will not be changed.')

    dialog = refresh_dialog(gui, 'time')
    dialog.times.setChecked(True)
    assert dialog.summary.text() == (
        'The new modification time of 1 file will be stored, the '
        'checksums stay.')


@pytest.mark.parametrize('times, answer', [(False, 'all'), (True, 'times'),
                                           (None, None)])
def test_ask_refresh(gui, monkeypatch, times, answer):
    def exec_(dialog):
        if times is None:
            dialog.reject()
        else:
            dialog.times.setChecked(times)
            dialog.refresh_button.click()
        return dialog.result()

    monkeypatch.setattr(gui.RefreshDialog, 'exec', exec_)

    assert gui.MainWindow().ask_refresh(
        [gui.Row('a', code='M', change='time')]) == answer


def test_main(gui, monkeypatch, repo):
    windows = []

    def exec_(app):
        (w,) = [w for w in app.topLevelWidgets()
                if isinstance(w, gui.MainWindow) and w.isVisible()]
        wait(gui, w.runner)
        windows.append(w)
        w.close()
        return 0

    monkeypatch.setattr(gui.QApplication, 'exec', exec_)

    assert gui.main([str(repo)]) == 0
    assert windows[0].root == str(repo)


def test_main_without_a_directory(gui, monkeypatch):
    monkeypatch.setattr(gui.QApplication, 'exec', lambda app: 0)

    assert gui.main([]) == 0


def test_help(gui, capsys):
    with pytest.raises(SystemExit) as e:
        gui.main(['--help'])

    assert e.value.code == 0
    assert capsys.readouterr().out.startswith('usage: vrfdir-gui ')


def test_events_are_the_ones_of_format_md(gui):
    # every event which the window handles is in FORMAT.md
    with open(os.path.join(SRCDIR, 'doc', 'FORMAT.md')) as f:
        text = f.read()

    for kind in ('file', 'entry', 'summary', 'message', 'progress',
                 'info', 'end'):
        assert '\n    %s ' % kind in text, kind


# a crash of vrfdir is an error in the window
def test_window_when_vrfdir_crashes(window, gui, tmp_path):
    runner = fake(gui, tmp_path, 'sys.exit("Traceback: a bug")\n')
    w = window(runner)
    w.root = str(tmp_path)

    w.do('check')

    assert w.messages() == ['vrfdir check',
                            'Error: vrfdir ended without a result (exit '
                            'code 1)\nTraceback: a bug']
    assert w.result() == 'vrfdir failed'


# the script as a program, without a window
def test_script(gui, monkeypatch, capsys):
    monkeypatch.setattr('sys.argv', ['vrfdir-gui', '--help'])
    monkeypatch.setattr('sys.dont_write_bytecode', True)

    with pytest.raises(SystemExit) as e:
        runpy.run_path(os.path.join(SRCDIR, 'src', 'vrfdir-gui'),
                       run_name='__main__')

    assert e.value.code == 0
    assert capsys.readouterr().out.startswith('usage: vrfdir-gui ')


# the window runs the vrfdir next to it, in the source tree and when
# installed from the package, where both are modules and there is no
# file 'vrfdir'. The script itself is run without it, so that the
# coverage sees the line; tests/package tests a real installation.
def test_vrfdir_next_to_the_gui(gui, monkeypatch):
    assert gui.VRFDIR == VRFDIR

    isfile = os.path.isfile
    monkeypatch.setattr('os.path.isfile',
                        lambda path: path != VRFDIR and isfile(path))
    monkeypatch.setattr('sys.dont_write_bytecode', True)

    module = runpy.run_path(os.path.join(SRCDIR, 'src', 'vrfdir-gui'),
                            run_name='vrfdir_gui')

    assert module['VRFDIR'] == os.path.join(SRCDIR, 'src', 'vrfdir.py')


@pytest.mark.parametrize('path', [
    '/a/b', '/a b/c%d', '/a&b', '/\u00e4\u00f6/\u20ac', '/a\nb',
    pytest.param('/x\udcff\udcfe',
                 marks=pytest.mark.skipif(sys.platform == 'win32',
                                          reason='not valid UTF-8 only '
                                          'on POSIX'))])
def test_encode_path(gui, path):
    text = gui.encode_path(path)

    assert text.isascii()
    assert gui.decode_path(text) == path


def test_recent_settings(gui):
    assert gui.load_recent() == []

    assert gui.save_recent(['/a', '/b'])
    assert gui.load_recent() == ['/a', '/b']

    # more than RECENT_MAX in the file is cut
    assert gui.save_recent(['/%d' % i for i in range(10)])
    assert gui.load_recent() == ['/%d' % i for i in range(gui.RECENT_MAX)]


@pytest.mark.parametrize('value', ['not json', '{"a": 1}', '5',
                                   '[1, "/a", null]'])
def test_recent_damaged(gui, value):
    s = gui.settings()
    s.setValue('recent', value)
    s.sync()

    assert gui.load_recent() in ([], ['/a'])


def test_recent_write_fails(gui, tmp_path):
    # a file where the directory of the settings should be
    (tmp_path / 'settings').write_text('x')

    assert not gui.save_recent(['/a'])


def test_open_remembers(window, gui, repo, tmp_path):
    w = window()
    w.open_directory(str(repo))
    w.wait()

    assert gui.load_recent() == [str(repo)]

    # the second repository is first and the first once
    other = tmp_path / 'other'
    write(other / 'f', 'ffff\n')
    assert vrfdir('init', cwd=other) == 0
    w.open_directory(str(other))
    w.wait()
    w.open_directory(str(repo / 'dir'))
    w.wait()

    assert gui.load_recent() == [str(repo), str(other)]


def test_open_without_repository_not_remembered(window, gui, tmp_path):
    w = window()
    w.answers['yes_no'].append(False)
    w.open_directory(str(tmp_path))

    assert gui.load_recent() == []


def test_recent_limit(window, gui, tmp_path):
    w = window()
    for i in range(gui.RECENT_MAX + 2):
        d = tmp_path / ('r%d' % i)
        write(d / 'f', 'ffff\n')
        assert vrfdir('init', cwd=d) == 0
        w.open_directory(str(d))
        w.wait()

    assert gui.load_recent() == [str(tmp_path / ('r%d' % i)) for i in
                                 range(gui.RECENT_MAX + 1, 1, -1)]


def test_recent_menu(window, gui, repo, tmp_path):
    w = window()
    menu = w.recent_menu

    menu.aboutToShow.emit()
    assert [a.text() for a in menu.actions()] == ['(none)']
    assert not menu.actions()[0].isEnabled()

    gone = tmp_path / 'gone&x'
    gone.mkdir()
    gui.save_recent([str(repo), str(gone)])
    gone.rmdir()
    menu.aboutToShow.emit()
    assert [a.text() for a in menu.actions() if a.text()] == [
        str(repo).replace('&', '&&'), '&Clear List']

    # an item opens its repository
    menu.actions()[0].trigger()
    w.wait()
    assert w.root == str(repo)

    # Clear List empties the list
    menu.aboutToShow.emit()
    menu.actions()[-1].trigger()
    assert gui.load_recent() == []


def test_recent_menu_ampersand(window, gui, tmp_path):
    d = tmp_path / 'a&b'
    d.mkdir()
    gui.save_recent([str(d)])
    w = window()
    w.recent_menu.aboutToShow.emit()

    assert w.recent_menu.actions()[0].text().endswith('a&&b')


def test_recent_cannot_write(window, gui, repo, tmp_path):
    (tmp_path / 'settings').write_text('x')
    w = window()
    w.open_directory(str(repo))
    w.wait()

    assert w.messages()[-1].startswith(
        'Warning: cannot write the settings of vrfdir-gui')

    w.window.messages.clear()
    w.recent_menu.aboutToShow.emit()
    # nothing was ever stored, so nothing to clear
    assert [a.text() for a in w.recent_menu.actions()] == ['(none)']
    w.store_recent([])
    assert len(w.messages()) == 1
