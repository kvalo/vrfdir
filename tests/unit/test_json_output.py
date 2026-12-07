# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later
#
# The output of --json. The black-box tests json-output and
# json-failures have the events of the commands, these the parts
# which depend on the time or which no command can make happen.

import io
import json
import logging
import os
import signal
import sys
import time

import pytest


@pytest.fixture
def json_mode(vrfdir, monkeypatch):
    '''use_json() for one test, everything which it changes is put back
    afterwards.'''

    logger = vrfdir.logger
    handlers = list(logger.handlers)
    propagate = logger.propagate

    monkeypatch.setattr(vrfdir, 'output', vrfdir.output)
    # no thread which reads stdin
    monkeypatch.setattr('sys.stdin', None)
    vrfdir.use_json()

    yield

    logger.handlers[:] = handlers
    logger.propagate = propagate


def events(text):
    return [json.loads(line) for line in text.splitlines()]


@pytest.mark.parametrize('argv, expected', [
    (['-j', 'status'], True),
    (['--json', 'status'], True),
    (['--js', 'status'], True),
    (['--j', 'status'], True),
    (['-dj', 'status'], True),
    (['-jd', 'status'], True),
    (['-d', '-j', 'status'], True),
    (['-V', '-j'], True),
    ([], False),
    (['status'], False),
    (['status', '-j'], False),
    (['add', '--json'], False),
    (['--', '-j'], False),
    (['-d', 'status'], False),
    (['--debug', 'status'], False),
    # not an abbreviation of --json
    (['--', 'status'], False),
    (['--jsonx', 'status'], False),
    (['-x', 'status'], False),
    (['-jx', 'status'], False),
])
def test_json_requested(vrfdir, argv, expected):
    assert vrfdir.json_requested(argv) is expected


def test_use_json(vrfdir, json_mode):
    assert vrfdir.output.json
    assert vrfdir.logger.propagate is False
    assert any(isinstance(handler, vrfdir.JsonLogHandler)
               for handler in vrfdir.logger.handlers)


# the thread which reads stdin for the cancel
def test_use_json_watches_stdin(vrfdir, monkeypatch):
    stdin = io.StringIO('')
    started = []
    monkeypatch.setattr('sys.stdin', stdin)
    monkeypatch.setattr(vrfdir, 'output', vrfdir.output)
    monkeypatch.setattr(vrfdir._thread, 'start_new_thread',
                        lambda function, args: started.append(
                            (function, args)))
    handlers = list(vrfdir.logger.handlers)

    try:
        vrfdir.use_json()
    finally:
        vrfdir.logger.handlers[:] = handlers
        vrfdir.logger.propagate = True

    assert started == [(vrfdir.watch_stdin, (stdin,))]


@pytest.fixture
def interrupts(vrfdir, monkeypatch):
    calls = []
    monkeypatch.setattr(vrfdir._thread, 'interrupt_main', calls.append)
    return calls


@pytest.mark.parametrize('text', ['cancel\n', 'cancel', ' cancel \r\n',
                                  'x\ncancel\nmore\n'])
def test_cancel(vrfdir, interrupts, text):
    vrfdir.watch_stdin(io.StringIO(text))

    assert interrupts == [signal.SIGINT]


@pytest.mark.parametrize('text', ['', '\n', 'x\n', 'cancelled\n',
                                  'CANCEL\n'])
def test_no_cancel(vrfdir, interrupts, text):
    vrfdir.watch_stdin(io.StringIO(text))

    assert interrupts == []


# stdin which cannot be read, as pytest has, ends only the thread
@pytest.mark.parametrize('error', [OSError, ValueError])
def test_stdin_which_cannot_be_read(vrfdir, interrupts, error):
    class Broken:
        def __iter__(self):
            raise error()

    vrfdir.watch_stdin(Broken())

    assert interrupts == []


# a real thread and a real cancel, the same as Ctrl-C
def test_cancel_interrupts_the_main_thread(vrfdir):
    (read_end, write_end) = os.pipe()
    stdin = os.fdopen(read_end, 'r')

    with pytest.raises(KeyboardInterrupt):
        vrfdir._thread.start_new_thread(vrfdir.watch_stdin, (stdin,))
        os.write(write_end, b'cancel\n')
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            time.sleep(0.01)

    os.close(write_end)
    stdin.close()


def test_file_and_summary(vrfdir, json_mode, capsys):
    vrfdir.output.file('corrupt', 'dir/a\nb')
    vrfdir.output.file('size', 'c')
    vrfdir.output.file('time', 'd')
    vrfdir.output.summary('corrupt', '1 file(s) corrupt', corrupt=1)

    assert events(capsys.readouterr().out) == [
        {'event': 'file', 'code': 'C', 'name': 'dir/a\nb'},
        {'event': 'file', 'code': 'M', 'change': 'size', 'name': 'c'},
        {'event': 'file', 'code': 'M', 'change': 'time', 'name': 'd'},
        {'event': 'summary', 'kind': 'corrupt', 'counts': {'corrupt': 1},
         'text': '1 file(s) corrupt'},
    ]


# the output is ASCII, the bytes of a name which are not valid UTF-8
# are escaped surrogates as in manifest.json, Windows has no such names
@pytest.mark.skipif(sys.platform == 'win32', reason='not on Windows')
def test_output_is_ascii(vrfdir, json_mode, capsys):
    name = vrfdir.name_from_json('\xe4 \udcff')
    vrfdir.output.file('unknown', name)

    out = capsys.readouterr().out
    assert out.isascii()
    assert out == '{"event":"file","code":"?","name":"\\u00e4 \\udcff"}\n'


def test_version(vrfdir, json_mode, monkeypatch, capsys):
    monkeypatch.setattr('sys.argv', ['vrfdir', '-j', '-V'])

    with pytest.raises(SystemExit) as e:
        vrfdir.run_command()

    assert e.value.code == vrfdir.EXIT_OK
    (event,) = events(capsys.readouterr().out)
    assert event['event'] == 'version'
    assert event['version'] == vrfdir.version_string()
    assert list(event['env']) == [key for (key, _, _) in
                                  vrfdir.environment_info()]


def test_end_only_once(vrfdir, json_mode, capsys):
    vrfdir.output.end(3)
    vrfdir.output.end(0)

    assert events(capsys.readouterr().out) == [{'event': 'end', 'exit': 3}]


# when stdout cannot be written, the exit code is the result
def test_end_when_stdout_fails(vrfdir, json_mode, monkeypatch):
    class Broken(io.StringIO):
        def write(self, text):
            raise OSError(28, 'No space left on device')

    monkeypatch.setattr('sys.stdout', Broken())

    vrfdir.output.end(3)


def test_end_when_stdout_is_closed(vrfdir, json_mode, monkeypatch):
    stdout = io.StringIO()
    stdout.close()
    monkeypatch.setattr('sys.stdout', stdout)

    vrfdir.output.end(3)


def test_text_output_has_no_end(vrfdir, capsys):
    vrfdir.TextOutput().end(3)

    assert capsys.readouterr().out == ''


@pytest.fixture
def clock(vrfdir, monkeypatch):
    class Clock:
        now = 1000.0

    monkeypatch.setattr(vrfdir.time, 'monotonic', lambda: Clock.now)

    return Clock


# without a terminal, the reader of the JSON is not one
def test_progress(vrfdir, json_mode, clock, capsys):
    m = vrfdir.ProgressMeter('Checking', False, io.StringIO())

    m.update(1, 4, 5, 20, name='a')
    clock.now += vrfdir.PROGRESS_INTERVAL - 0.5
    m.update(2, 4, 10, 20, name='b')
    clock.now += 0.5
    m.update(3, 4, 15, 20, unread=5, name='dir/c')
    clock.now += 0.25
    m.interrupt()
    m.update(4, 4, 20, 20, done=True, unread=5)

    common = {'event': 'progress', 'title': 'Checking', 'files_total': 4,
              'size_total': 20, 'limit': None}
    assert events(capsys.readouterr().out) == [
        dict(common, files=1, size=5, unread=0, elapsed=0.0, left=None,
             speed=None, file='a', percent=25, done=False),
        dict(common, files=3, size=15, unread=5, elapsed=1.0, left=0.5,
             speed=10, file='dir/c', percent=75, done=False),
        dict(common, files=4, size=20, unread=5, elapsed=1.25, left=None,
             speed=12, file=None, percent=100, done=True),
    ]


# A name which is not valid UTF-8 is written as its bytes with the
# surrogates of surrogateescape, as in manifest.json. Windows has no
# such names.
@pytest.mark.skipif(sys.platform == 'win32', reason='names are UTF-16')
def test_progress_name_with_an_invalid_byte(vrfdir, json_mode, clock,
                                            capsys):
    m = vrfdir.ProgressMeter('Checking', False, io.StringIO())

    m.update(1, 4, 5, 20, name='dir/c\udcff')

    assert events(capsys.readouterr().out)[0]['file'] == 'dir/c\udcff'


# with --time-limit the percent is the part of the time or of the data
def test_progress_with_a_limit(vrfdir, json_mode, clock, capsys):
    m = vrfdir.ProgressMeter('Checking', False, io.StringIO(), limit=10)

    m.update(0, 4, 0, 20)
    clock.now += 4
    m.update(1, 4, 15, 20)

    (first, second) = events(capsys.readouterr().out)
    assert (first['percent'], first['limit']) == (0, 10)
    assert (second['percent'], second['elapsed']) == (75, 4.0)
    assert (first['left'], second['left']) == (10, 6.0)


def test_progress_quiet(vrfdir, json_mode, clock, capsys):
    m = vrfdir.ProgressMeter('Checking', True, io.StringIO())

    m.update(1, 4, 5, 20, done=True)

    assert capsys.readouterr().out == ''


# as the meter on a terminal, the work goes on
def test_progress_when_stdout_fails(vrfdir, json_mode, clock, monkeypatch):
    calls = []

    def progress(**fields):
        calls.append(fields)
        raise OSError(28, 'No space left on device')

    monkeypatch.setattr(vrfdir.output, 'progress', progress)
    m = vrfdir.ProgressMeter('Checking', False, io.StringIO())

    m.update(1, 4, 5, 20)
    m.update(4, 4, 20, 20, done=True)

    assert len(calls) == 1
    assert m.quiet


@pytest.fixture
def log(vrfdir, json_mode, monkeypatch):
    monkeypatch.setattr(logging, 'raiseExceptions', False)
    vrfdir.logger.setLevel(logging.DEBUG)
    yield vrfdir.logger
    vrfdir.logger.setLevel(logging.NOTSET)


def test_messages(vrfdir, log, capsys):
    log.error('cannot read %s: %s' % ('a', 'Input/output error'))
    log.warning('a warning')
    log.debug('a debug message')

    (out, err) = capsys.readouterr()
    assert events(out) == [
        {'event': 'message', 'level': 'error',
         'text': 'cannot read a: Input/output error'},
        {'event': 'message', 'level': 'warning', 'text': 'a warning'},
    ]
    assert err == 'Debug: a debug message\n'


# a bug: the message is an event, the stacktrace text on stderr
def test_message_with_a_stacktrace(vrfdir, log, capsys):
    try:
        raise ZeroDivisionError('bug')
    except ZeroDivisionError:
        log.exception('internal error, this is a bug in vrfdir')

    (out, err) = capsys.readouterr()
    assert events(out) == [{'event': 'message', 'level': 'error',
                            'text': 'internal error, this is a bug in '
                            'vrfdir'}]
    assert err.startswith('Traceback (most recent call last):\n')
    assert err.endswith('ZeroDivisionError: bug\n')


# the message which tells that stdout cannot be written is not lost
def test_message_when_stdout_fails(vrfdir, log, monkeypatch, capsys):
    def message(level, text):
        raise OSError(28, 'No space left on device')

    monkeypatch.setattr(vrfdir.output, 'message', message)

    log.error('cannot write the output: No space left on device')
    log.warning('a warning')

    assert capsys.readouterr().err == (
        'Error: cannot write the output: No space left on device\n'
        'Warning: a warning\n')


# like the handlers of logging, never an exception from a message
def test_message_which_fails(vrfdir, log, monkeypatch, capsys):
    handled = []
    monkeypatch.setattr(vrfdir.JsonLogHandler, 'handleError',
                        lambda self, record: handled.append(record))

    log.error('%d', 'not a number')

    assert len(handled) == 1


@pytest.fixture
def main(vrfdir, json_mode, monkeypatch):
    monkeypatch.setattr(logging, 'raiseExceptions', True)
    monkeypatch.setattr(vrfdir, 'discard_stdout', lambda: None)
    monkeypatch.setattr(vrfdir, 'json_requested', lambda argv: False)

    def run(command):
        monkeypatch.setattr(vrfdir, 'run_command', command)
        vrfdir.main()

    return run


def test_end_after_success(vrfdir, main, capsys):
    main(lambda: None)

    assert events(capsys.readouterr().out) == [{'event': 'end', 'exit': 0}]


@pytest.mark.parametrize('code, expected', [(None, 0), (0, 0), (1, 1),
                                            (3, 3), (64, 64)])
def test_end_after_exit(vrfdir, main, capsys, code, expected):
    def command():
        sys.exit(code)

    with pytest.raises(SystemExit):
        main(command)

    assert events(capsys.readouterr().out)[-1] == {'event': 'end',
                                                   'exit': expected}


def test_end_after_an_error(vrfdir, main, capsys):
    def command():
        raise PermissionError(13, 'Permission denied', 'x')

    with pytest.raises(SystemExit):
        main(command)

    assert events(capsys.readouterr().out) == [
        {'event': 'message', 'level': 'error',
         'text': 'cannot access x: Permission denied'},
        {'event': 'end', 'exit': 3},
    ]


# exit_interrupted() ends the process with SIGINT, main() cannot write
# the end then
def test_end_before_the_signal(vrfdir, main, monkeypatch, capsys):
    killed = []
    monkeypatch.setattr(vrfdir.os, 'kill',
                        lambda pid, sig: killed.append(sig))
    monkeypatch.setattr(vrfdir.signal, 'signal', lambda sig, handler: None)

    def command():
        raise vrfdir.Interrupted()

    with pytest.raises(SystemExit):
        main(command)

    assert events(capsys.readouterr().out) == [{'event': 'end',
                                                'exit': 130}]
