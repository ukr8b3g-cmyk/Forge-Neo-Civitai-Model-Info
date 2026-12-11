"""Local gallery files. The model itself is only ever opened for reading."""
import hashlib
import json
import os
import re
import stat
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

GALLERY_LOCKS = [threading.Lock() for _ in range(32)]
ASSET_KEY = re.compile('[0-9a-f]{64}')
EXAMPLES_SUFFIX = '.examples'
_MODEL_HASHES = OrderedDict()
_MODEL_HASH_LOCK = threading.Lock()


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
    return model.with_name(model.name + '.examples.json')


class ExampleFiles:
    def __init__(self, model, numbers=None):
        self.model = model
        self.numbers = dict(numbers or {})

    def path(self, number):
        return self.model.with_name(f'{self.model.stem}_{number}.webp')

    def put(self, key, data, source=None):
        if image_exists(self, key):
            return
        # Exclusive creation protects images from other tools and other installations.
        number = 0
        while True:
            path = self.path(number)
            number += 1
            if os.path.lexists(path):
                continue
            try:
                if source:
                    try:
                        os.link(source, path)
                    except FileExistsError:
                        raise
                    except OSError:
                        source = None
                if not source:
                    with path.open('xb') as out:
                        try:
                            out.write(data)
                        except OSError:
                            out.close()
                            path.unlink(missing_ok=True)
                            raise
            except FileExistsError:
                continue
            self.numbers[key] = number - 1
            return


def legacy_examples_path(model):
    return model.with_name(model.name + EXAMPLES_SUFFIX)


def is_examples_folder(path):
    model_name = path.name.removesuffix(EXAMPLES_SUFFIX)
    return model_name != path.name and bool(model_name) and path.with_name(model_name).is_file()


def model_hash(model):
    return _model_digest(model, read=True)


def _file_key(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _model_digest(model, *, read, key=None):
    if key is None:
        key = (model, *_file_key(model.stat()))
    with _MODEL_HASH_LOCK:
        cached = _MODEL_HASHES.get(key)
        if cached is not None:
            _MODEL_HASHES.move_to_end(key)
            return cached
    if not read:
        return None
    digest = hashlib.sha256()
    with model.open('rb') as source:
        opened = _file_key(os.fstat(source.fileno()))
        # Path.stat and fstat can report different ctime on Windows.
        if opened[:-1] != key[1:-1]:
            raise OSError('The model changed before hashing')
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
        if _file_key(os.fstat(source.fileno())) != opened:
            raise OSError('The model changed while hashing')
    if _file_key(model.stat()) != key[1:]:
        raise OSError('The model changed while hashing')
    result = digest.hexdigest()
    with _MODEL_HASH_LOCK:
        _MODEL_HASHES[key] = result
        _MODEL_HASHES.move_to_end(key)
        if len(_MODEL_HASHES) > 256:
            _MODEL_HASHES.popitem(last=False)
    return result


def _verified_gallery_digest(model, stamp, sha, *, verify_hash):
    key = (model, *_file_key(model.stat()))
    if list(key[3:5]) != stamp:
        return None
    digest = _model_digest(model, read=False, key=key)
    if digest is not None and not verify_hash:
        return digest

    # This bounded, local cache is separate from the shared portable index.
    # Slot collisions only cause misses: the complete fingerprint is checked.
    ident = identity(model)
    home = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.cache')
    slot = home / 'Forge-Neo-Model-Gallery' / 'verified-models-v1' / ident[:3]
    fingerprint = hashlib.sha256(repr((ident, key[1:])).encode('ascii')).digest()
    try:
        with slot.open('rb') as cached:
            record = cached.read(65)
        if len(record) == 64 and record[:32] == fingerprint:
            return record[32:].hex()
    except OSError:
        pass

    if not verify_hash:
        return None
    if digest is None:
        digest = _model_digest(model, read=True, key=key)
    if digest != sha or _file_key(model.stat()) != key[1:]:
        return None
    try:
        atomic_write(slot, fingerprint + bytes.fromhex(digest))
    except OSError:
        # Details still work on a profile with an unwritable cache.
        pass
    return digest


def matches_model(model, saved_stamp, stamp, sha, *, verify_hash=True, gallery_proof=False):
    if saved_stamp == stamp:
        return True
    if not (isinstance(saved_stamp, list) and saved_stamp and saved_stamp[0] == stamp[0]
            and isinstance(sha, str) and ASSET_KEY.fullmatch(sha.lower())):
        return False
    sha = sha.lower()
    if gallery_proof:
        return _verified_gallery_digest(model, stamp, sha, verify_hash=verify_hash) == sha
    digest = model_hash(model) if verify_hash else _model_digest(model, read=False)
    return digest == sha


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
    if isinstance(folder, ExampleFiles):
        number = folder.numbers.get(key)
        if number is None:
            raise FileNotFoundError(key)
        return folder.path(number)
    return folder / (key + '.webp')


def put_example(folder, key, data):
    if isinstance(folder, ExampleFiles):
        folder.put(key, data)
    else:
        atomic_write(asset(folder, key), data)


def cover_path(model):
    return model.with_name(model.stem + '.preview.webp')


def _read_examples(model, stamp, folder=None, *, verify_hash=True):
    path = folder / 'gallery.json' if folder is not None else examples_path(model)
    try:
        if (folder is not None and linked(folder)) or linked(path):
            return folder, {}
        state = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(state, dict):
            return folder, {}
        saved_stamp = state.get('signature')
        if not matches_model(model, saved_stamp, stamp, state.get('sha256'),
                             verify_hash=verify_hash, gallery_proof=True):
            return folder, {}
        rows = state.get('images')
        if not isinstance(rows, list):
            return folder, {}
        if folder is None:
            numbers = state.get('files')
            if not isinstance(numbers, dict):
                return folder, {}
            folder = ExampleFiles(model, {key: value for key, value in numbers.items()
                                         if ASSET_KEY.fullmatch(key) and type(value) is int and value >= 0})
        state['images'] = [row for row in rows if isinstance(row, dict)
                           and isinstance(row.get('key'), str) and ASSET_KEY.fullmatch(row['key'])
                           and image_exists(folder, row['key'])]
        state['signature'] = stamp
        return folder, state
    except (OSError, ValueError, RecursionError):
        return folder, {}


def read_examples(model, stamp):
    return _read_examples(model, stamp)[1]


def image_exists(folder, key):
    try:
        path = asset(folder, key)
        return path.is_file() and not linked(path)
    except FileNotFoundError:
        return False


def gallery_state(model, legacy, stamp, *, verify_hash=True):
    files, state = _read_examples(model, stamp, verify_hash=verify_hash)
    if state:
        return files, state
    files, state = _read_examples(model, stamp, legacy_examples_path(model), verify_hash=verify_hash)
    return (files, state) if state else (legacy, read_state(legacy, stamp))


def prepare_examples(model, legacy, stamp):
    if os.path.lexists(examples_path(model)) and linked(examples_path(model)):
        raise OSError('The examples index is a link')
    previous, state = gallery_state(model, legacy, stamp)
    if isinstance(previous, ExampleFiles):
        return previous, state
    folder = ExampleFiles(model)
    if state:
        rows = [row for row in state.get('images', []) if image_exists(previous, row['key'])]
        for row in rows:
            key = row['key']
            source = asset(previous, key)
            folder.put(key, source.read_bytes(), source)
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
                with tempfile.NamedTemporaryFile(dir=image.parent, delete=False) as temp:
                    staged = Path(temp.name)
                try:
                    staged.unlink()
                    os.link(source, staged)
                    os.replace(staged, image)
                finally:
                    staged.unlink(missing_ok=True)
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
    if isinstance(folder, ExampleFiles):
        state['files'] = {row['key']: folder.numbers[row['key']] for row in state.get('images', [])
                          if image_exists(folder, row['key'])}
        path = examples_path(model)
        if os.path.lexists(path) and (linked(path) or not path.is_file()):
            raise OSError('The examples index is not a regular file')
        atomic_write(path, json.dumps(state, ensure_ascii=False, indent=2).encode('utf-8'))
    else:
        write_state(folder, state)
