# SPDX-FileCopyrightText: 2026 Kalle Valo
# SPDX-License-Identifier: GPL-3.0-or-later

# tools/dist, the archives of a release. It needs pandoc for the HTML,
# the tests are skipped without it.

import html.parser
import os
import posixpath
import shutil
import subprocess
import tarfile
import zipfile

import pytest

from conftest import SRCDIR, load_script

if shutil.which('pandoc') is None:
    pytest.skip('no pandoc', allow_module_level=True)

DOCUMENTS = ['LICENSES/GPL-3.0-or-later.txt', 'README.html', 'README.md',
             'doc/CHANGELOG.html', 'doc/CHANGELOG.md', 'doc/MANUAL.html',
             'doc/MANUAL.md']


@pytest.fixture(scope='module')
def dist():
    return load_script('dist', os.path.join(SRCDIR, 'tools', 'dist'))


def git(*args):
    return subprocess.run(['git', '-C', SRCDIR] + list(args), check=True,
                          stdout=subprocess.PIPE).stdout


def git_show(path):
    return git('show', 'HEAD:' + path)


@pytest.fixture(scope='module')
def archives(dist, tmp_path_factory):
    return dist.build('HEAD', str(tmp_path_factory.mktemp('dist')))


def top(dist):
    return 'vrfdir-%s' % dist.version_of(git_show('src/vrfdir'))


def tar_files(dist, archives):
    with tarfile.open(archives[0]) as tar:
        return {m.name[len(top(dist)) + 1:]: tar.extractfile(m).read()
                for m in tar.getmembers()}


def test_names(dist, archives):
    tar, zip_ = archives

    assert os.path.basename(tar) == '%s.tar.gz' % top(dist)
    assert os.path.basename(zip_) == '%s-windows.zip' % top(dist)


def test_tar(dist, archives):
    with tarfile.open(archives[0]) as tar:
        members = {m.name: m for m in tar.getmembers()}

        assert sorted(members) == ['%s/%s' % (top(dist), name) for name in
                                   DOCUMENTS + ['vrfdir', 'vrfdir-gui']]
        for source, name, _, program in dist.FILES:
            member = members['%s/%s' % (top(dist), name)]
            assert member.isfile()
            assert member.mode == (0o755 if program else 0o644)
            assert (member.uid, member.gid) == (0, 0)
            assert tar.extractfile(member).read() == git_show(source)
        for name in ('README.html', 'doc/CHANGELOG.html', 'doc/MANUAL.html'):
            assert members['%s/%s' % (top(dist), name)].mode == 0o644


# the names of Windows: vrfdir-gui runs the vrfdir.py next to it
def test_zip(dist, archives):
    with zipfile.ZipFile(archives[1]) as z:
        names = z.namelist()

        assert sorted(names) == ['%s/%s' % (top(dist), name) for name in
                                 DOCUMENTS + ['vrfdir-gui.pyw', 'vrfdir.py']]
        for source, _, name, _ in dist.FILES:
            assert z.read('%s/%s' % (top(dist), name)) == git_show(source)

    # the same HTML in both
    files = tar_files(dist, archives)
    with zipfile.ZipFile(archives[1]) as z:
        for name in ('README.html', 'doc/CHANGELOG.html', 'doc/MANUAL.html'):
            assert z.read('%s/%s' % (top(dist), name)) == files[name]


def test_same_bytes_every_time(dist, archives, tmp_path):
    again = dist.build('HEAD', str(tmp_path))

    for first, second in zip(archives, again):
        with open(first, 'rb') as f1, open(second, 'rb') as f2:
            assert f1.read() == f2.read()


class Page(html.parser.HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids = set()
        self.links = []
        self.title = ''
        self.in_title = False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids.add(attrs['id'])
        if tag == 'a' and 'href' in attrs:
            self.links.append(attrs['href'])
        self.in_title = tag == 'title'

    def handle_endtag(self, tag):
        self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def pages(dist, archives):
    files = tar_files(dist, archives)
    return {name: Page(files[name].decode('utf-8'))
            for name in ('README.html', 'doc/CHANGELOG.html',
                         'doc/MANUAL.html')}


def test_titles(dist, archives):
    titles = {name: page.title for name, page in pages(dist, archives).items()}

    assert titles == {'README.html': 'vrfdir',
                      'doc/CHANGELOG.html': 'Changelog',
                      'doc/MANUAL.html': 'vrfdir user manual'}


# the tables of GitHub are tables, not lines of text with |
def test_tables(dist, archives):
    files = tar_files(dist, archives)

    for name in ('README.html', 'doc/MANUAL.html'):
        assert b'<table' in files[name], name
    for name in ('README.html', 'doc/CHANGELOG.html', 'doc/MANUAL.html'):
        assert b'<p>|' not in files[name], name


# no stylesheet of pandoc, the browser shows the pages in its own style
def test_no_document_style(dist, archives):
    files = tar_files(dist, archives)

    for name in ('README.html', 'doc/CHANGELOG.html', 'doc/MANUAL.html'):
        assert b'max-width' not in files[name], name
        assert b'font-family' not in files[name], name


# every link inside the archive finds its file and its heading
def test_local_links(dist, archives):
    files = tar_files(dist, archives)
    all_pages = pages(dist, archives)

    for name, page in all_pages.items():
        for link in page.links:
            if '://' in link:
                continue
            path, _, fragment = link.partition('#')
            target = (posixpath.normpath(posixpath.join(
                posixpath.dirname(name), path)) if path else name)
            assert target in files, (name, link)
            if fragment:
                assert fragment in all_pages[target].ids, (name, link)


# the files of the repository which are not in the archive are on
# GitHub, in the commit of the archive
def test_links_to_github(dist, archives):
    commit = git('rev-parse', 'HEAD').decode('ascii').strip()
    manual = pages(dist, archives)['doc/MANUAL.html']

    assert ('https://github.com/kvalo/vrfdir/blob/%s/doc/FORMAT.md'
            % commit) in manual.links
    assert not [link for link in manual.links if link.endswith('.md')
                and 'github.com' not in link]


def test_link_target(dist):
    assert dist.link_target('#a', 'doc/MANUAL.md', 'c') == '#a'
    assert dist.link_target('https://x.org/a.md', 'README.md',
                            'c') == 'https://x.org/a.md'
    assert dist.link_target('../README.md#windows', 'doc/MANUAL.md',
                            'c') == '../README.html#windows'
    assert dist.link_target('CHANGELOG.md', 'doc/MANUAL.md',
                            'c') == '../doc/CHANGELOG.html'
    assert dist.link_target('LICENSES/GPL-3.0-or-later.txt', 'README.md',
                            'c') == 'LICENSES/GPL-3.0-or-later.txt'
    assert dist.link_target('doc/TODO.md', 'README.md', 'c') == (
        'https://github.com/kvalo/vrfdir/blob/c/doc/TODO.md')


def test_no_version(dist):
    with pytest.raises(SystemExit) as e:
        dist.version_of(b"VERSION = 1\n")

    assert e.value.code == 'dist: no VERSION in src/vrfdir'


def test_no_pandoc(dist, monkeypatch):
    monkeypatch.setenv('PATH', '')

    with pytest.raises(SystemExit) as e:
        dist.pandoc([], b'')

    assert e.value.code == 'dist: pandoc not found, install pandoc'
