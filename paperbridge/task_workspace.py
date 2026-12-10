"""Own engine scratch files; recover abandoned tasks without touching caches."""
import json
import os
import shutil
import tempfile
from pathlib import Path

OWNER='paperbridge.engine-task.v1'
MARKER='.paperbridge-task.json'
LOCK='.paperbridge-task.lock'


def lock(stream):
    stream.seek(0)
    if os.name=='nt':
        import msvcrt
        msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
    else:
        import fcntl
        fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)


def unlock(stream):
    stream.seek(0)
    if os.name=='nt':
        import msvcrt
        msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
    else:
        import fcntl
        fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def remove_owned(root,path):
    # Never follow a junction/symlink or remove a user-selected output folder.
    if path.parent!=root or not path.name.startswith('paperbridge-engine-'):return False
    if path.is_symlink() or getattr(path,'is_junction',lambda:False)():return False
    if any(p.is_symlink() or getattr(p,'is_junction',lambda:False)() for p in path.rglob('*')):return False
    try:
        metadata=json.loads((path/MARKER).read_text(encoding='utf-8'))
        if not isinstance(metadata,dict) or metadata.get('owner')!=OWNER:return False
        shutil.rmtree(path)
        return True
    except (OSError,ValueError):return False


def cleanup_abandoned(root):
    root=Path(root).resolve();removed=0
    for path in root.glob('paperbridge-engine-*'):
        try:
            if path.is_symlink() or getattr(path,'is_junction',lambda:False)():continue
            if not (path/MARKER).is_file() or not (path/LOCK).is_file():continue
            with (path/LOCK).open('r+b') as stream:
                lock(stream);unlock(stream)
            removed+=int(remove_owned(root,path))
        except OSError:continue  # Active or inaccessible tasks must be left alone.
    return removed


class TaskWorkspace:
    def __init__(self,root):
        self.root=Path(root).resolve();self.pending=False;self.abandoned_removed=0
    def __enter__(self):
        self.root.mkdir(parents=True,exist_ok=True)
        self.path=Path(tempfile.mkdtemp(prefix='paperbridge-engine-',dir=self.root))
        self.stream=(self.path/LOCK).open('w+b');self.stream.write(b'0');self.stream.flush();lock(self.stream)
        (self.path/MARKER).write_text(json.dumps({'owner':OWNER}),encoding='utf-8')
        return self
    def __exit__(self,kind,value,traceback):
        unlock(self.stream);self.stream.close()
        self.pending=not remove_owned(self.root,self.path)
        if kind is None:self.abandoned_removed=cleanup_abandoned(self.root)
        self.pending=self.path.exists()
