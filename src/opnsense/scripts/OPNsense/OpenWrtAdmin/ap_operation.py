"""Shared nonblocking AP mutation lease (profiles, logging, legacy operations)."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import uuid

ROOT=Path('/var/db/openwrt-admin/operations')

@contextmanager
def ap_lease(router_uuid,root=None):
 ident=str(uuid.UUID(router_uuid));root=Path(root) if root is not None else ROOT
 for p in [root,*root.parents]:
  if p.is_symlink():raise ValueError('Operation lock symlink refused.')
 root.mkdir(mode=0o700,parents=True,exist_ok=True)
 if root.stat().st_uid!=os.geteuid():raise ValueError('Operation lock owner mismatch.')
 root.chmod(0o700);path=root/(ident+'.lock')
 if path.is_symlink():raise ValueError('Operation lock symlink refused.')
 with path.open('a') as lock:
  os.fchmod(lock.fileno(),0o600)
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise ValueError('Another operation is already changing this AP. Wait for its verified result.')
  yield
