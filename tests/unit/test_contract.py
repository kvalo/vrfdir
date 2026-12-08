# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

import argparse
import ast
import hashlib
import logging
import re
import sys
import tomllib

import pytest

from conftest import SRCDIR

COMMANDS = ['init', 'add', 'refresh', 'status', 'check', 'list', 'export',
            'info', 'scan']


def exit_defines(vrfdir):
    return {name: getattr(vrfdir, name) for name in dir(vrfdir)
            if name.startswith('EXIT_')}


def documented_exit_codes(text):
    section = text.split('exit codes', 1)[1]

    return {int(m.group(1)) for m in
            re.finditer(r'^\s+(\d+)\s', section, re.MULTILINE)}


def all_parsers(parser):
    yield parser

    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                yield from all_parsers(sub)


def test_options_have_short_and_long_forms(vrfdir):
    parsers = list(all_parsers(vrfdir.build_parser()))

    # the main parser and the parsers of the commands
    assert len(parsers) > 1

    for parser in parsers:
        for action in parser._actions:
            if not action.option_strings:
                continue

            short = [o for o in action.option_strings
                     if re.fullmatch(r'-[^-]', o)]
            long = [o for o in action.option_strings
                    if re.fullmatch(r'--[^-].*', o)]

            assert short and long, (parser.prog, action.option_strings)


# the messages and the help name the program vrfdir, also when it was
# started with another name, as the installed package on Windows is
def test_program_name(vrfdir, monkeypatch):
    monkeypatch.setattr('sys.argv', ['C:\\venv\\Scripts\\other.exe'])

    parsers = list(all_parsers(vrfdir.build_parser()))

    assert parsers[0].prog == 'vrfdir'
    for parser in parsers[1:]:
        assert parser.prog.startswith('vrfdir '), parser.prog


def test_exit_codes(vrfdir):
    assert exit_defines(vrfdir) == {
        'EXIT_OK': 0,
        'EXIT_DIFFERENCES': 1,
        'EXIT_CORRUPTION': 2,
        'EXIT_ERROR': 3,
        'EXIT_USAGE': 64,
        'EXIT_INTERRUPTED': 130,
    }


def test_exit_codes_are_documented_in_the_main_help(vrfdir):
    codes = set(exit_defines(vrfdir).values()) | {0}

    assert documented_exit_codes(vrfdir.HELP_MAIN) == codes


@pytest.mark.parametrize('command', COMMANDS)
def test_every_command_documents_its_exit_codes(vrfdir, command):
    text = getattr(vrfdir, 'HELP_' + command.upper())
    known = set(exit_defines(vrfdir).values()) | {0}

    assert 'exit codes:' in text
    assert documented_exit_codes(text) <= known


# the regular expression of https://semver.org/
SEMVER_RE = re.compile(
    r'(?P<core>(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*))'
    r'(-((0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)'
    r'(\.(0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?'
    r'(\+(?P<build>[0-9a-zA-Z-]+(\.[0-9a-zA-Z-]+)*))?')


def test_version_is_semver(vrfdir):
    assert SEMVER_RE.fullmatch(vrfdir.VERSION)


def test_changelog_matches_version(vrfdir):
    with open('%s/doc/CHANGELOG.md' % SRCDIR) as f:
        headings = re.findall(r'^## \[([^\]]+)\]', f.read(), re.MULTILINE)

    # a git build has Unreleased at the top, a released version has its
    # own section there, the release commit has no empty Unreleased
    if vrfdir.VERSION.endswith('+git'):
        assert headings[0] == 'Unreleased'
    else:
        assert headings[0] == vrfdir.VERSION


# vrfdir-gui is released with vrfdir, read here so that it is tested
# also without PySide6
def test_version_of_the_gui(vrfdir):
    with open('%s/src/vrfdir-gui' % SRCDIR) as f:
        versions = re.findall(r"^VERSION = '([^']*)'$", f.read(),
                              re.MULTILINE)

    assert versions == [vrfdir.VERSION]


# the package takes its version from src/vrfdir with the pattern of
# pyproject.toml, as hatchling uses it
def test_version_of_the_package(vrfdir):
    with open('%s/pyproject.toml' % SRCDIR, 'rb') as f:
        version = tomllib.load(f)['tool']['hatch']['version']

    with open('%s/%s' % (SRCDIR, version['path'])) as f:
        match = re.search(version['pattern'], f.read(), re.MULTILINE)

    assert match.group('version') == vrfdir.VERSION


def exit_calls():
    with open('%s/src/vrfdir' % SRCDIR) as f:
        tree = ast.parse(f.read())

    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and
                isinstance(node.func, ast.Attribute) and
                node.func.attr == 'exit'):
            yield node


def test_exit_is_called_with_a_define():
    calls = list(exit_calls())

    # sys.exit() calls and the exit() of the argument parser
    assert len(calls) > 10

    for node in calls:
        assert node.args, 'line %d: exit() without a code' % node.lineno
        code = node.args[0]
        assert isinstance(code, ast.Name), 'line %d' % node.lineno
        assert code.id.startswith('EXIT_'), 'line %d' % node.lineno


def test_exit_defines_are_defined(vrfdir):
    for node in exit_calls():
        assert hasattr(vrfdir, node.args[0].id)


@pytest.mark.parametrize('command', COMMANDS)
def test_every_command_has_a_function(vrfdir, command):
    assert callable(getattr(vrfdir, 'cmd_' + command))


@pytest.mark.parametrize('argv', [
    ['vrfdir'],
    ['vrfdir', 'nosuchcommand'],
    ['vrfdir', '--nosuchoption', 'info'],
    ['vrfdir', 'add'],
    ['vrfdir', 'info', 'extra'],
])
def test_wrong_command_line(vrfdir, monkeypatch, capsys, argv):
    monkeypatch.setattr('sys.argv', argv)

    with pytest.raises(SystemExit) as e:
        vrfdir.run_command()

    out, err = capsys.readouterr()
    assert e.value.code == vrfdir.EXIT_USAGE
    assert out == ''
    # the usage, the error in the same format as the others, and the
    # command which has the help
    assert re.fullmatch(r"usage: .*\nError: [^\n]+\n"
                        r"Run 'vrfdir( [a-z]+)? --help' for the "
                        r"instructions\.\n", err, re.DOTALL)


@pytest.fixture
def main(vrfdir, monkeypatch, caplog):
    # main() changes these for the whole process
    monkeypatch.setattr(logging, 'raiseExceptions', True)
    monkeypatch.setattr(vrfdir, 'discard_stdout', lambda: None)

    # it would kill pytest with SIGINT, the black-box tests check that
    def exit_interrupted():
        sys.exit(vrfdir.EXIT_INTERRUPTED)

    monkeypatch.setattr(vrfdir, 'exit_interrupted', exit_interrupted)

    def run(exception):
        def fail():
            raise exception

        monkeypatch.setattr(vrfdir, 'run_command', fail)

        with pytest.raises(SystemExit) as e:
            vrfdir.main()

        return e.value.code, [r.getMessage() for r in caplog.records]

    return run


def test_main_interrupted(vrfdir, main):
    assert main(KeyboardInterrupt()) == (vrfdir.EXIT_INTERRUPTED,
                                         ['interrupted'])


# the command has already told what it saved
def test_main_interrupted_by_command(vrfdir, main):
    assert main(vrfdir.Interrupted()) == (vrfdir.EXIT_INTERRUPTED, [])


def test_main_broken_pipe(vrfdir, main):
    assert main(BrokenPipeError()) == (vrfdir.EXIT_ERROR, [])


def test_main_failed_output(vrfdir, main):
    code, messages = main(OSError(28, 'No space left on device'))

    assert code == vrfdir.EXIT_ERROR
    assert len(messages) == 1
    assert messages[0].startswith('cannot write the output: ')


def test_main_failed_access(vrfdir, main):
    code, messages = main(PermissionError(13, 'Permission denied', 'x'))

    assert code == vrfdir.EXIT_ERROR
    assert messages == ['cannot access x: Permission denied']


# the name goes through name_for_message(), it stays on one line
@pytest.mark.parametrize('filename', ['a\nb', b'a\nb'])
def test_main_failed_access_name_for_message(vrfdir, main, filename):
    code, messages = main(PermissionError(13, 'Permission denied',
                                          filename))

    assert messages == ['cannot access a\\nb: Permission denied']


def test_main_a_bug_is_not_exit_code_1(vrfdir, main):
    code, messages = main(ZeroDivisionError('bug'))

    assert code == vrfdir.EXIT_ERROR
    assert code != vrfdir.EXIT_DIFFERENCES
    assert messages == ['internal error, this is a bug in vrfdir']


def test_version_string(vrfdir):
    version = vrfdir.version_string()
    if vrfdir.VERSION.endswith('+git'):
        assert re.fullmatch(re.escape(vrfdir.VERSION) + r'\.[0-9a-f]{8}',
                            version)
    else:
        assert version == vrfdir.VERSION


# the version of a release has no hash, whatever VERSION is now
def test_version_string_of_a_release(vrfdir, monkeypatch):
    monkeypatch.setattr(vrfdir, 'VERSION', '1.2.3')

    assert vrfdir.version_string() == '1.2.3'


# a git build has the hash of the script, whatever VERSION is now, so
# that this runs also on the commit of a release
def test_version_string_of_a_git_build(vrfdir, monkeypatch):
    monkeypatch.setattr(vrfdir, 'VERSION', '1.2.3+git')

    with open(vrfdir.__file__, 'rb') as f:
        digest = hashlib.sha256(f.read()).hexdigest()[:8]

    assert vrfdir.version_string() == '1.2.3+git.' + digest


def test_version_string_without_the_script(vrfdir, monkeypatch, tmp_path):
    monkeypatch.setattr(vrfdir, 'VERSION', '1.2.3+git')
    monkeypatch.setattr(vrfdir, '__file__', str(tmp_path / 'missing'))

    assert vrfdir.version_string() == '1.2.3+git.nohash'


# When SIGINT is blocked, os.kill() returns. The exit value must still
# be the one of an interrupt and never 0.
def test_exit_interrupted_when_the_signal_does_not_kill(
        vrfdir, monkeypatch):
    monkeypatch.setattr(vrfdir.os, 'kill', lambda pid, sig: None)
    monkeypatch.setattr(vrfdir.signal, 'signal', lambda sig, handler: None)

    with pytest.raises(SystemExit) as e:
        vrfdir.exit_interrupted()

    assert e.value.code == vrfdir.EXIT_INTERRUPTED
