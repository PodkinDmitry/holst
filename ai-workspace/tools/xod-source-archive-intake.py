"""Offline exact GitHub source ZIP intake; no launch, network or release.
Supply independently verified commit/tree IDs, raw commit bytes and census.
Only a fresh scratch directory is created after complete archive verification.
"""
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import zipfile
import zlib


def need(ok, why):
    if not ok:
        raise ValueError(why)


def object_bytes(kind, raw):
    return kind.encode('ascii') + b' ' + str(len(raw)).encode('ascii') + b'\0' + raw


def oid(kind, raw):
    return hashlib.sha1(object_bytes(kind, raw)).hexdigest()


def admit(archive, dest, commit_raw, commit, tree, count, size):
    archive, dest = Path(archive), Path(dest).absolute()
    need(all(re.fullmatch('[0-9a-f]{40}', x) for x in (commit, tree)), 'Invalid identity')
    need(oid('commit', commit_raw) == commit and commit_raw.startswith(('tree '+tree+'\n').encode()), 'Commit object differs')
    need(type(count) is int and 0 < count <= 2000 and type(size) is int and 0 < size <= 64*1024*1024, 'Invalid census')
    need(not dest.exists() and not dest.is_symlink() and dest.parent.resolve(strict=True) == dest.parent, 'Fresh private scratch required')
    need(archive.is_file() and archive.stat().st_size <= 64*1024*1024, 'Invalid archive size')
    files, seen, dirs, roots = {}, set(), set(), set()
    total = 0
    with zipfile.ZipFile(archive) as z:
        need(len(z.infolist()) <= 4000, 'Too many ZIP entries')
        for info in z.infolist():
            name = info.filename
            parts = name.rstrip('/').split('/')
            need(name == info.orig_filename and all(p not in ('', '.', '..') and p.casefold() != '.git' and '\\' not in p and ':' not in p and all(ord(c) >= 32 and ord(c) != 127 for c in p) for p in parts), 'Invalid ZIP path')
            key = '/'.join(parts)
            need(key not in seen, 'Duplicate ZIP path'); seen.add(key); roots.add(parts[0])
            mode = info.external_attr >> 16
            need(not info.flag_bits & 1 and stat.S_IFMT(mode) in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG), 'Unsupported ZIP entry')
            if info.is_dir():
                dirs.add(key); continue
            need(len(parts) > 1 and not mode & 0o111, 'Unsupported file path or mode')
            total += info.file_size
            need(total <= size and len(files) < count, 'ZIP census exceeds pin')
            raw = z.read(info)
            need(len(raw) == info.file_size, 'ZIP size differs')
            files['/'.join(parts[1:])] = raw
    need(len(roots) == 1 and len(files) == count and total == size, 'ZIP census differs')
    root = next(iter(roots))
    need(all(any((root+'/'+p).startswith(d+'/') for p in files) for d in dirs), 'Unexpected empty ZIP directory')
    # Reconstruct canonical Git trees from raw bytes without executing repository files.
    nodes = {}; objects = {}
    for name, raw in files.items():
        parts = name.split('/'); node = nodes
        for p in parts[:-1]:
            node = node.setdefault(p, {})
            need(type(node) is dict, 'File/directory collision')
        need(parts[-1] not in node, 'File/directory collision')
        h = oid('blob', raw); objects[h] = ('blob', raw); node[parts[-1]] = h
    def make_tree(node):
        rows = []
        for name, v in node.items():
            is_dir = type(v) is dict
            n = name.encode('utf-8'); h = make_tree(v) if is_dir else v
            rows.append((n + (b'/' if is_dir else b''), (b'40000' if is_dir else b'100644') + b' ' + n + b'\0' + bytes.fromhex(h)))
        raw = b''.join(row for _, row in sorted(rows)); h = oid('tree', raw); objects[h] = ('tree', raw); return h
    need(make_tree(nodes) == tree, 'Exact full Git tree differs')
    objects[commit] = ('commit', commit_raw)
    # No original history is invented: a verified single-commit shallow checkout.
    dest.mkdir(mode=0o700)
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0')
    def git(*args):
        return subprocess.check_output(['git','-C',str(dest),*args],env=env).strip()
    git('init','--quiet','--template=','--object-format=sha1')
    for h,(kind,raw) in objects.items():
        p = dest/'.git/objects'/h[:2]/h[2:]; p.parent.mkdir(exist_ok=True)
        p.write_bytes(zlib.compress(object_bytes(kind,raw)))
    if b'\nparent ' in commit_raw.split(b'\n\n',1)[0]:
        (dest/'.git/shallow').write_text(commit+'\n',encoding='ascii')
    git('update-ref','HEAD',commit)
    git('read-tree',tree)
    for name,raw in files.items():
        p=dest/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(raw); p.chmod(0o644)
    need(git('rev-parse','HEAD').decode() == commit and git('write-tree').decode() == tree and not git('status','--porcelain','--untracked-files=all') and not git('diff','HEAD','--name-only'), 'Reconstructed checkout differs')
    return {'commit':commit,'tree':tree,'files':count,'bytes':size,'status':'EXACT_SOURCE_ONLY_CHECKOUT'}
