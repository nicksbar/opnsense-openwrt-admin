"""Transactional, bounded native syslog file ingestion; not a scheduled service.

Caller supplies a trusted log root and inventory-configured UUID. No network,
config.xml writes, AP commands, receiver activation or global retention changes.
"""
import hashlib
import os
import re
import stat
import uuid
from contextlib import closing

from ap_log_adapter import MAX_RECORD_BYTES, import_batch


def _open_directory(path):
    """Walk from / using directory descriptors; never follow a symlink component."""
    path = os.path.abspath(path)
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.split('/'):
            if component:
                next_fd = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _anchor(stream, offset):
    data = os.pread(stream.fileno(), min(offset, 64), max(0, offset - 64))
    return hashlib.sha256(data).hexdigest()


def import_file(store, log_root, router_uuid, filename, *, max_records=500, max_bytes=1048576):
    """Commit records and a durable inode cursor together, or roll back both.

    Resume after restart, append or rename. Changed/truncated cursor anchors reset
    that inode's offset; indistinguishable identical rewrites cannot be detected.
    Unterminated final records wait for newline. Oversized records are drained in
    bounded chunks with a persisted discard flag. Compressed archives are refused.
    The root/destination must be collector-owned, never an HTTP-provided path.
    """
    if type(max_records) is not int or not 1 <= max_records <= 500:
        raise ValueError('record limit must be 1–500')
    if type(max_bytes) is not int or not MAX_RECORD_BYTES < max_bytes <= 4194304:
        raise ValueError('byte limit must be 16385–4194304')
    router_uuid = str(uuid.UUID(router_uuid))
    if router_uuid not in store.sources.values():
        raise ValueError('unknown router')
    subject = 'openwrt_ap_' + uuid.UUID(router_uuid).hex
    if not re.fullmatch(re.escape(subject) + r'_\d{8}\.log(?:\.\d+)?', filename):
        raise ValueError('unmanaged log filename')
    root_fd = _open_directory(log_root)
    try:
        directory_fd = os.open(subject, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
    finally:
        os.close(root_fd)
    try:
        info = os.fstat(directory_fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError('unsafe destination directory permissions')
        fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    finally:
        os.close(directory_fd)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                info.st_uid != os.geteuid() or info.st_mode & 0o022):
            raise ValueError('unsafe log file type/permissions')
        # Text identifiers avoid platform unsigned inode overflow in SQLite.
        key = (router_uuid, str(info.st_dev), str(info.st_ino))
        counts = {'accepted': 0, 'rejected': 0, 'expired': 0, 'bytes_read': 0}
        with closing(store.connect()) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS ap_log_cursors (
                router_uuid TEXT, device TEXT, inode TEXT, offset INTEGER NOT NULL,
                anchor TEXT NOT NULL, dropping INTEGER NOT NULL, touched REAL NOT NULL,
                PRIMARY KEY(router_uuid, device, inode))''')
            db.execute('BEGIN IMMEDIATE')
            cursor = db.execute('SELECT offset, anchor, dropping FROM ap_log_cursors WHERE '
                                'router_uuid=? AND device=? AND inode=?', key).fetchone()
            offset, dropping = 0, False
            if cursor and cursor['offset'] <= info.st_size and _anchor(stream, cursor['offset']) == cursor['anchor']:
                offset, dropping = cursor['offset'], bool(cursor['dropping'])
            stream.seek(offset)
            ingest = lambda peer, payload, received_at, **metadata: store._ingest(db, peer, payload, received_at, **metadata)
            for _ in range(max_records):
                remaining = max_bytes - counts['bytes_read']
                if remaining <= 0:
                    break
                start = stream.tell()
                line = stream.readline(min(MAX_RECORD_BYTES + 1, remaining))
                counts['bytes_read'] += len(line)
                if not line:
                    break
                if dropping:
                    dropping = not line.endswith(b'\n')
                elif len(line) > MAX_RECORD_BYTES:
                    counts['rejected'] += 1
                    dropping = not line.endswith(b'\n')
                elif not line.endswith(b'\n'):
                    stream.seek(start)  # incomplete/budget-limited record; retry next time
                    break
                else:
                    result = import_batch(store, router_uuid, [line], max_records=1, ingest=ingest)
                    for name, value in result.items():
                        counts[name] += value
                offset = stream.tell()
            anchor = _anchor(stream, offset)
            db.execute('INSERT OR REPLACE INTO ap_log_cursors VALUES(?,?,?,?,?,?,?)',
                       (*key, offset, anchor, int(dropping), store.clock()))
            # Bound checkpoint history by receipt age, independently of AP removal.
            db.execute('DELETE FROM ap_log_cursors WHERE touched < ?',
                       (store.clock() - store.retention_seconds,))
            store.prune(db, store.clock())
        return counts
