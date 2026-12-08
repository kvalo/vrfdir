# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later
#
# vrfdir may only write in .vrfdir, never the data of the user.
# tests/specs/data-untouched.script checks that the commands leave the
# data as it is. These tests read the source of vrfdir and check where
# it can write at all, so that a new way to change a file does not
# slip in unnoticed. A new write which is right needs an entry in
# ALLOWED_WRITES, which makes the author look at the path it uses.

import ast
import os

from conftest import SRCDIR

# Nothing which can copy, move or delete files by itself or run
# another program. Every module vrfdir imports is listed. ctypes could
# call any function of Windows, test_ctypes_only_for_sha256 limits it
# to bcrypt.dll.
ALLOWED_IMPORTS = {'argparse', 'bisect', 'ctypes', 'errno', 'fcntl',
                   'hashlib', 'itertools', 'locale', 'logging', 'json',
                   'msvcrt', 'os', 'platform', 're', 'shutil', 'signal',
                   'stat', 'sys', 'time', 'unicodedata', '_thread'}

# functions of os which change a file, a directory or what is run
OS_WRITERS = {
    'remove', 'unlink', 'rename', 'renames', 'replace', 'rmdir', 'mkdir',
    'makedirs', 'removedirs', 'utime', 'chmod', 'lchmod', 'chown',
    'lchown', 'chflags', 'lchflags', 'truncate', 'ftruncate', 'symlink',
    'link', 'mkfifo', 'mknod', 'write', 'writev', 'pwrite', 'pwritev',
    'sendfile', 'copy_file_range', 'setxattr', 'removexattr', 'fchmod',
    'fchown', 'system', 'popen', 'startfile', 'fork', 'forkpty',
    'posix_spawn', 'posix_spawnp',
}

OS_OPEN_WRITE_FLAGS = {'O_WRONLY', 'O_RDWR', 'O_CREAT', 'O_TRUNC',
                       'O_APPEND'}

# (function, call) of every place which writes. The path is checked
# below, it is either one of the files in .vrfdir or os.devnull.
ALLOWED_WRITES = {
    # the temporary file of write_temp(), then renamed over its name
    ('write_temp',
     "open(tmpname, 'w', encoding='utf-8', newline='\\n', "
     "opener=open_nofollow)"),
    # the opener of open(), it writes only for the open() of write_temp()
    ('open_nofollow', 'os.open(path, flags | NOFOLLOW, 438)'),
    ('remove_temp', 'os.unlink(tmpname)'),
    ('replace_file', 'os.replace(src, dst)'),
    # the old name of manifest.json, removed after the conversion
    ('VrfdirRepo.write_files', 'os.unlink(VRFDIR_LEGACY_PATH)'),
    ('cmd_init', 'os.makedirs(VRFDIR_DIRECTORY, exist_ok=True)'),
    # the empty file of the lock, never written to
    ('RepoLock.acquire',
     'os.open(VRFDIR_LOCK_PATH, os.O_RDWR | os.O_CREAT | NOFOLLOW, 438)'),
    # stdout and stderr which were closed
    ('discard_stdout', 'os.open(os.devnull, os.O_WRONLY)'),
    ('main', "open(os.devnull, 'w')"),
}

# the arguments of these are paths in .vrfdir, and only write() of
# the repository calls them
SAVE_FUNCTIONS = {'write_temp': 2, 'replace_file': 2, 'remove_temp': 1}
SAVE_FILE_CALLERS = {'VrfdirRepo.write_files', 'write_state'}


def parse():
    with open(os.path.join(SRCDIR, 'src', 'vrfdir'), encoding='utf-8') as f:
        return ast.parse(f.read())


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id

    if isinstance(node, ast.Attribute):
        base = dotted(node.value)
        return None if base is None else '%s.%s' % (base, node.attr)

    return None


def calls(tree):
    """Yield (qualified name of the function, call) of every call.

    A function inside a function belongs to the outer one."""

    def visit(node, scope, in_function):
        if isinstance(node, ast.ClassDef):
            scope = scope + [node.name]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not in_function:
                scope = scope + [node.name]
            in_function = True

        if isinstance(node, ast.Call):
            yield '.'.join(scope) or '<module>', node

        for child in ast.iter_child_nodes(node):
            yield from visit(child, scope, in_function)

    return visit(tree, [], False)


def call_mode(node):
    """The mode of an open() call, None when it is not a constant."""
    mode = node.args[1] if len(node.args) > 1 else None

    for kw in node.keywords:
        if kw.arg == 'mode':
            mode = kw.value

    if mode is None:
        return 'r'

    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return mode.value

    return None


def writes(tree):
    """Yield (function, text of the call) of the calls which write."""
    for (scope, node) in calls(tree):
        name = dotted(node.func)

        if name == 'open':
            mode = call_mode(node)
            if mode is None or set(mode) & set('wax+'):
                yield scope, ast.unparse(node)

        elif name == 'os.open':
            flags = {n.attr for n in ast.walk(node.args[1])
                     if isinstance(n, ast.Attribute)}
            if flags & OS_OPEN_WRITE_FLAGS or 'O_RDONLY' not in flags:
                yield scope, ast.unparse(node)

        elif name is not None and name.startswith('os.'):
            if name[3:] in OS_WRITERS or name.startswith('os.exec'):
                yield scope, ast.unparse(node)

        elif name is not None and name.startswith('os.spawn'):
            yield scope, ast.unparse(node)


def test_only_known_modules_are_imported():
    imported = set()

    for node in ast.walk(parse()):
        if isinstance(node, ast.Import):
            imported.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module.split('.')[0])

    assert imported <= ALLOWED_IMPORTS, sorted(imported - ALLOWED_IMPORTS)


# ctypes loads only bcrypt.dll, for SHA-256 (WindowsSha256), and calls
# only its functions of hashing, which write nothing
def test_ctypes_only_for_sha256():
    loaders = []
    functions = set()
    for node in ast.walk(parse()):
        name = dotted(node) if isinstance(node, ast.Attribute) else None
        if name and name.startswith('ctypes.') and name.split('.')[1] in (
                'WinDLL', 'CDLL', 'OleDLL', 'PyDLL', 'windll', 'cdll',
                'oledll', 'pydll', 'LibraryLoader'):
            loaders.append(name)
        if isinstance(node, ast.Call) and dotted(node.func) == \
                'ctypes.WinDLL':
            assert [a.value for a in node.args] == ['bcrypt']
        if name and '.BCrypt' in name:
            functions.add(name.split('.BCrypt')[1].split('.')[0])

    assert loaders == ['ctypes.WinDLL']
    assert functions == {'OpenAlgorithmProvider', 'CreateHash', 'HashData',
                         'FinishHash', 'DestroyHash'}


def test_only_known_places_write():
    found = set(writes(parse()))

    assert found == ALLOWED_WRITES


def test_the_scan_finds_writes():
    # a test which finds nothing would pass whatever vrfdir does
    tree = ast.parse(
        'def f(name):\n'
        '    open(name, "wb")\n'
        '    open(name, mode=m)\n'
        '    open(name)\n'
        '    os.open(name, os.O_RDWR | os.O_CREAT)\n'
        '    os.open(name, os.O_RDONLY)\n'
        '    os.rename(name, "x")\n'
        '    os.utime(name)\n')

    assert sorted(text for (_, text) in writes(tree)) == [
        "open(name, 'wb')", 'open(name, mode=m)',
        'os.open(name, os.O_RDWR | os.O_CREAT)', "os.rename(name, 'x')",
        'os.utime(name)']


def test_save_functions_write_only_in_vrfdir(vrfdir):
    found = {name: 0 for name in SAVE_FUNCTIONS}

    for (scope, node) in calls(parse()):
        name = dotted(node.func)
        if name not in SAVE_FUNCTIONS:
            continue

        assert scope in SAVE_FILE_CALLERS, 'line %d' % node.lineno

        # the name of the file and the name of its temporary file
        for arg in node.args[:SAVE_FUNCTIONS[name]]:
            assert isinstance(arg, ast.Name), 'line %d' % node.lineno
            assert getattr(vrfdir, arg.id).startswith(
                vrfdir.VRFDIR_DIRECTORY + '/'), arg.id

        found[name] += 1

    # the backup, manifest.json and state.json
    assert found == {'write_temp': 3, 'replace_file': 3, 'remove_temp': 4}


def test_the_old_manifest_is_in_vrfdir(vrfdir):
    # the only file which is removed and is not a temporary file
    assert vrfdir.VRFDIR_LEGACY_PATH.startswith(vrfdir.VRFDIR_DIRECTORY + '/')


def test_the_lock_is_in_vrfdir(vrfdir):
    assert vrfdir.VRFDIR_LOCK_PATH.startswith(vrfdir.VRFDIR_DIRECTORY + '/')


# The commands which only read the repository. They have to work on
# a read-only filesystem, so no function they call may write, not
# even the ones which warn when they fail. The exceptions are
# functions of their own which are not followed, with the reason.
READ_ONLY_COMMANDS = ['cmd_status', 'cmd_check', 'cmd_list', 'cmd_export',
                      'cmd_scan', 'cmd_info']

ALLOWED_TO_WRITE = {
    # the times of the checks in .vrfdir/state.json, which is not
    # precious. A failure of it, also on a read-only filesystem, is a
    # warning and check still does its work and has its exit value.
    'save_state': ['cmd_check'],
}


def call_graph(tree):
    """Return ({function: names it calls}, {names of the writers}).

    A function is the qualified name of calls(). A call of a name is
    matched with the functions of the module and a call of an attribute
    (repo.write()) with the methods of that name, so that a method
    which has the name of something else is never missed."""
    functions = {}
    for (scope, node) in calls(tree):
        functions.setdefault(scope, set())

    module_level = {scope for scope in functions if '.' not in scope}
    methods = {}
    for scope in functions:
        if '.' in scope:
            methods.setdefault(scope.rsplit('.', 1)[1], set()).add(scope)

    graph = {scope: set() for scope in functions}
    for (scope, node) in calls(tree):
        if isinstance(node.func, ast.Name):
            if node.func.id in module_level:
                graph[scope].add(node.func.id)
        elif isinstance(node.func, ast.Attribute):
            found = methods.get(node.func.attr, set())

            # The method of an attribute (sys.stderr.write(),
            # self.stream.write()) is one of an object of the library,
            # not of the repository. Only a name or the result of a
            # call (repo.write(), self.write()) is matched.
            if isinstance(node.func.value, ast.Attribute):
                found = set()

            # self.write() is a method of the class of the caller
            if (isinstance(node.func.value, ast.Name) and
                    node.func.value.id == 'self' and '.' in scope):
                own = {m for m in found
                       if m.rsplit('.', 1)[0] == scope.rsplit('.', 1)[0]}
                found = own or found

            graph[scope].update(found)

    writers = {scope for (scope, _) in writes(tree)}

    return graph, writers


def reaches_a_writer(graph, writers, start, allowed=None):
    seen = set()
    todo = [start]
    allowed = ALLOWED_TO_WRITE if allowed is None else allowed

    while todo:
        scope = todo.pop()
        if scope in seen:
            continue
        seen.add(scope)

        if start in allowed.get(scope, ()):
            continue

        if scope in writers:
            return scope

        todo.extend(graph.get(scope, ()))

    return None


def test_commands_which_only_read_do_not_write():
    graph, writers = call_graph(parse())

    for command in READ_ONLY_COMMANDS:
        assert command in graph, command
        assert reaches_a_writer(graph, writers, command) is None, command


def test_the_graph_finds_a_write_through_a_method():
    # a test which never finds a path would pass whatever vrfdir does
    tree = ast.parse(
        'def cmd_a(repo):\n'
        '    repo.save()\n'
        'def cmd_b():\n'
        '    helper()\n'
        'def helper():\n'
        '    pass\n'
        'class R:\n'
        '    def save(self):\n'
        '        self.flush()\n'
        '    def flush(self):\n'
        '        os.replace("a", "b")\n')

    graph, writers = call_graph(tree)

    assert reaches_a_writer(graph, writers, 'cmd_a') == 'R.flush'
    assert reaches_a_writer(graph, writers, 'cmd_b') is None


def test_the_allowed_writers_exist_and_are_called_by_their_commands():
    # an entry which is not true anymore would hide a write
    graph, writers = call_graph(parse())

    for (function, commands) in ALLOWED_TO_WRITE.items():
        assert function in graph, function

        for command in commands:
            assert command in READ_ONLY_COMMANDS
            assert function in graph[command], (function, command)

            # without the exception the command does reach a writer
            assert reaches_a_writer(graph, writers, command, {}) is not None


def test_an_allowed_writer_is_not_followed_for_other_commands():
    tree = ast.parse(
        'def cmd_a():\n'
        '    save()\n'
        'def cmd_b():\n'
        '    save()\n'
        'def save():\n'
        '    os.replace("a", "b")\n')

    graph, writers = call_graph(tree)

    allowed = {'save': ['cmd_a']}
    assert reaches_a_writer(graph, writers, 'cmd_a', allowed) is None
    assert reaches_a_writer(graph, writers, 'cmd_b', allowed) == 'save'
