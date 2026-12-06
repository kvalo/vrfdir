# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

import io
import sys

import pytest


# The meter is shown only on a terminal, this is one for the tests.
# Not a fake platform: every system has terminals.
class Terminal(io.StringIO):
    def isatty(self):
        return True

    # what was written since the last call, like capsys
    def readouterr(self):
        text = self.getvalue()
        self.seek(0)
        self.truncate()
        return text


@pytest.fixture
def clock(vrfdir, monkeypatch):
    class Clock:
        now = 1000.0

    monkeypatch.setattr(vrfdir.time, 'monotonic', lambda: Clock.now)

    return Clock


@pytest.fixture
def terminal():
    return Terminal()


def meter(vrfdir, stream, quiet=False):
    return vrfdir.ProgressMeter('Checking', quiet, stream)


def test_first_update_prints(vrfdir, clock, terminal):
    meter(vrfdir, terminal).update(1, 4, 5, 20)

    assert terminal.readouterr() == \
        '\rChecking: 25% (1/4 files, 5 B of 20 B) '


def test_update_is_throttled(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)

    m.update(1, 4, 5, 20)
    terminal.readouterr()

    clock.now += vrfdir.PROGRESS_INTERVAL - 0.1
    m.update(2, 4, 10, 20)
    assert terminal.readouterr() == ''

    clock.now += 0.1
    m.update(3, 4, 15, 20)
    assert terminal.readouterr() == \
        '\rChecking: 75% (3/4 files, 15 B of 20 B, 15 B/s, 0s left) '


def test_done_always_prints_and_ends_the_line(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)

    m.update(1, 4, 5, 20)
    terminal.readouterr()

    m.update(4, 4, 20, 20, done=True)

    assert terminal.readouterr() == \
        '\rChecking: 100% (4/4 files, 20 B of 20 B)\n'


def test_speed_and_time_left(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)
    mib = 1024 ** 2

    m.update(0, 4, 0, 100 * mib)
    terminal.readouterr()

    clock.now += 10
    m.update(1, 4, 20 * mib, 100 * mib)

    assert terminal.readouterr() == (
        '\rChecking: 20% (1/4 files, 20.0 MiB of 100.0 MiB, '
        '2.0 MiB/s, 40s left) ')


def test_done_shows_the_average_speed_and_time_used(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)
    mib = 1024 ** 2

    m.update(0, 4, 0, 100 * mib)
    terminal.readouterr()

    clock.now += 50
    m.update(4, 4, 100 * mib, 100 * mib, done=True)

    assert terminal.readouterr() == (
        '\rChecking: 100% (4/4 files, 100.0 MiB of 100.0 MiB, '
        '2.0 MiB/s, 50s)\n')


def test_no_speed_before_any_data_is_read(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)

    m.update(0, 4, 0, 20)
    terminal.readouterr()

    clock.now += 5
    m.update(0, 4, 0, 20)

    assert terminal.readouterr() == \
        '\rChecking: 0% (0/4 files, 0 B of 20 B) '


def test_unread_bytes_are_not_counted_for_the_speed(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)

    m.update(0, 4, 0, 100)
    terminal.readouterr()

    clock.now += 10
    m.update(2, 4, 60, 100, unread=50)

    assert terminal.readouterr() == (
        '\rChecking: 60% (2/4 files, 60 B of 100 B, 1 B/s, 40s left) ')

    clock.now += 10
    m.update(4, 4, 100, 100, done=True, unread=100)

    # without a speed, the line is padded over the longer previous one
    assert terminal.readouterr().rstrip() == \
        '\rChecking: 100% (4/4 files, 100 B of 100 B)'


def test_quiet_prints_nothing(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal, quiet=True)

    m.update(1, 4, 5, 20)
    m.update(4, 4, 20, 20, done=True)
    m.interrupt()

    assert terminal.readouterr() == ''


def test_no_size_prints_nothing(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)

    m.update(0, 0, 0, 0)
    m.update(0, 0, 0, 0, done=True)

    assert terminal.readouterr() == ''


def test_a_shorter_line_overwrites_a_longer_one(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)
    long_line = 'Checking: 100% (100/100 files, 1.0 KiB of 1.0 KiB)'
    short_line = 'Checking: 0% (0/100 files, 0 B of 1.0 KiB)'

    m.update(100, 100, 1024, 1024)
    terminal.readouterr()

    clock.now += vrfdir.PROGRESS_INTERVAL
    m.update(0, 100, 0, 1024)

    padding = ' ' * (len(long_line) - len(short_line))
    assert terminal.readouterr() == '\r%s%s ' % (short_line, padding)


def test_interrupt_ends_an_unfinished_line(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)

    m.update(1, 4, 5, 20)
    terminal.readouterr()

    m.interrupt()
    assert terminal.readouterr() == '\n'

    # once, and the next update starts a new line
    m.interrupt()
    assert terminal.readouterr() == ''


def test_interrupt_without_a_line_does_nothing(vrfdir, terminal):
    meter(vrfdir, terminal).interrupt()

    assert terminal.readouterr() == ''


def test_interrupt_after_done_does_nothing(vrfdir, clock, terminal):
    m = meter(vrfdir, terminal)

    m.update(4, 4, 20, 20, done=True)
    terminal.readouterr()

    m.interrupt()
    assert terminal.readouterr() == ''


def test_the_default_stream_is_stderr(vrfdir):
    assert vrfdir.ProgressMeter('Checking', False).stream is vrfdir.sys.stderr


def test_not_a_terminal_prints_nothing(vrfdir, clock):
    stream = io.StringIO()
    m = meter(vrfdir, stream)

    m.update(1, 4, 5, 20)
    m.update(4, 4, 20, 20, done=True)

    assert stream.getvalue() == ''


class FailingTerminal(Terminal):
    def write(self, text):
        raise OSError(5, 'Input/output error')


def test_a_failed_write_turns_the_meter_off(vrfdir, clock):
    stream = FailingTerminal()
    m = meter(vrfdir, stream)

    # no exception, the command goes on without the meter
    m.update(1, 4, 5, 20)

    assert m.quiet
    assert m.width == 0

    m.update(4, 4, 20, 20, done=True)
    m.interrupt()


def limit_meter(vrfdir, stream, limit=600):
    return vrfdir.ProgressMeter('Checking', False, stream, limit=limit)


# nothing is known about what the limit will leave undone, so no totals:
# what is done and the time left of the limit. The percent is the
# closer one of the time and the data, the check ends at either.
def test_limit_shows_what_is_done_and_the_time_left(vrfdir, clock,
                                                    terminal):
    m = limit_meter(vrfdir, terminal)
    mib = 1024 ** 2

    m.update(0, 4, 0, 1000 * mib)
    assert terminal.readouterr() == \
        '\rChecking: 0% (0 files, 0 B, 10m00s left) '

    clock.now += 10
    m.update(1, 4, 20 * mib, 1000 * mib)

    # 10 s of 600 s is 1.7%, 20 MiB of 1000 MiB is 2%
    assert terminal.readouterr() == (
        '\rChecking: 2% (1 files, 20.0 MiB, 2.0 MiB/s, 9m50s left) ')


def test_limit_percent_follows_the_time_when_it_is_closer(vrfdir, clock,
                                                          terminal):
    m = limit_meter(vrfdir, terminal)

    m.update(0, 4, 0, 1000)
    terminal.readouterr()

    clock.now += 300
    m.update(1, 4, 10, 1000)

    assert terminal.readouterr().startswith('\rChecking: 50% (')


def test_limit_done_shows_the_time_used(vrfdir, clock, terminal):
    m = limit_meter(vrfdir, terminal)
    mib = 1024 ** 2

    m.update(0, 4, 0, 400 * mib)
    terminal.readouterr()

    clock.now += 50
    m.update(2, 4, 100 * mib, 400 * mib, done=True)

    # the limit stopped nothing: 100 of 400 MiB, 50 of 600 s
    assert terminal.readouterr() == (
        '\rChecking: 25% (2 files, 100.0 MiB, 2.0 MiB/s, 50s)\n')


def test_limit_which_ends_the_check_is_100_percent(vrfdir, clock,
                                                   terminal):
    m = limit_meter(vrfdir, terminal)

    m.update(0, 4, 0, 1000)
    terminal.readouterr()

    # the file which was read when the limit was over
    clock.now += 700
    m.update(1, 4, 5, 1000)

    assert terminal.readouterr() == \
        '\rChecking: 100% (1 files, 5 B, 0 B/s, 0s left) '


def test_limit_of_zero_is_over_at_once(vrfdir, clock, terminal):
    limit_meter(vrfdir, terminal, 0).update(0, 4, 0, 1000)

    assert terminal.readouterr() == \
        '\rChecking: 100% (0 files, 0 B, 0s left) '


def test_limit_shows_the_meter_for_empty_files(vrfdir, clock, terminal):
    # the size_total of 0 is no reason to hide it here: the limit
    # is what is known
    limit_meter(vrfdir, terminal).update(0, 1, 0, 0)

    assert terminal.readouterr() == \
        '\rChecking: 0% (0 files, 0 B, 10m00s left) '


@pytest.fixture
def columns(monkeypatch):
    def set_columns(n):
        monkeypatch.setenv('COLUMNS', str(n))

    return set_columns


def test_name_is_shown_after_the_numbers(vrfdir, clock, terminal, columns):
    columns(80)

    meter(vrfdir, terminal).update(1, 4, 5, 20, name='dir/file.txt')

    assert terminal.readouterr() == \
        '\rChecking: 25% (1/4 files, 5 B of 20 B) dir/file.txt '


def test_long_name_is_shortened_in_the_middle(vrfdir, clock, terminal,
                                              columns):
    columns(60)
    name = 'some/very/long/directory/path/with/a/file-name.txt'

    meter(vrfdir, terminal).update(1, 4, 5, 20, name=name)

    text = terminal.readouterr()
    assert len(text.strip("\r")) < 60
    assert text.startswith('\rChecking: 25% (1/4 files, 5 B of 20 B) some/')
    assert '...' in text
    assert text.endswith('e-name.txt ')


def test_name_is_left_out_when_there_is_no_room(vrfdir, clock, terminal,
                                                columns):
    columns(50)

    meter(vrfdir, terminal).update(1, 4, 5, 20, name='dir/file.txt')

    assert terminal.readouterr() == \
        '\rChecking: 25% (1/4 files, 5 B of 20 B) '


def test_name_is_escaped(vrfdir, clock, terminal, columns):
    columns(80)

    meter(vrfdir, terminal).update(1, 4, 5, 20, name='a\nbc')

    assert terminal.readouterr().endswith('B) a\\nbc ')


# A byte which is not valid UTF-8 is a lone surrogate in the name. On
# Windows it is a name like any other, and the filesystem encoding
# writes it as the 3 bytes of the surrogate.
@pytest.mark.skipif(sys.platform == 'win32', reason='names are UTF-16')
def test_name_with_an_invalid_byte_is_escaped(vrfdir, clock, terminal,
                                              columns):
    columns(80)

    meter(vrfdir, terminal).update(1, 4, 5, 20, name='a\nb\udcffc')

    assert terminal.readouterr().endswith('B) a\\nb\\xffc ')


def test_last_line_has_no_name(vrfdir, clock, terminal, columns):
    columns(80)

    meter(vrfdir, terminal).update(4, 4, 20, 20, done=True, name='a')

    assert terminal.readouterr() == \
        '\rChecking: 100% (4/4 files, 20 B of 20 B)\n'


def test_shorten_name(vrfdir):
    assert vrfdir.shorten_name('abc', 3) == 'abc'
    short = vrfdir.shorten_name('abcdefghijklmnopqrstuvwxyz', 12)
    assert len(short) == 12
    assert short.startswith('abc') and short.endswith('xyz')
