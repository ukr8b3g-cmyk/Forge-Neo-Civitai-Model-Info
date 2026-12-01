"""Local gallery files. The model itself is only ever opened for reading."""
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path


def identity(path):
    return hashlib.sha256(os.fsencode(os.path.normcase(os.path.abspath(path)))).hexdigest()


def signature(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns]


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        tmp = Path(output.name)
        try:
            output.write(data)
            output.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def read_state(folder, stamp):
    try:
        state = json.loads((folder / 'gallery.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    return state if state.get('signature') == stamp else {}


def write_state(folder, state):
    atomic_write(folder / 'gallery.json', json.dumps(state, ensure_ascii=False, indent=2).encode('utf-8'))


def asset(folder, key):
    if not re.fullmatch('[0-9a-f]{64}', key):
        raise ValueError('作例を特定できません。')
    return folder / (key + '.webp')


def cover_path(model):
    return model.with_name(model.stem + '.preview.webp')
