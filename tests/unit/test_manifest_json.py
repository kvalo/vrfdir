# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

import ast
import hashlib
import json
import os
import random
import sys

import pytest

from conftest import NOW, NOW_TEXT, SRCDIR

MD5_EMPTY = 'd41d8cd98f00b204e9800998ecf8427e'
MD5_A = '0cc175b9c0f1b6a831c399e269772661'
SHA256_EMPTY = \
    'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
SHA256_A = 'ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb'

# A hashes.json of version 0 as a vrfdir before the rename wrote it. It
# has to stay readable.
LEGACY_GOLDEN = (
    '[{"version": 0, "files": {'
    '"empty": {"md5sum": "d41d8cd98f00b204e9800998ecf8427e", "size": 0}, '
    '"dir/a": {"md5sum": "0cc175b9c0f1b6a831c399e269772661", "size": 1}, '
    '"caf\\u00e9": {"md5sum": "0cc175b9c0f1b6a831c399e269772661", '
    '"size": 1}}}]\n')

# A manifest.json of version 1, which has the MD5 checksums without the
# algorithm. It has to stay readable too.
V1_GOLDEN = LEGACY_GOLDEN.replace('"version": 0', '"version": 1')

# What the two are written as now, with the algorithm of the checksum
# and the checksum of the content, but without the times, which they
# do not have. A save sets 'modified'.
CONVERTED = (
    '{"version": 4, "checksum": "sha256:'
    'eccc42e3bd35accf2a2b7845cb6082c0cab21dba6a3ba14cc81a713eebbf1aa8", '
    '"created": null, "modified": null, "files": {\n'
    '"café": {"checksum": "md5:0cc175b9c0f1b6a831c399e269772661", '
    '"size": 1},\n'
    '"dir/a": {"checksum": "md5:0cc175b9c0f1b6a831c399e269772661", '
    '"size": 1},\n'
    '"empty": {"checksum": "md5:d41d8cd98f00b204e9800998ecf8427e", '
    '"size": 0}\n'
    '}}\n')

# A manifest.json of version 2, which has the algorithm in front of the
# checksums but no checksum of its own content.
V2_GOLDEN = (
    '[{"version": 2, "files": {'
    '"empty": {"checksum": "sha256:%s", "size": 0}, '
    '"dir/a": {"checksum": "sha256:%s", "size": 1}, '
    '"caf\\u00e9": {"checksum": "sha256:%s", "size": 1}}}]\n' %
    (SHA256_EMPTY, SHA256_A, SHA256_A))

# A manifest.json of version 3, which has the checksum of the content
# but no times, in a list.
V3_CHECKSUM = \
    'sha256:198be353462b040b6a42123081d07b0100eca09be7ea0ac5886570de961d33a0'
V3_GOLDEN = V2_GOLDEN.replace(
    '"version": 2,', '"version": 3, "checksum": "%s",' % V3_CHECKSUM)

# The two written now
V2_CONVERTED = (
    '{"version": 4, "checksum": "sha256:'
    '8ce02cc19a7c670c1dd803275e2be53ea81028479a596746492e395c4e857656", '
    '"created": null, "modified": null, "files": {\n'
    '"café": {"checksum": "sha256:%s", "size": 1},\n'
    '"dir/a": {"checksum": "sha256:%s", "size": 1},\n'
    '"empty": {"checksum": "sha256:%s", "size": 0}\n'
    '}}\n' % (SHA256_A, SHA256_A, SHA256_EMPTY))

# A manifest.json written now, with every field. dir/a has a negative
# modification time (before 1970), empty has the MD5 checksum and no
# times of an entry of an older version.
GOLDEN_CREATED = {'time': '2026-01-01T00:00:00Z', 'writer': '0.3.0',
                  'version': 4}
GOLDEN_MODIFIED = {'time': '2026-01-02T12:30:00Z',
                   'writer': '0.3.0+git.1234abcd'}
GOLDEN_FILES = {
    'café': {'checksum': 'sha256:' + SHA256_A, 'size': 1,
             'mtime': 1767225600123456789, 'added': '2026-01-01T00:00:00Z'},
    'dir/a': {'checksum': 'sha256:' + SHA256_A, 'size': 1, 'mtime': -1,
              'added': '2026-01-02T12:30:00Z'},
    'empty': {'checksum': 'md5:' + MD5_EMPTY, 'size': 0},
}
GOLDEN_CHECKSUM = \
    'sha256:3cc5944b74d7506909f607af1a0908c879efd2cd080972f448bb6e1e23bc5fb6'
GOLDEN = (
    '{"version": 4, "checksum": "%s", '
    '"created": {"time": "2026-01-01T00:00:00Z", "writer": "0.3.0", '
    '"version": 4}, '
    '"modified": {"time": "2026-01-02T12:30:00Z", '
    '"writer": "0.3.0+git.1234abcd"}, "files": {\n'
    '"café": {"checksum": "sha256:%s", "size": 1, '
    '"mtime": 1767225600123456789, "added": "2026-01-01T00:00:00Z"},\n'
    '"dir/a": {"checksum": "sha256:%s", "size": 1, "mtime": -1, '
    '"added": "2026-01-02T12:30:00Z"},\n'
    '"empty": {"checksum": "md5:%s", "size": 0}\n'
    '}}\n' % (GOLDEN_CHECKSUM, SHA256_A, SHA256_A, MD5_EMPTY))

# The checksum of a manifest with no files and no times.
EMPTY_CHECKSUM = \
    'sha256:9302930fd8759d15b6d02565e8e709d26fd54a0742bb3f3db0bf75030c0eb6c4'

# A checksum of the right form, for the tests of broken entries whose
# checksum cannot be calculated.
ANY_CHECKSUM = 'sha256:' + SHA256_A


# The checksum of the content of manifest.json, calculated here
# separately from vrfdir so that a change of the form is noticed, see
# FORMAT.md.
def checksum_of(files, version=4, created=None, modified=None):
    def field(value):
        if value is None:
            return b'\0'
        if isinstance(value, int):
            return str(value).encode('ascii') + b'\0'
        return value.encode('ascii') + b'\0'

    h = hashlib.sha256(b'vrfdir manifest %d\n' % version)

    if version >= 4:
        created = created or {}
        modified = modified or {}
        for value in (created.get('time'), created.get('writer'),
                      created.get('version'), modified.get('time'),
                      modified.get('writer')):
            h.update(field(value))

    for key in sorted(files, key=lambda k: k.encode('utf-8',
                                                    'surrogateescape')):
        h.update(key.encode('utf-8', 'surrogateescape') + b'\0' +
                 field(files[key]['checksum']) +
                 field(files[key]['size']))

        if version >= 4:
            h.update(field(files[key].get('mtime')) +
                     field(files[key].get('added')))

    return 'sha256:' + h.hexdigest()


# Version 4 and later are an object with the times, the older ones the
# object in a list. Version 3 and later have the checksum of the files.
def make_json(files, version=4, checksum=None, created=None, modified=None):
    if version >= 4:
        return json.dumps({
            'version': version,
            'checksum': checksum or checksum_of(files, version, created,
                                                modified),
            'created': created,
            'modified': modified,
            'files': files})

    a = {'version': version}

    if version >= 3:
        a['checksum'] = checksum or checksum_of(files, version)

    a['files'] = files

    return json.dumps([a])


def entry(checksum='sha256:' + SHA256_A, size=1):
    return {'checksum': checksum, 'size': size}


def load(vrfdir, buf):
    return vrfdir.VrfdirRepo(buf)


def damaged(vrfdir, buf):
    with pytest.raises(vrfdir.VrfdirError) as e:
        load(vrfdir, buf)

    prefix = 'the repository .vrfdir/manifest.json is damaged: '
    assert str(e.value).startswith(prefix)
    return str(e.value)[len(prefix):]


def test_empty_repo(vrfdir):
    repo = vrfdir.VrfdirRepo()

    assert repo.version == vrfdir.MANIFEST_VERSION
    assert repo.files == {}
    assert repo.foreign == {}
    assert repo.get_stats() == {'Files': 0, 'Size': 0, 'FileVersion': 4,
                                'Foreign': 0}
    assert repo.get_details() == {'Md5': 0, 'Duplicates': 0,
                                  'DuplicatesSize': 0}
    assert repo.checksum is None
    assert repo.created is None
    assert repo.modified is None


def test_dump_empty_repo(vrfdir):
    repo = vrfdir.VrfdirRepo()

    assert repo.dump_json() == \
        '{"version": 4, "checksum": "%s", "created": null, ' \
        '"modified": null, "files": {\n}}\n' % EMPTY_CHECKSUM
    assert repo.checksum == EMPTY_CHECKSUM
    assert checksum_of({}) == EMPTY_CHECKSUM


def test_manifest_version(vrfdir):
    # a change needs a version bump and a migration, see CLAUDE.md
    assert vrfdir.MANIFEST_VERSION == 4
    assert vrfdir.TIMES_MANIFEST_VERSION == 4
    assert vrfdir.CHECKSUMMED_MANIFEST_VERSION == 3
    assert vrfdir.ALGORITHM_MANIFEST_VERSION == 2
    assert vrfdir.MD5_MANIFEST_VERSION == 1
    assert vrfdir.LEGACY_VERSION == 0


def test_golden_file_loads(vrfdir):
    repo = load(vrfdir, GOLDEN)

    assert repo.files == GOLDEN_FILES
    assert repo.foreign == {}
    assert repo.checksum == GOLDEN_CHECKSUM
    assert repo.created == GOLDEN_CREATED
    assert repo.modified == GOLDEN_MODIFIED
    assert repo.get_stats() == {'Files': 3, 'Size': 2, 'FileVersion': 4,
                                'Foreign': 0}
    assert repo.get_details() == {'Md5': 1, 'Duplicates': 1,
                                  'DuplicatesSize': 1}


def test_golden_file_is_written_as_it_was(vrfdir):
    assert load(vrfdir, GOLDEN).dump_json() == GOLDEN


def test_checksum_of_the_golden_file(vrfdir):
    j = json.loads(GOLDEN)

    assert vrfdir.manifest_checksum(4, j['files'], j['created'],
                                    j['modified']) == GOLDEN_CHECKSUM
    assert checksum_of(j['files'], 4, j['created'], j['modified']) == \
        GOLDEN_CHECKSUM


def test_version_3_golden_file_loads(vrfdir):
    repo = load(vrfdir, V3_GOLDEN)

    assert repo.version == 3
    assert repo.checksum == V3_CHECKSUM
    assert repo.created is None
    assert repo.modified is None
    assert repo.files == {
        'empty': entry('sha256:' + SHA256_EMPTY, 0),
        'dir/a': entry(),
        'café': entry(),
    }
    assert vrfdir.manifest_checksum(3, json.loads(V3_GOLDEN)[0]['files']) \
        == V3_CHECKSUM
    assert checksum_of(json.loads(V3_GOLDEN)[0]['files'], 3) == V3_CHECKSUM

    # the conversion happens in write()
    assert repo.dump_json() == V2_CONVERTED


def test_version_2_golden_file_loads_without_checksum(vrfdir):
    repo = load(vrfdir, V2_GOLDEN)

    assert repo.version == 2
    assert repo.checksum is None
    assert repo.files == load(vrfdir, V3_GOLDEN).files

    # the conversion happens in write()
    assert repo.dump_json() == V2_CONVERTED


GOLDEN_A = '"dir/a": {"checksum": "sha256:%s", "size": 1' % SHA256_A


# A flipped bit or another change in the content which still is a valid
# manifest.json.
@pytest.mark.parametrize('old, new', [
    # a digit of the checksum of a file
    (MD5_EMPTY, MD5_EMPTY[:-1] + 'f'),
    # the size of a file
    (GOLDEN_A, GOLDEN_A.replace('"size": 1', '"size": 3')),
    # a letter of the name
    ('"dir/a"', '"dir/c"'),
    # the name of an entry is the same as of the other one, so only the
    # last of them is read
    ('"dir/a"', '"empty"'),
    # an entry is removed
    (GOLDEN_A + ', "mtime": -1, "added": "2026-01-02T12:30:00Z"},\n', ''),
    # an entry is added
    ('"files": {', '"files": {"new": {"checksum": "sha256:%s", '
     '"size": 0}, ' % SHA256_EMPTY),
    # the checksum of the manifest itself
    (GOLDEN_CHECKSUM, GOLDEN_CHECKSUM[:-1] + '1'),
    # the times and the versions of the repository
    ('"time": "2026-01-01T00:00:00Z"', '"time": "2026-01-01T00:00:01Z"'),
    ('"writer": "0.3.0"', '"writer": "0.3.1"'),
    ('"time": "2026-01-02T12:30:00Z"', '"time": "2026-01-02T12:30:01Z"'),
    ('"writer": "0.3.0+git.1234abcd"', '"writer": "0.3.0+git.1234abce"'),
    ('"created": {"time": "2026-01-01T00:00:00Z", "writer": "0.3.0", '
     '"version": 4}', '"created": null'),
    ('"modified": {"time": "2026-01-02T12:30:00Z", '
     '"writer": "0.3.0+git.1234abcd"}', '"modified": null'),
    # the times of a file, also when one is removed
    ('"mtime": -1', '"mtime": 1'),
    ('"mtime": 1767225600123456789', '"mtime": 1767225600123456788'),
    ('"added": "2026-01-02T12:30:00Z"', '"added": "2026-01-02T12:30:01Z"'),
    ('"size": 1, "mtime": -1, ', '"size": 1, '),
    (', "added": "2026-01-02T12:30:00Z"', ''),
    ('"size": 0}', '"size": 0, "mtime": 0}'),
])
def test_checksum_mismatch(vrfdir, old, new):
    buf = GOLDEN.replace(old, new, 1)
    assert buf != GOLDEN

    assert damaged(vrfdir, buf) == (
        'its content does not match its checksum. The checksums of the '
        'files cannot be trusted, restore .vrfdir/manifest.json from a '
        'backup')


@pytest.mark.parametrize('checksum, reason', [
    (None, 'the checksum of the repository is missing'),
    (1, 'invalid checksum of the repository'),
    ('', 'invalid checksum of the repository'),
    (GOLDEN_CHECKSUM.upper(), 'invalid checksum of the repository'),
    (GOLDEN_CHECKSUM[7:], 'invalid checksum of the repository'),
    ('md5:' + MD5_A, 'invalid checksum of the repository'),
    (GOLDEN_CHECKSUM + '\n', 'invalid checksum of the repository'),
])
def test_invalid_checksum_of_the_manifest(vrfdir, checksum, reason):
    j = json.loads(GOLDEN)
    if checksum is None:
        del j['checksum']
    else:
        j['checksum'] = checksum

    assert damaged(vrfdir, json.dumps(j)) == reason


# An older version never had the checksum, so the version has changed.
@pytest.mark.parametrize('version', [1, 2])
def test_checksum_in_an_older_version(vrfdir, version):
    buf = V3_GOLDEN.replace('"version": 3', '"version": %d' % version)

    assert damaged(vrfdir, buf) == 'invalid version %d' % version


def test_checksum_does_not_depend_on_the_formatting(vrfdir):
    j = json.loads(GOLDEN)
    j['files'] = dict(reversed(list(j['files'].items())))

    repo = load(vrfdir, json.dumps(j, indent=4))

    assert repo.files == GOLDEN_FILES
    assert repo.dump_json() == GOLDEN


def test_checksum_covers_the_foreign_entries(vrfdir):
    repo = vrfdir.VrfdirRepo()
    repo.files['a'] = entry()
    repo.foreign['x\udcffy'] = entry()

    j = json.loads(repo.dump_json())
    assert j['checksum'] == checksum_of({'a': entry(), 'x\udcffy': entry()})

    j['files']['x\udcffy']['size'] = 2
    assert 'does not match its checksum' in damaged(vrfdir, json.dumps(j))


# A NUL separates the fields, and a missing value is an empty field, so
# moving a character from the name to the next field or from an entry
# to the next one, or a value which is there or not, changes the
# checksum.
def test_checksum_of_similar_content_differs(vrfdir):
    def times(**kwargs):
        return dict(entry(), **kwargs)

    similar = [{'a\nb': entry(size=1)},
               {'a\nb': entry(size=11)},
               {'a': entry(size=1), 'b': entry(size=1)},
               {'a': entry(size=11)},
               {'a': entry(size=1), 'a/b': entry(size=1)},
               {'a': times(mtime=0)},
               {'a': times(mtime=1)},
               {'a': times(mtime=-1)},
               {'a': times(added='2026-01-01T00:00:00Z')},
               {'a': times(mtime=0, added='2026-01-01T00:00:00Z')}]

    checksums = [vrfdir.manifest_checksum(4, f) for f in similar]
    assert len(set(checksums)) == len(similar)
    assert checksums == [checksum_of(f) for f in similar]

    # the repository: null, or the times and the versions
    created = {'time': NOW_TEXT, 'writer': 'test', 'version': 4}
    modified = {'time': NOW_TEXT, 'writer': 'test'}
    parts = [(None, None), (created, None), (None, modified),
             (created, modified)]

    checksums = [vrfdir.manifest_checksum(4, {}, c, m) for (c, m) in parts]
    assert len(set(checksums)) == len(parts)
    assert checksums == [checksum_of({}, 4, c, m) for (c, m) in parts]

    # version 3 has only the checksum and the size, version 4 more
    assert vrfdir.manifest_checksum(3, similar[0]) == \
        checksum_of(similar[0], 3)
    assert vrfdir.manifest_checksum(3, similar[0]) != \
        vrfdir.manifest_checksum(4, similar[0])


# The names are UTF-8, a byte of a name which is not valid UTF-8 is an
# escape. Every control character is an escape, so every file is on a
# line of its own.
def test_dump_is_utf8_with_a_file_on_each_line(vrfdir):
    repo = load(vrfdir, make_json({'café': entry(),
                                   '日本': entry(),
                                   'a\udcffb': entry(),
                                   'new\nline\ttab\x7f': entry()}))

    dumped = repo.dump_json()
    dumped.encode('utf-8')

    lines = dumped.split('\n')
    assert lines[1:] == [
        '"a\\udcffb": {"checksum": "sha256:%s", "size": 1},' % SHA256_A,
        '"café": {"checksum": "sha256:%s", "size": 1},' % SHA256_A,
        '"new\\nline\\ttab\x7f": {"checksum": "sha256:%s", "size": 1},' %
        SHA256_A,
        '"日本": {"checksum": "sha256:%s", "size": 1}' % SHA256_A,
        '}}',
        '']


@pytest.mark.parametrize('buf, reason', [
    ('', 'it is empty'),
    ('  \n', 'it is empty'),
    ('{', 'it is not valid JSON (line 1, column 2)'),
    ('[{"version": 1,\n "files": }]', 'it is not valid JSON (line 2'),
    ('[' * 100000, 'it is not valid JSON'),
    ('null', 'the version or the list of the files is missing'),
    ('"text"', 'the version or the list of the files is missing'),
    ('[]', 'the version or the list of the files is missing'),
    ('{}', 'the version or the list of the files is missing'),
    ('[[]]', 'the version or the list of the files is missing'),
    ('[{}]', 'the version or the list of the files is missing'),
    ('[{"version": 1}]', 'the version or the list of the files is missing'),
    ('[{"files": {}}]', 'the version or the list of the files is missing'),
    ('{"version": 4}', 'the version or the list of the files is missing'),
    ('[{"version": 1, "files": []}]',
     'the version or the list of the files is missing'),
    ('[{"version": 1, "files": null}]',
     'the version or the list of the files is missing'),
    ('[{"version": true, "files": {}}]', 'invalid version True'),
    ('[{"version": 1.0, "files": {}}]', 'invalid version 1.0'),
    ('[{"version": -1, "files": {}}]', 'invalid version -1'),
    ('[{"version": "0", "files": {}}]', "invalid version '0'"),
    ('[{"version": null, "files": {}}]', 'invalid version None'),
    # the version and the form have to match
    ('{"version": 3, "files": {}}', 'invalid version 3'),
    ('{"version": 1, "files": {}}', 'invalid version 1'),
    ('[{"version": 4, "files": {}}]', 'invalid version 4'),
    ('[{"version": 5, "files": {}}]', 'invalid version 5'),
])
def test_damaged(vrfdir, buf, reason):
    assert reason in damaged(vrfdir, buf)


def test_legacy_golden_file_loads(vrfdir):
    repo = vrfdir.VrfdirRepo(LEGACY_GOLDEN, legacy=True)

    assert repo.legacy
    assert repo.path == vrfdir.VRFDIR_LEGACY_PATH
    assert repo.version == 0
    assert repo.get_stats()['FileVersion'] == 0
    assert sorted(repo.files) == ['café', 'dir/a', 'empty']

    # the conversion happens in write()
    assert repo.dump_json() == CONVERTED


def test_version_1_golden_file_loads_as_md5(vrfdir):
    repo = load(vrfdir, V1_GOLDEN)

    assert not repo.legacy
    assert repo.version == 1
    assert repo.files == {
        'empty': entry('md5:' + MD5_EMPTY, 0),
        'dir/a': entry('md5:' + MD5_A),
        'café': entry('md5:' + MD5_A),
    }

    # the conversion happens in write()
    assert repo.dump_json() == CONVERTED


# vrfdir never wrote other keys, the conversion drops them
@pytest.mark.parametrize('version, value', [
    (1, {'md5sum': MD5_A, 'size': 1, 'other': 2}),
    (2, {'checksum': 'md5:' + MD5_A, 'size': 1, 'other': 2}),
    (3, {'checksum': 'md5:' + MD5_A, 'size': 1, 'mtime': 2}),
])
def test_older_entries_drop_the_other_keys(vrfdir, version, value):
    repo = load(vrfdir, make_json({'x': value}, version=version))

    assert list(repo.files['x'].items()) == [
        ('checksum', 'md5:' + MD5_A), ('size', 1)]


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows names')
def test_version_1_foreign_entries_are_converted(vrfdir):
    buf = make_json({'a:b': {'md5sum': MD5_A, 'size': 1}}, version=1)

    repo = load(vrfdir, buf)

    assert repo.files == {}
    assert repo.foreign == {'a:b': entry('md5:' + MD5_A)}


def test_legacy_only_accepts_its_version(vrfdir):
    with pytest.raises(vrfdir.VrfdirError) as e:
        vrfdir.VrfdirRepo(V1_GOLDEN, legacy=True)

    assert 'the repository .vrfdir/hashes.json has format version 1' \
        in str(e.value)
    assert 'knows only version 0' in str(e.value)


# hashes.json is always a list
def test_legacy_is_never_an_object(vrfdir):
    for buf in ('{"version": 0, "files": {}}', make_json({})):
        with pytest.raises(vrfdir.VrfdirError) as e:
            vrfdir.VrfdirRepo(buf, legacy=True)

        assert 'the repository .vrfdir/hashes.json is damaged: ' \
            'invalid version' in str(e.value)


def test_manifest_does_not_accept_the_legacy_version(vrfdir):
    assert damaged(vrfdir, LEGACY_GOLDEN) == 'invalid version 0'


def test_legacy_damaged_names_the_old_file(vrfdir):
    with pytest.raises(vrfdir.VrfdirError) as e:
        vrfdir.VrfdirRepo('', legacy=True)

    assert str(e.value) == \
        'the repository .vrfdir/hashes.json is damaged: it is empty'


def test_newer_version(vrfdir):
    with pytest.raises(vrfdir.VrfdirError) as e:
        load(vrfdir, make_json({}, version=5))

    # not damaged, it is the file of a newer vrfdir
    assert 'damaged' not in str(e.value)
    assert 'has format version 5' in str(e.value)
    assert 'knows only version 4' in str(e.value)


@pytest.mark.parametrize('key', ['', 'a\0b', '\0'])
def test_invalid_name(vrfdir, key):
    assert damaged(vrfdir, make_json({key: entry()})).startswith(
        'invalid file name')


@pytest.mark.parametrize('value', [
    None,
    [],
    'abc',
    {},
    {'checksum': 'md5:' + MD5_A},
    {'size': 1},
    {'checksum': None, 'size': 1},
    {'checksum': 1, 'size': 1},
    {'checksum': 'md5:' + MD5_A, 'size': None},
    {'checksum': 'md5:' + MD5_A, 'size': '1'},
    {'checksum': 'md5:' + MD5_A, 'size': 1.0},
    {'checksum': 'md5:' + MD5_A, 'size': True},
    {'checksum': 'md5:' + MD5_A, 'size': -1},
    # the key of version 1
    {'md5sum': MD5_A, 'size': 1},
])
def test_invalid_entry(vrfdir, value):
    # the entries are checked before the checksum
    assert damaged(vrfdir, make_json({'file': value},
                                     checksum=ANY_CHECKSUM)) == \
        'invalid checksum or size of file'


@pytest.mark.parametrize('checksum', [
    '',
    MD5_A,
    SHA256_A,
    'md5:',
    'md5:' + MD5_A[:-1],
    'md5:' + MD5_A + '0',
    'md5:' + SHA256_A,
    'sha256:' + MD5_A,
    'sha256:' + SHA256_A.upper(),
    'sha256:' + SHA256_A[:-1] + 'g',
    'sha1:' + SHA256_A[:40],
    'MD5:' + MD5_A,
    ' md5:' + MD5_A,
    'md5:' + MD5_A + '\n',
    '\\sha256:' + SHA256_A,
])
def test_invalid_checksum(vrfdir, checksum):
    assert damaged(vrfdir, make_json({'file': entry(checksum)})) == \
        'invalid checksum of file'


@pytest.mark.parametrize('checksum', ['md5:' + MD5_A, 'sha256:' + SHA256_A])
def test_valid_checksum(vrfdir, checksum):
    repo = load(vrfdir, make_json({'file': entry(checksum)}))

    assert repo.files['file']['checksum'] == checksum


def test_invalid_checksum_of_version_1(vrfdir):
    for md5sum in ['abc', MD5_A[:-1], MD5_A.upper()]:
        assert damaged(vrfdir, make_json(
            {'file': {'md5sum': md5sum, 'size': 1}}, version=1)) == \
            'invalid checksum of file'


def test_invalid_entry_message_shows_the_name_safely(vrfdir):
    assert damaged(vrfdir, make_json({'a\udcffb': {}},
                                     checksum=ANY_CHECKSUM)).endswith(
        'of a\\xffb')


@pytest.mark.parametrize('stored', [
    '\\' + MD5_A,
    '\\\\' + MD5_A,
])
def test_leading_backslash_of_old_versions_is_removed(vrfdir, stored):
    repo = load(vrfdir, make_json({'a\\b': {'md5sum': stored, 'size': 1}},
                                  version=1))

    # the name is foreign on Windows, the entry is converted the same
    entries = {**repo.files, **repo.foreign}
    assert entries['a\\b']['checksum'] == 'md5:' + MD5_A


VALID_CREATED = {'time': '2026-01-01T00:00:00Z', 'writer': 'test',
                 'version': 4}
VALID_MODIFIED = {'time': '2026-01-01T00:00:00Z', 'writer': 'test'}


@pytest.mark.parametrize('created', [
    None,
    VALID_CREATED,
    dict(VALID_CREATED, time='1970-01-01T00:00:00Z'),
    dict(VALID_CREATED, writer='0.2.0+git.1667ecd1'),
    dict(VALID_CREATED, writer='!~'),
])
@pytest.mark.parametrize('modified', [
    None,
    VALID_MODIFIED,
    dict(VALID_MODIFIED, time='9999-12-31T23:59:59Z'),
])
def test_valid_times(vrfdir, created, modified):
    repo = load(vrfdir, make_json({'a': dict(entry(), mtime=-5,
                                             added=NOW_TEXT)},
                                  created=created, modified=modified))

    assert repo.created == created
    assert repo.modified == modified
    assert repo.files['a']['mtime'] == -5


# the version of created goes up to the version of the file
def test_created_by_the_version_of_the_file(vrfdir, monkeypatch):
    monkeypatch.setattr(vrfdir, 'MANIFEST_VERSION', 5)
    created = dict(VALID_CREATED, version=5)

    repo = load(vrfdir, make_json({}, version=5, created=created))

    assert repo.created == created
    assert damaged(vrfdir, make_json({}, version=4, created=created)) == \
        "invalid 'created' of the repository"


INVALID_TIMES = ['', '2026-01-01T00:00:00', '2026-01-01 00:00:00Z',
                 '2026-1-01T00:00:00Z', '2026-01-01T00:00:00.5Z',
                 '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00z',
                 '２026-01-01T00:00:00Z', '2026-01-01T00:00:00Z\n',
                 1767225600, None]


@pytest.mark.parametrize('created', [
    0, [], 'x', {},
    {'time': NOW_TEXT, 'writer': 'test'},
    dict(VALID_CREATED, host='x'),
    dict(VALID_CREATED, writer=''),
    dict(VALID_CREATED, writer='a b'),
    dict(VALID_CREATED, writer='é'),
    dict(VALID_CREATED, writer=None),
    dict(VALID_CREATED, writer=4),
    dict(VALID_CREATED, version=3),
    dict(VALID_CREATED, version=5),
    dict(VALID_CREATED, version=4.0),
    dict(VALID_CREATED, version=True),
    dict(VALID_CREATED, version='4'),
    dict(VALID_CREATED, version=None),
] + [dict(VALID_CREATED, time=t) for t in INVALID_TIMES])
def test_invalid_created(vrfdir, created):
    assert damaged(vrfdir, make_json({}, created=created,
                                     checksum=ANY_CHECKSUM)) == \
        "invalid 'created' of the repository"


@pytest.mark.parametrize('modified', [
    0, [], 'x', {},
    {'time': NOW_TEXT},
    dict(VALID_MODIFIED, version=4),
    dict(VALID_MODIFIED, writer=''),
    dict(VALID_MODIFIED, writer='a b'),
] + [dict(VALID_MODIFIED, time=t) for t in INVALID_TIMES])
def test_invalid_modified(vrfdir, modified):
    assert damaged(vrfdir, make_json({}, modified=modified,
                                     checksum=ANY_CHECKSUM)) == \
        "invalid 'modified' of the repository"


@pytest.mark.parametrize('key', ['created', 'modified'])
def test_times_of_the_repository_are_not_optional(vrfdir, key):
    j = json.loads(make_json({}))
    del j[key]

    assert damaged(vrfdir, json.dumps(j)) == \
        "invalid '%s' of the repository" % key


@pytest.mark.parametrize('key', ['other', 'md5sum', 'Version', ''])
def test_unknown_key_in_the_repository(vrfdir, key):
    j = json.loads(make_json({}))
    j[key] = 1

    assert damaged(vrfdir, json.dumps(j)) == \
        'unknown key %a in the repository' % key


@pytest.mark.parametrize('key', ['other', 'md5sum', 'Size', 'mtime_ns'])
def test_unknown_key_in_an_entry(vrfdir, key):
    value = dict(entry(), **{key: 1})

    assert damaged(vrfdir, make_json({'a\udcffb': value})) == \
        'unknown key %a in the entry of a\\xffb' % key


@pytest.mark.parametrize('mtime', [None, 1.0, 1.5, '1', True, [], {}])
def test_invalid_mtime(vrfdir, mtime):
    value = dict(entry(), mtime=mtime)

    assert damaged(vrfdir, make_json({'a': value}, checksum=ANY_CHECKSUM)) \
        == 'invalid modification time of a'


@pytest.mark.parametrize('added', INVALID_TIMES)
def test_invalid_added(vrfdir, added):
    value = dict(entry(), added=added)

    assert damaged(vrfdir, make_json({'a': value}, checksum=ANY_CHECKSUM)) \
        == 'invalid time of the add of a'


# on Windows the name is foreign, see test_foreign_names_on_windows
@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX names')
def test_names_are_converted(vrfdir):
    bad = os.fsdecode(b'a\xffb')

    repo = load(vrfdir, make_json({'a\udcffb': entry()}))

    assert list(repo.files) == [bad]
    assert json.loads(repo.dump_json())['files'] == {'a\udcffb': entry()}


def test_stats(vrfdir):
    repo = load(vrfdir, make_json({'a': entry(size=10),
                                   'b': entry(size=5),
                                   'c': entry('md5:' + MD5_EMPTY, 0)}))

    assert repo.get_stats() == {'Files': 3, 'Size': 15, 'FileVersion': 4,
                                'Foreign': 0}
    assert repo.get_details() == {'Md5': 1, 'Duplicates': 1,
                                  'DuplicatesSize': 5}


# the copies beyond the first of every checksum, not the empty files,
# and an MD5 checksum is never the same as a SHA-256 one
def test_details_count_the_duplicates(vrfdir):
    repo = load(vrfdir, make_json({'a': entry(), 'b': entry(),
                                   'c': entry(),
                                   'd': entry('sha256:' + SHA256_EMPTY,
                                              size=2),
                                   'e': entry('md5:' + MD5_EMPTY, 2),
                                   'f': entry('sha256:' + SHA256_EMPTY,
                                              size=0),
                                   'g': entry('sha256:' + SHA256_EMPTY,
                                              size=0)}))

    assert repo.get_details() == {'Md5': 1, 'Duplicates': 2,
                                  'DuplicatesSize': 2}


# the key of a foreign entry, with which its times in state.json are
# found, is not the name which is shown
def test_sorted_entries_have_the_keys(vrfdir):
    repo = vrfdir.VrfdirRepo()
    repo.files['b'] = entry()
    repo.foreign['a\udcffy'] = entry(size=2)

    assert repo.sorted_entries() == [
        ('a\\xffy', entry(size=2), 'a\udcffy'), ('b', entry(), 'b')]


def test_stats_count_the_foreign_entries(vrfdir):
    repo = vrfdir.VrfdirRepo()
    repo.files['a'] = entry(size=10)
    repo.foreign['x:y'] = entry(size=5)

    repo.update_stats()

    assert repo.get_stats() == {'Files': 2, 'Size': 15, 'FileVersion': 4,
                                'Foreign': 1}
    assert repo.get_details() == {'Md5': 0, 'Duplicates': 1,
                                  'DuplicatesSize': 5}


def test_entries_list_the_foreign_ones_too(vrfdir):
    repo = vrfdir.VrfdirRepo()
    repo.files['a'] = entry()
    repo.foreign['x\udcffy'] = entry('md5:' + MD5_EMPTY, 0)

    assert list(repo.entries()) == [('a', entry()),
                                    ('x\\xffy', entry('md5:' + MD5_EMPTY, 0))]


def test_foreign_entries_are_written_back(vrfdir):
    repo = vrfdir.VrfdirRepo()
    repo.files['a'] = entry()
    repo.foreign['a:b'] = entry()
    repo.foreign['con.txt'] = dict(entry(), mtime=5, added=NOW_TEXT)

    files = json.loads(repo.dump_json())['files']

    assert files == {'a': entry(), 'a:b': entry(),
                     'con.txt': dict(entry(), mtime=5, added=NOW_TEXT)}


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows names')
@pytest.mark.parametrize('key', ['a:b', 'con.txt', 'x.', 'back\\slash',
                                 'a\udcffb'])
def test_foreign_names_on_windows(vrfdir, key):
    repo = load(vrfdir, make_json({key: dict(entry(), mtime=1)}))

    assert repo.files == {}
    assert key in repo.foreign
    assert json.loads(repo.dump_json())['files'] == \
        {key: dict(entry(), mtime=1)}


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX names')
@pytest.mark.parametrize('key', ['a:b', 'con.txt', 'x.', 'back\\slash'])
def test_native_names_on_posix(vrfdir, key):
    repo = load(vrfdir, make_json({key: entry()}))

    assert key in repo.files
    assert repo.foreign == {}


def random_name(rnd):
    alphabet = ['a', 'b', 'Z', '0', ' ', '.', '-', '\\', '\n', 'café',
                '日', '\U0001f600', '\udcff', '\udc80', '"', '\t', '\x7f']
    parts = []

    for _ in range(rnd.randint(1, 3)):
        part = ''.join(rnd.choice(alphabet)
                       for _ in range(rnd.randint(1, 6)))
        # these are never a name
        if part in ('.', '..'):
            part = 'x' + part
        parts.append(part)

    return '/'.join(parts)


def random_time(rnd):
    return '%04d-%02d-%02dT%02d:%02d:%02dZ' % (
        rnd.randint(1970, 2100), rnd.randint(1, 12), rnd.randint(1, 28),
        rnd.randint(0, 23), rnd.randint(0, 59), rnd.randint(0, 59))


def random_json(rnd):
    files = {}

    for _ in range(rnd.randint(0, 20)):
        if rnd.random() < 0.5:
            checksum = 'sha256:%064x' % rnd.getrandbits(256)
        else:
            checksum = 'md5:%032x' % rnd.getrandbits(128)

        value = entry(checksum, rnd.choice([0, 1, 2 ** 40]))

        if rnd.random() < 0.7:
            value['mtime'] = rnd.choice([0, -1, 2 ** 62, 1767225600 * 10 ** 9])
        if rnd.random() < 0.7:
            value['added'] = random_time(rnd)

        files[random_name(rnd)] = value

    created = None
    modified = None
    if rnd.random() < 0.5:
        created = {'time': random_time(rnd), 'writer': '0.3.0',
                   'version': 4}
    if rnd.random() < 0.5:
        modified = {'time': random_time(rnd), 'writer': '0.3.0+git.abc'}

    return make_json(files, created=created, modified=modified)


def test_dump_of_a_load_is_the_same_data(vrfdir):
    rnd = random.Random(20260101)

    for _ in range(200):
        buf = random_json(rnd)

        repo = load(vrfdir, buf)
        dumped = repo.dump_json()

        assert dumped.endswith('\n}}\n')
        dumped.encode('utf-8')
        assert json.loads(dumped) == json.loads(buf)
        # the header and every file on a line of its own
        assert dumped.count('\n') == len(json.loads(buf)['files']) + 2

        # and the same again from the written file
        assert load(vrfdir, dumped).dump_json() == dumped


def test_now_and_writer_of_the_tests(vrfdir):
    assert vrfdir.now() == NOW
    assert vrfdir.format_time(vrfdir.now()) == NOW_TEXT
    assert vrfdir.writer() == 'test'


def test_now_and_writer_without_the_variables(vrfdir, monkeypatch):
    monkeypatch.delenv('VRFDIR_TEST_NOW')
    monkeypatch.delenv('VRFDIR_TEST_WRITER')

    # a float of the current time
    assert vrfdir.now() > NOW
    assert vrfdir.TIME_RE.fullmatch(vrfdir.format_time(vrfdir.now()))
    assert vrfdir.writer() == vrfdir.version_string()
    assert vrfdir.WRITER_RE.fullmatch(vrfdir.writer())


@pytest.mark.parametrize('value', ['', 'x', '1.5', '1767225600Z'])
def test_invalid_now_of_the_tests(vrfdir, monkeypatch, value):
    monkeypatch.setenv('VRFDIR_TEST_NOW', value)

    with pytest.raises(vrfdir.VrfdirError) as e:
        vrfdir.now()

    assert str(e.value) == 'invalid value of VRFDIR_TEST_NOW: %a' % value


@pytest.mark.parametrize('value', ['', 'a b', 'café'])
def test_invalid_writer_of_the_tests(vrfdir, monkeypatch, value):
    monkeypatch.setenv('VRFDIR_TEST_WRITER', value)

    with pytest.raises(vrfdir.VrfdirError) as e:
        vrfdir.writer()

    assert str(e.value) == 'invalid value of VRFDIR_TEST_WRITER: %a' % value


@pytest.mark.parametrize('secs, text', [
    (0, '1970-01-01T00:00:00Z'),
    (NOW, NOW_TEXT),
    (NOW + 0.999, NOW_TEXT),
    (951782400, '2000-02-29T00:00:00Z'),
])
def test_format_time(vrfdir, secs, text):
    assert vrfdir.format_time(secs) == text
    assert vrfdir.time_for_info(text) == \
        text.replace('T', ' ').replace('Z', ' UTC')


@pytest.mark.parametrize('entry, text', [
    ({'mtime': 0}, '1970-01-01T00:00:00Z'),
    ({'mtime': NOW * 10**9 + 999999999}, NOW_TEXT),
    ({'mtime': -1}, '1969-12-31T23:59:59Z'),
    ({}, '-' + ' ' * 19),
])
def test_mtime_for_list(vrfdir, entry, text):
    assert vrfdir.mtime_for_list(entry) == text


# The example of FORMAT.md, which describes the format for other
# programs: the manifest.json in it is what vrfdir writes, and its
# checksum is the SHA-256 of the bytes which it lists.
def test_example_of_format_md(vrfdir):
    path = os.path.join(SRCDIR, 'docs', 'FORMAT.md')
    with open(path, encoding='utf-8') as f:
        text = f.read()

    example = text.split('\n## Example\n', 1)[1].split('\n## ', 1)[0]

    # the indented blocks of the section
    blocks = []
    block = None
    for line in example.split('\n'):
        if line.startswith('    '):
            if block is None:
                block = []
                blocks.append(block)
            block.append(line[4:])
        else:
            block = None

    assert len(blocks) == 2
    manifest = '\n'.join(blocks[0]) + '\n'

    repo = load(vrfdir, manifest)
    assert repo.dump_json() == manifest

    stream = b''.join(ast.literal_eval('b' + line) if '\\x' in line
                      else ast.literal_eval(line).encode('utf-8')
                      for line in blocks[1])
    assert repo.checksum == 'sha256:' + hashlib.sha256(stream).hexdigest()
    assert repo.checksum == checksum_of(json.loads(manifest)['files'], 4,
                                        repo.created, repo.modified)


def test_write_and_open(vrfdir, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / '.vrfdir').mkdir()
    repo = vrfdir.VrfdirRepo()
    repo.files['a'] = entry()
    repo.files['café'] = entry('md5:' + MD5_EMPTY, 0)

    repo.write()
    opened = vrfdir.VrfdirRepo.open()

    assert opened.files == repo.files
    assert opened.created is None
    assert opened.modified == {'time': NOW_TEXT, 'writer': 'test'}
    assert sorted(os.listdir('.vrfdir')) == ['manifest.json']


def test_open_reads_the_legacy_file_and_write_converts_it(
        vrfdir, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / '.vrfdir').mkdir()
    (tmp_path / '.vrfdir' / 'hashes.json').write_text(LEGACY_GOLDEN)

    repo = vrfdir.VrfdirRepo.open()

    assert repo.legacy
    assert sorted(repo.files) == ['café', 'dir/a', 'empty']
    # reading changes nothing
    assert os.listdir('.vrfdir') == ['hashes.json']

    repo.write()

    # The backup is the old file converted, the content is the same.
    # The new file has the time of the conversion.
    assert sorted(os.listdir('.vrfdir')) == ['manifest.json',
                                             'manifest.json.bak']
    with open('.vrfdir/manifest.json.bak', encoding='utf-8') as f:
        assert f.read() == CONVERTED
    with open('.vrfdir/manifest.json', encoding='utf-8') as f:
        written = json.loads(f.read())
    assert written['created'] is None
    assert written['modified'] == {'time': NOW_TEXT, 'writer': 'test'}
    assert written['files'] == json.loads(CONVERTED)['files']

    again = vrfdir.VrfdirRepo.open()
    assert not again.legacy
    assert again.files == repo.files


def test_open_prefers_manifest_json(vrfdir, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / '.vrfdir').mkdir()
    (tmp_path / '.vrfdir' / 'hashes.json').write_text(LEGACY_GOLDEN)
    (tmp_path / '.vrfdir' / 'manifest.json').write_text(make_json({}))

    assert vrfdir.VrfdirRepo.open().files == {}
