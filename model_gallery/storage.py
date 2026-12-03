"""Local gallery files. The model itself is only ever opened for reading."""
import hashlib
import json
import os
import re
import stat
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

GALLERY_LOCKS = [threading.Lock() for _ in range(32)]
ASSET_KEY = re.compile('[0-9a-f]{64}')
EXAMPLES_SUFFIX = '.examples'


def identity(path):
    return hashlib.sha256(os.fsencode(os.path.normcase(os.path.abspath(path)))).hexdigest()


def signature(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns]


def linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def gallery_lock_index(path):
    return int(identity(path), 16) % len(GALLERY_LOCKS)


def examples_path(model):
    return model.with_name(model.name + EXAMPLES_SUFFIX)


def is_examples_folder(path):
    model_name = path.name.removesuffix(EXAMPLES_SUFFIX)
    return model_name != path.name and bool(model_name) and path.with_name(model_name).is_file()


def model_hash(model):
    info = model.stat()
    return _model_hash(model, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@lru_cache(maxsize=256)
def _model_hash(model, device, inode, size, mtime_ns, ctime_ns):
    digest = hashlib.sha256()
    with model.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def matches_model(model, saved_stamp, stamp, sha):
    if saved_stamp == stamp:
        return True
    return bool(isinstance(saved_stamp, list) and saved_stamp and saved_stamp[0] == stamp[0]
                and isinstance(sha, str) and ASSET_KEY.fullmatch(sha.lower()) and model_hash(model) == sha.lower())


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
    except (OSError, ValueError, RecursionError):
        return {}
    return state if isinstance(state, dict) and state.get('signature') == stamp else {}


def write_state(folder, state):
    atomic_write(folder / 'gallery.json', json.dumps(state, ensure_ascii=False, indent=2).encode('utf-8'))


def asset(folder, key):
    if not ASSET_KEY.fullmatch(key):
        raise ValueError('作例を特定できません。')
    return folder / (key + '.webp')


def cover_path(model):
    return model.with_name(model.stem + '.preview.webp')


def read_examples(model, stamp):
    folder = examples_path(model)
    path = folder / 'gallery.json'
    try:
        if linked(folder) or linked(path):
            return {}
        state = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(state, dict) or not matches_model(model, state.get('signature'), stamp, state.get('sha256')):
            return {}
        rows = state.get('images')
        if not isinstance(rows, list):
            return {}
        state['images'] = [row for row in rows if isinstance(row, dict)
                           and isinstance(row.get('key'), str) and ASSET_KEY.fullmatch(row['key'])
                           and image_exists(folder, row['key'])]
        state['signature'] = stamp
        return state
    except (OSError, ValueError, RecursionError):
        return {}


def image_exists(folder, key):
    path = asset(folder, key)
    try:
        return path.is_file() and not linked(path)
    except FileNotFoundError:
        return False


def gallery_state(model, legacy, stamp):
    state = read_examples(model, stamp)
    return (examples_path(model), state) if state else (legacy, read_state(legacy, stamp))


def prepare_examples(model, legacy, stamp):
    folder = examples_path(model)
    folder.mkdir(exist_ok=True)
    if linked(folder):
        raise OSError('The examples directory is a link')
    state = read_examples(model, stamp)
    if state:
        return folder, state
    state = read_state(legacy, stamp)
    if state:
        rows = [row for row in state.get('images', []) if image_exists(legacy, row['key'])]
        for row in rows:
            key = row['key']
            if not image_exists(folder, key):
                source, dest = asset(legacy, key), asset(folder, key)
                try:
                    os.link(source, dest)
                except FileExistsError:
                    pass
                except OSError:
                    atomic_write(dest, source.read_bytes())
        state = dict(state, images=rows)
        write_examples(model, folder, state)
    return folder, state


def share_example_data(model, folder, rows):
    """Keep native covers and gallery images readable as ordinary files, sharing identical bytes."""
    by_size = {}
    cover = cover_path(model)
    if cover.is_file() and not linked(cover):
        by_size[cover.stat().st_size] = [cover]
    for row in rows:
        key = row['key']
        if not image_exists(folder, key):
            continue
        image = asset(folder, key)
        candidates = by_size.setdefault(image.stat().st_size, [])
        for source in candidates:
            if source.samefile(image):
                break
            if source.read_bytes() != image.read_bytes():
                continue
            # Replace only the managed copy. A failed link leaves both files intact.
            try:
                with tempfile.TemporaryDirectory(dir=folder) as temp:
                    staged = Path(temp) / 'image.webp'
                    os.link(source, staged)
                    os.replace(staged, image)
            except OSError:
                pass
            break
        else:
            candidates.append(image)


def write_examples(model, folder, state):
    if not state.get('sha256'):
        state['sha256'] = model_hash(model)
    if signature(model) != state['signature']:
        raise OSError('The model changed while saving examples')
    share_example_data(model, folder, state.get('images', []))
    write_state(folder, state)
