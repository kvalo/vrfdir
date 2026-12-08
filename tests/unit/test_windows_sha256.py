# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

# SHA-256 of the cryptography of Windows (WindowsSha256), which vrfdir
# uses on Windows instead of hashlib. Most of these run only on Windows.

import errno
import hashlib
import logging
import os
import sys
import types

import pytest

windows = pytest.mark.skipif(sys.platform != 'win32',
                             reason='the SHA-256 of Windows')

# STATUS_UNSUCCESSFUL, as the signed NTSTATUS which bcrypt.dll returns
FAILED = -0x3fffffff


@pytest.mark.skipif(sys.platform == 'win32', reason='hashlib elsewhere')
def test_hashlib_elsewhere(vrfdir):
    assert type(vrfdir.new_hash('sha256')) is type(hashlib.sha256())


def test_md5_is_hashlib(vrfdir):
    assert type(vrfdir.new_hash('md5')) is type(hashlib.md5())


@windows
def test_new_hash(vrfdir):
    assert isinstance(vrfdir.new_hash('sha256'), vrfdir.WindowsSha256)
    assert [type(h) for h in vrfdir.Digests('sha256', 'md5').hashes] == [
        vrfdir.WindowsSha256, type(hashlib.md5())]


# the same checksums as hashlib, in one update and in many as
# file_digest() gives them
@windows
@pytest.mark.parametrize('size', [0, 1, 55, 56, 63, 64, 65, 1000,
                                  2 ** 18, 2 ** 18 + 7, 3 * 2 ** 18 + 1])
def test_same_as_hashlib(vrfdir, size):
    data = os.urandom(size)

    h = vrfdir.new_hash('sha256')
    if size:
        h.update(memoryview(bytearray(data)))
    assert h.hexdigest() == hashlib.sha256(data).hexdigest()

    h = vrfdir.new_hash('sha256')
    buf = bytearray(1000)
    for start in range(0, size, 1000):
        chunk = data[start:start + 1000]
        buf[:len(chunk)] = chunk
        h.update(memoryview(buf)[:len(chunk)])
    assert h.hexdigest() == hashlib.sha256(data).hexdigest()


@windows
def test_file(vrfdir, tmp_path):
    path = tmp_path / 'file'
    data = os.urandom(5 * 2 ** 18 + 3)
    path.write_bytes(data)

    ((sha256, md5), size, _) = vrfdir.checksums_and_size(
        str(path), ['sha256', 'md5'])

    assert sha256 == hashlib.sha256(data).hexdigest()
    assert md5 == hashlib.md5(data).hexdigest()
    assert size == len(data)


# a bcrypt.dll whose SHA-256 cannot be opened
def fake_bcrypt(open_status):
    def returns(status):
        return lambda *args: status

    return types.SimpleNamespace(
        BCryptOpenAlgorithmProvider=returns(open_status),
        BCryptCreateHash=returns(0), BCryptHashData=returns(0),
        BCryptFinishHash=returns(0), BCryptDestroyHash=returns(0))


# without bcrypt.dll vrfdir uses hashlib, and says it with --debug
@windows
def test_no_bcrypt(vrfdir, monkeypatch, caplog):
    def missing(name):
        raise OSError(errno.ENOENT, 'cannot find %s' % name)

    monkeypatch.setattr(vrfdir.WindowsSha256, 'cng', None)
    monkeypatch.setattr(vrfdir.ctypes, 'WinDLL', missing)
    caplog.set_level(logging.DEBUG, logger='vrfdir')

    assert type(vrfdir.new_hash('sha256')) is type(hashlib.sha256())
    assert type(vrfdir.new_hash('sha256')) is type(hashlib.sha256())
    assert vrfdir.WindowsSha256.cng is False
    assert caplog.messages == [
        'no SHA-256 of Windows, using hashlib: cannot find bcrypt']


@windows
def test_no_sha256_in_bcrypt(vrfdir, monkeypatch, caplog):
    monkeypatch.setattr(vrfdir.WindowsSha256, 'cng', None)
    monkeypatch.setattr(vrfdir.ctypes, 'WinDLL',
                        lambda name: fake_bcrypt(FAILED))
    caplog.set_level(logging.DEBUG, logger='vrfdir')

    assert type(vrfdir.new_hash('sha256')) is type(hashlib.sha256())
    assert caplog.messages == [
        'no SHA-256 of Windows, using hashlib: Windows cannot calculate '
        'SHA-256 (NTSTATUS 0xC0000001)']


@windows
def test_uses_bcrypt(vrfdir, monkeypatch, caplog):
    monkeypatch.setattr(vrfdir.WindowsSha256, 'cng', None)
    caplog.set_level(logging.DEBUG, logger='vrfdir')

    assert isinstance(vrfdir.new_hash('sha256'), vrfdir.WindowsSha256)
    assert caplog.messages == ['SHA-256 by the cryptography of Windows']


# a failure of bcrypt.dll is an OSError, which the callers report as
# a file which cannot be read
@windows
@pytest.mark.parametrize('function', ['BCryptCreateHash', 'BCryptHashData',
                                      'BCryptFinishHash'])
def test_failure(vrfdir, monkeypatch, tmp_path, function):
    (bcrypt, _) = vrfdir.WindowsSha256.load()
    monkeypatch.setattr(bcrypt, function, lambda *args: FAILED)
    path = tmp_path / 'file'
    path.write_bytes(b'data\n')

    with pytest.raises(OSError) as e:
        vrfdir.checksums_and_size(str(path), ['sha256'])

    assert e.value.errno == errno.EIO
    assert vrfdir.error_reason(e.value) == (
        'Windows cannot calculate SHA-256 (NTSTATUS 0xC0000001)')


# what --version and info --full show as SHA-256
def test_implementation(vrfdir):
    expected = ('Windows CNG' if sys.platform == 'win32'
                else 'hashlib (OpenSSL)')

    assert vrfdir.sha256_implementation() == expected


# a Python without OpenSSL has the SHA-256 of HACL*, _sha2 since 3.12
def test_implementation_without_openssl(vrfdir, monkeypatch):
    sha2 = pytest.importorskip('_sha2')
    monkeypatch.setattr(vrfdir, 'new_hash', lambda algorithm: sha2.sha256())

    assert vrfdir.sha256_implementation() == 'hashlib (HACL*)'
