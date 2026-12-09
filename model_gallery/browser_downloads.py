"""Download model weights to Forge's registered folders and identify local copies."""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path, PureWindowsPath
from urllib.parse import urljoin, urlsplit

import httpx

from . import browser_assets, civitai, file_actions
from .storage import identity, is_examples_folder, read_state


WEIGHTS = {'.safetensors', '.sft', '.gguf', '.ckpt', '.pt', '.pth', '.bin', '.onnx',
           '.tflite', '.mlmodel', '.h5', '.msgpack', '.param'}
ORACLE_HOST = 'objectstorage.us-phoenix-1.oraclecloud.com'
ORACLE_PREFIX = '/n/ax6ygfvpvzka/b/open-modeldb-files/o/'
HF_HOSTS = {'huggingface.co', 'www.huggingface.co', 'hf.co'}
CIVITAI_HOSTS = {'civitai.com', 'www.civitai.com', 'civitai.red', 'civitai.green'}
ACTIVE = {'queued', 'downloading', 'saving_assets'}


class EarlyAccessError(civitai.GalleryError):
    def __init__(self, deadline):
        super().__init__('Early Access', 403)
        self.deadline = deadline if isinstance(deadline, str) else ''


def valid_weight_name(value):
    name = str(value or '')
    path = PureWindowsPath(name)
    return bool(name and not re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', name)
                and not name.endswith((' ', '.')) and not path.is_reserved()
                and path.suffix.lower() in WEIGHTS)


def weight_name(value):
    if not valid_weight_name(value):
        raise civitai.GalleryError('このファイルはモデルの保存対象ではありません。')
    return str(value)


def sha_value(value):
    value = str(value or '').lower()
    return value if re.fullmatch('[0-9a-f]{64}', value) else ''


def git_value(item):
    value = str(item.get('gitBlobId') or '').lower()
    return value if re.fullmatch('[0-9a-f]{40}', value) else ''


def blob_hash(size):
    return hashlib.sha1(f'blob {size}\0'.encode('ascii'), usedforsecurity=False)


def kind_key(kind):
    value = re.sub(r'[\s_-]+', '', str(kind or '')).lower()
    return {'embedding': 'textualinversion', 'embeddings': 'textualinversion',
            'checkpoints': 'checkpoint', 'locon': 'lora', 'lycoris': 'lora', 'dora': 'lora'}.get(value, value)


def download_kind(model, file):
    return 'VAE' if kind_key(file.get('type')) == 'vae' else (model.get('type') or '')


def catalog_model_id(source, model_id):
    # CivArchive locates its detail page by model/version; ownership belongs to the model.
    return str(model_id).partition('/')[0] if source == 'archive' else str(model_id)


def download_origin(source, url):
    parsed = urlsplit(url)
    host = parsed.hostname
    if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None, 443):
        return None
    if host in CIVITAI_HOSTS and parsed.path.startswith('/api/download/models/'):
        return 'civitai' if source in ('civitai', 'archive', 'openmodeldb') else None
    if host in HF_HOSTS and '/resolve/' in parsed.path:
        return 'hf' if source in ('hf', 'archive', 'openmodeldb') else None
    if source in ('archive', 'openmodeldb'):
        if host == 'github.com' and re.match(r'^/[^/]+/[^/]+/releases/download/[^/]+/.+', parsed.path):
            return 'github'
        if host == ORACLE_HOST and parsed.path.startswith(ORACLE_PREFIX):
            return 'oracle'
        if host == 'archive.org' and parsed.path.startswith('/download/'):
            return 'archive'
    return None


def redirect_allowed(origin, url):
    parsed = urlsplit(url)
    host = parsed.hostname or ''
    if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None, 443):
        return False
    if origin == 'hf':
        return host in HF_HOSTS or host.endswith(('.hf.co', '.huggingface.co'))
    if origin == 'github':
        return host == 'github.com' or host in {'release-assets.githubusercontent.com', 'objects.githubusercontent.com',
                                                'github-releases.githubusercontent.com'}
    if origin == 'civitai':
        return (host in CIVITAI_HOSTS or host.endswith(('.civitai.com', '.civitai.red', '.civitai.green',
                                                        '.r2.cloudflarestorage.com', '.r2.dev')))
    if origin == 'oracle':
        return host == ORACLE_HOST and parsed.path.startswith(ORACLE_PREFIX)
    return origin == 'archive' and (host == 'archive.org' or host.endswith('.archive.org'))


def file_stamp(path):
    info = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 1024:
        raise OSError('Not a regular file')
    return f'{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}'


def publication(version):
    value = version.get('publishedAt') or version.get('createdAt') or ''
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp() if value else None
    except (TypeError, ValueError, OverflowError):
        return None


def registered_directory(path, roots):
    # roots() resolves every registered alias once. A later link replacement must not redirect a write.
    return path.is_dir() and path.resolve(strict=True) == path and any(path.is_relative_to(root) for root in roots)


class DownloadManager:
    def __init__(self, root, roots_callback, token_callback, detail_callback, example_limit=lambda: 20):
        self.root = Path(root)
        self.roots_callback = roots_callback
        self.token_callback = token_callback
        self.detail_callback = detail_callback
        self.example_limit = example_limit
        self.lock = threading.RLock()
        self.db_lock = threading.RLock()
        self.db_ready = False
        self.scans = {}
        self.misses = {}
        self.scan_lock = threading.RLock()
        self.records = {}
        self.pending = deque()
        self.worker = None

    @contextmanager
    def database(self):
        with self.db_lock:
            self.root.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.root / 'downloads.sqlite3', timeout=10)
            try:
                with connection:
                    if not self.db_ready:
                        connection.executescript('''
                            CREATE TABLE IF NOT EXISTS hashes (
                                path TEXT PRIMARY KEY, stamp TEXT NOT NULL, sha TEXT NOT NULL);
                            CREATE INDEX IF NOT EXISTS by_hash ON hashes (sha);
                            CREATE TABLE IF NOT EXISTS git_blobs (
                                path TEXT PRIMARY KEY, stamp TEXT NOT NULL, oid TEXT NOT NULL);
                            CREATE INDEX IF NOT EXISTS by_blob ON git_blobs (oid);
                            CREATE TABLE IF NOT EXISTS files (
                                source TEXT, model TEXT, version TEXT, file TEXT, path TEXT,
                                sha TEXT, base TEXT, published REAL,
                                PRIMARY KEY (source, model, version, file, path));
                            CREATE TABLE IF NOT EXISTS preferred (kind TEXT PRIMARY KEY, path TEXT);
                            CREATE TABLE IF NOT EXISTS custom_folders (kind TEXT, path TEXT, PRIMARY KEY(kind,path));
                            CREATE TABLE IF NOT EXISTS browser_preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                            CREATE TABLE IF NOT EXISTS model_marks (
                                source TEXT, model TEXT, favorite INTEGER NOT NULL, color TEXT NOT NULL,
                                PRIMARY KEY(source, model));
                        ''')
                        self.db_ready = True
                    yield connection
            finally:
                connection.close()

    def preferences(self):
        with self.database() as db:
            return {key:json.loads(value) for key,value in db.execute('SELECT key,value FROM browser_preferences')}

    def save_preferences(self, values):
        with self.database() as db:
            db.executemany('INSERT OR REPLACE INTO browser_preferences VALUES (?,?)',
                           ((key,json.dumps(value,ensure_ascii=False)) for key,value in values.items()))

    def marks(self):
        with self.database() as db:
            return [{'source': source, 'modelId': model, 'favorite': bool(favorite), 'color': color}
                    for source, model, favorite, color in db.execute('SELECT source,model,favorite,color FROM model_marks')]

    def save_mark(self, source, model, favorite, color):
        model = catalog_model_id(source, model)
        with self.database() as db:
            favorite, color = db.execute('''
                INSERT INTO model_marks (source, model, favorite, color)
                VALUES (:source, :model, COALESCE(:favorite, 0), COALESCE(:color, ''))
                ON CONFLICT(source, model) DO UPDATE SET
                    favorite = COALESCE(:favorite, model_marks.favorite),
                    color = COALESCE(:color, model_marks.color)
                RETURNING favorite, color
            ''', {'source': source, 'model': model, 'favorite': favorite, 'color': color}).fetchone()
            if not favorite and not color:
                db.execute('DELETE FROM model_marks WHERE source=? AND model=?', (source, model))
            return {'favorite': bool(favorite), 'color': color}

    def roots(self):
        groups = {}
        for kind, paths in self.roots_callback().items():
            group = []
            for path in paths:
                try:
                    path = Path(path).resolve(strict=True)
                    if path.is_dir() and path not in group:
                        group.append(path)
                except (ValueError, OSError, RuntimeError):
                    continue
            if group:
                groups.setdefault(kind_key(kind), []).extend(group)
        with self.database() as db:
            extra = db.execute('SELECT kind,path FROM custom_folders').fetchall()
        for kind, raw in extra:
            path = Path(raw)
            try:
                if path.is_dir() and path.resolve(strict=True) == path and path not in groups.get(kind, []):
                    groups.setdefault(kind, []).append(path)
            except (OSError, RuntimeError):
                continue
        return groups

    def choose_folder(self, kind, value, child=''):
        folder = self.existing_folder(value)
        if child:
            name = PureWindowsPath(child)
            if (child in ('.','..') or re.search(r'[<>:"/\\|?*\x00-\x1f]', child)
                    or child.endswith((' ', '.')) or name.is_reserved()):
                raise civitai.GalleryError('フォルダー名を確認してください。')
            folder = folder / child
            try:
                folder.mkdir()
            except FileExistsError as exc:
                raise civitai.GalleryError('同名のフォルダーまたはファイルがあります。',409) from exc
        with self.database() as db:
            db.execute('INSERT OR IGNORE INTO custom_folders VALUES (?,?)',(kind_key(kind),str(folder)))
            db.execute('INSERT OR REPLACE INTO preferred VALUES (?,?)',(kind_key(kind),str(folder)))
        with self.scan_lock:
            self.scans.clear()
            self.misses.clear()
        return self.destinations(kind)

    @staticmethod
    def existing_folder(value):
        path = Path(value)
        if not path.is_absolute() or str(path).startswith(('\\\\.\\','\\\\?\\')):
            raise civitai.GalleryError('既存フォルダーの絶対パスを指定してください。')
        if not path.is_dir():
            raise civitai.GalleryError('フォルダーが見つかりません。',404)
        return path.resolve(strict=True)

    def browse_folders(self, value):
        path = self.existing_folder(value)
        return {'path':str(path), 'parent':str(path.parent),
                'children':sorted((p.name for p in path.iterdir() if p.is_dir() and not is_examples_folder(p)),key=str.casefold),
                'drives':os.listdrives() if hasattr(os,'listdrives') else []}

    def scan(self, roots):
        """Index filenames and sizes on demand. Never hash a directory during discovery."""
        key = tuple(dict.fromkeys(roots))
        with self.scan_lock:
            now = time.monotonic()
            previous = self.scans.get(key)
            if previous and now - previous[0] < 20:
                return previous[1:]
            folders = {}
            # Only Forge's model roots are scanned recursively. A custom location
            # can be a drive root or a shared workspace with unrelated subfolders.
            recursive = {Path(p).resolve() for paths in self.roots_callback().values() for p in paths if p}
            by_name = defaultdict(list)
            by_size = defaultdict(list)
            for root in key:
                for raw, children, files in os.walk(root):
                    folder = Path(raw)
                    if root not in recursive:
                        children.clear()
                    if folder in folders:
                        children.clear()
                        continue
                    folders[folder] = root
                    regular_dirs = []
                    for name in children:
                        try:
                            if not is_examples_folder(folder / name) and not file_actions.linked(folder / name):
                                regular_dirs.append(name)
                        except OSError:
                            continue
                    children[:] = sorted(regular_dirs, key=str.casefold)
                    for name in files:
                        path = folder / name
                        if path.suffix.lower() not in WEIGHTS:
                            continue
                        try:
                            info = path.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if stat.S_ISREG(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 1024:
                            by_name[name.casefold()].append(path)
                            by_size[info.st_size].append(path)
            self.scans[key] = now, folders, by_name, by_size
            return folders, by_name, by_size

    def destination_options(self, kind):
        groups = self.roots()
        matched = groups.get(kind_key(kind), [])
        roots = matched or [folder for values in groups.values() for folder in values]
        folders, _, _ = self.scan(roots)
        previous = None
        with self.database() as db:
            result = db.execute('SELECT path FROM preferred WHERE kind=?', (kind_key(kind),)).fetchone()
            if result:
                previous = Path(result[0])
        default = previous if previous in folders else matched[0] if len(set(matched)) == 1 else None
        if default and default not in folders:
            default = None
        return {identity(folder): folder for folder in folders}, identity(default) if default else ''

    def destinations(self, kind):
        options, preferred = self.destination_options(kind)
        return {'items': [{'id': key, 'label': str(path)} for key, path in options.items()],
                'preferred': preferred}

    def known_hash(self, path, calculate=False, git=False):
        """Use signature-bound records, including the existing model information gallery."""
        try:
            stamp = file_stamp(path)
            with self.database() as db:
                query = ('SELECT oid FROM git_blobs WHERE path=? AND stamp=?' if git else
                         'SELECT sha FROM hashes WHERE path=? AND stamp=?')
                row = db.execute(query, (str(path), stamp)).fetchone()
            if row:
                return row[0]
            size, modified = (int(part) for part in stamp.rsplit(':', 2)[-2:])
            gallery = self.root.parent / identity(path)
            sha = ''
            if not git:
                try:
                    sha = sha_value(read_state(gallery, [size, modified]).get('sha256'))
                except (OSError, ValueError, AttributeError):
                    pass
            blob = blob_hash(size) if git else None
            if not sha and calculate:
                digest = hashlib.sha256()
                with path.open('rb') as handle:
                    for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b''):
                        digest.update(chunk)
                        if blob:
                            blob.update(chunk)
                sha = digest.hexdigest()
            if sha and file_stamp(path) == stamp:
                with self.database() as db:
                    db.execute('INSERT OR REPLACE INTO hashes VALUES (?,?,?)', (str(path), stamp, sha))
                    if blob:
                        db.execute('INSERT OR REPLACE INTO git_blobs VALUES (?,?,?)', (str(path), stamp, blob.hexdigest()))
                return blob.hexdigest() if blob else sha
        except (ValueError, OSError):
            pass
        return ''

    def valid_local(self, path, roots):
        try:
            return registered_directory(path.parent, roots) and not file_actions.linked(path) and path.is_file()
        except (OSError, RuntimeError):
            return False

    def indexed_hashes(self, models):
        """Fetch paths previously verified with one of the hashes in these results."""
        shas, blobs = set(), set()
        for model in models:
            for version in model.get('versions') or []:
                for item in version.get('files') or []:
                    if sha := sha_value(item.get('sha256')):
                        shas.add(sha)
                    elif oid := git_value(item):
                        blobs.add(oid)
        paths = defaultdict(list)
        if shas or blobs:
            with self.database() as db:
                for table, column, values in [('hashes', 'sha', shas), ('git_blobs', 'oid', blobs)]:
                    values = list(values)
                    for start in range(0, len(values), 500):
                        batch = values[start:start + 500]
                        marks = ','.join('?' for _ in batch)
                        for digest, path, stamp in db.execute(
                                f'SELECT {column},path,stamp FROM {table} WHERE {column} IN ({marks})', batch):
                            paths[digest].append((path, stamp))
        return paths

    def local_for(self, item, roots, names, sizes, deep, indexed, read_hash):
        git = not sha_value(item.get('sha256')) and bool(git_value(item))
        remote_hash = git_value(item) if git else sha_value(item.get('sha256'))
        lookup = tuple(roots), remote_hash, str(item.get('name') or '').casefold(), int(item.get('size') or 0)
        now = time.monotonic()
        for value, stamp in indexed.get(remote_hash, ()):
            path = Path(value)
            try:
                if self.valid_local(path, roots) and file_stamp(path) == stamp:
                    return path, False
            except OSError:
                pass
        with self.scan_lock:
            expires, ambiguous = self.misses.get(lookup, (0, False))
            if expires > now and not (deep and ambiguous):
                return None, ambiguous
        ambiguous = False
        name = str(item.get('name') or '').casefold()
        same_name = set(names.get(name, ()))
        size = int(item.get('size') or 0)
        # Name and size select candidates. Only details may read their weight bytes.
        same_size = sizes.get(size, ()) if size else ()
        for path in dict.fromkeys([*same_name, *same_size]):
            if not self.valid_local(path, roots):
                continue
            try:
                plausible_size = not size or abs(size - path.stat().st_size) <= 1024
            except OSError:
                continue
            if not plausible_size:
                continue
            if remote_hash:
                actual = read_hash(path, calculate=deep, git=git)
                if actual == remote_hash:
                    return path, False
                ambiguous |= not actual
            else:
                ambiguous = True
        with self.scan_lock:
            if len(self.misses) >= 4096:
                self.misses.clear()
            self.misses[lookup] = now + 15, ambiguous
        return None, ambiguous

    def record(self, source, model, version, item, path, sha):
        stamp = file_stamp(path)
        with self.database() as db:
            db.execute('INSERT OR REPLACE INTO hashes VALUES (?,?,?)', (str(path), stamp, sha))
            db.execute('INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?)',
                       (source, catalog_model_id(source, model['id']), str(version['id']), str(item['id']), str(path), sha,
                        version.get('base') or '', publication(version)))

    def model_records(self, source, model_id, roots):
        key = catalog_model_id(source, model_id)
        return self.library_records({source: [key]}, roots).get((source, key), {})

    def library_records(self, ids_by_source, roots):
        owned = defaultdict(dict)
        rows = []
        with self.database() as db:
            for source, ids in ids_by_source.items():
                ids = list(dict.fromkeys(ids))
                for start in range(0, len(ids), 500):
                    batch = ids[start:start + 500]
                    placeholders = ','.join('?' for _ in batch)
                    rows.extend(db.execute(f'''SELECT f.source,f.model,f.version,f.file,f.path,f.base,f.published,h.stamp,f.sha
                        FROM files f JOIN hashes h ON h.path=f.path AND h.sha=f.sha
                        WHERE f.source=? AND f.model IN ({placeholders})''', [source, *batch]))
        for source, model, version, file_id, value, base, published, stamp, sha in rows:
            path = Path(value)
            try:
                if self.valid_local(path, roots) and file_stamp(path) == stamp:
                    owned[source, model][version, file_id] = path, base, published, sha
            except OSError:
                continue
        return owned

    def account_local_states(self, entries, refresh=False):
        if not entries:
            return []
        groups = self.roots()
        roots = list(dict.fromkeys(path for group in groups.values() for path in group))
        if refresh:
            with self.scan_lock:
                self.scans.pop(tuple(roots),None)
        ids = list(dict.fromkeys(entry['modelId'] for entry in entries))
        placeholders = ','.join('?' for _ in ids)
        with self.database() as db:
            saved = db.execute(f'''SELECT f.model,f.version,f.file,f.path,h.stamp FROM files f
                JOIN hashes h ON h.path=f.path AND h.sha=f.sha
                WHERE f.source='civitai' AND f.model IN ({placeholders})''', ids).fetchall()
        confirmed = set()
        for model, version, file, value, stamp in saved:
            path = Path(value)
            try:
                if self.valid_local(path, roots) and file_stamp(path) == stamp:
                    confirmed.update(((model, version, file), (model, version, '')))
            except OSError:
                continue
        names = None
        results = []
        for entry in entries:
            key = entry['modelId'], entry['versionId'], entry['fileId']
            if key in confirmed:
                state = 'installed'
            elif entry['filename']:
                if names is None:
                    _, names, _ = self.scan(roots)
                candidates = names.get(entry['filename'].casefold(), ())
                state = 'unknown' if any(self.valid_local(path, roots) for path in candidates) else 'missing'
            else:
                state = 'unknown'
            results.append({**entry,'localState':state})
        return results

    def decorate(self, models, deep=False, version_id=''):
        if not models:
            return
        groups = self.roots()
        all_roots = list(dict.fromkeys(root for group in groups.values() for root in group))
        ids = defaultdict(list)
        for model in models:
            source = model.get('source', 'civitai')
            ids[source].append(catalog_model_id(source, model.get('id') or ''))
        library = self.library_records(ids, all_roots)
        indexed = self.indexed_hashes(models)
        read_hash = lru_cache(maxsize=None)(self.known_hash)
        # A user can explicitly store an unknown or ancillary model in a different registered root.
        for model in models:
            source = model.get('source', 'civitai')
            model_id = str(model.get('id') or '')
            versions = model.get('versions') or []
            selected = version_id or next((version['id'] for version in versions if version.get('detailLoaded')),
                                          versions[0]['id'] if versions else '')
            saved = library[source, catalog_model_id(source, model_id)]
            owned = saved.copy()
            for version in versions:
                vid = str(version.get('id') or '')
                for item in version.get('files') or []:
                    fid = str(item.get('id') or '')
                    existing = owned.get((vid, fid))
                    expected = sha_value(item.get('sha256'))
                    if existing and expected and expected != existing[3]:
                        del owned[vid, fid]
                        existing = None
                    path = existing[0] if existing else None
                    ambiguous = False
                    if not path:
                        roots = groups.get(kind_key(download_kind(model, item)), all_roots)
                        _, names, sizes = self.scan(roots)
                        verify = deep and vid == str(selected)
                        path, ambiguous = self.local_for(item, roots, names, sizes, verify, indexed, read_hash)
                        if path:
                            sha = expected or read_hash(path, calculate=verify, git=False)
                            if sha:
                                self.record(source, model, version, item, path, sha)
                            owned[vid, fid] = path, version.get('base') or '', publication(version), sha
                            saved[vid, fid] = owned[vid, fid]
                    item.update(installed=bool(path), localPath=str(path) if path else '',
                                installState='unknown' if ambiguous else 'not_installed')
            installed = list(dict.fromkeys(key[0] for key in owned))
            model.update(installed=bool(owned), installedVersions=installed,
                         installState='installed' if owned else 'not_installed')
            for version in versions:
                vid = str(version.get('id') or '')
                files = version.get('files') or []
                state = 'unknown' if not files or any(f['installState'] == 'unknown' for f in files) else 'not_installed'
                base = version.get('base') or ''
                date = publication(version)
                if vid in installed:
                    state = 'installed'
                elif owned and state != 'unknown':
                    state = 'other_version'
                    known_bases = {record[1] for record in owned.values() if record[1]}
                    if base and known_bases and base not in known_bases:
                        state = 'other_base'
                    elif base and date:
                        same_base = [fdate for _, fbase, fdate, _ in owned.values() if fbase == base]
                        if same_base and all(same_base) and date > max(same_base):
                            state = 'update_available'
                version.update(installed=vid in installed, installState=state)
                for item in version.get('files') or []:
                    item['installState'] = ('installed' if item['installed'] else
                                            'unknown' if item['installState'] == 'unknown' else
                                            'other_file' if version['installed'] else
                                            'not_installed' if state == 'unknown' else state)
            representative = next((version for version in versions if version['id'] == model.get('preferredVersion')),
                                  versions[0] if versions else None)
            if owned and representative and not representative['installed']:
                model['installState'] = ('other_version' if representative['installState'] == 'unknown'
                                         else representative['installState'])
            elif not owned and (not versions or any(v['installState'] == 'unknown' for v in versions)):
                model['installState'] = 'unknown'
        return models

    def enqueue(self, source, modelId, versionId, fileId, destination, site=None):
        if source not in {'civitai', 'hf', 'archive', 'openmodeldb'}:
            raise civitai.GalleryError('対応していない取得元です。')
        model_id, version_id, file_id = map(str, (modelId, versionId, fileId))
        token = self.token_callback() if source == 'civitai' else ''
        # A changed HEAD must never substitute a different HF revision for the selected weights.
        if source == 'civitai' and site in ('red', 'com'):
            model = self.detail_callback(source, model_id, token, version_id, site=site)
        elif source in ('hf', 'civitai'):
            model = self.detail_callback(source, model_id, token, version_id)
        else:
            model = self.detail_callback(source, model_id, token)
        if str(model.get('id')) != model_id:
            raise civitai.GalleryError('モデル情報が変更されました。詳細を開き直してください。', 409)
        version = next((v for v in model.get('versions', ()) if str(v.get('id')) == version_id), None)
        if not version:
            raise civitai.GalleryError('選択したバージョンが見つかりません。', 404)
        item = next((f for f in version.get('files', ()) if str(f.get('id')) == file_id), None)
        if not item:
            raise civitai.GalleryError('選択したファイルが見つかりません。', 404)
        filename = weight_name(item.get('name'))
        url = str(item.get('url') or '')
        if not download_origin(source, url):
            raise civitai.GalleryError('この配布先からはダウンロードできません。')
        kind = download_kind(model, item)
        options, preferred = self.destination_options(kind)
        folder = options.get(destination or preferred)
        if folder is None and destination:
            folder = next((path for path in options.values() if str(path) == destination), None)
        if folder is None:
            raise civitai.GalleryError('Forgeに登録された保存先を選んでください。')
        groups = self.roots()
        roots = groups.get(kind_key(kind)) or [p for folders in groups.values() for p in folders]
        if not registered_directory(folder, roots):
            raise civitai.GalleryError('保存先フォルダを確認してください。', 409)
        with self.lock:
            for existing in self.records.values():
                if (existing['status'] in ACTIVE and existing['source'] == source and
                        (existing['modelId'], existing['versionId'], existing['fileId']) ==
                        (model_id, version_id, file_id)):
                    return existing.copy()
            job = {'id': uuid.uuid4().hex, 'source': source, 'modelId': model_id, 'versionId': version_id,
                   'fileId': file_id, 'name': str(model.get('name') or filename), 'filename': filename,
                   'destination': str(folder), 'status': 'queued', 'received': 0,
                   'total': int(item.get('size') or 0), 'error': ''}
            if source == 'civitai' and model.get('site') in ('red', 'com'):
                job['site'] = model['site']
            with self.database() as db:
                db.execute('INSERT OR REPLACE INTO preferred VALUES (?,?)', (kind_key(kind), str(folder)))
            self.records[job['id']] = job
            self.pending.append((job, model, version, item))
            if not self.worker or not self.worker.is_alive():
                self.worker = threading.Thread(target=self.run, name='Forge model downloads', daemon=True)
                self.worker.start()
            return job.copy()

    def jobs(self, include_saved=True):
        with self.lock:
            current = [job.copy() for job in reversed(self.records.values())]
        if not include_saved:
            return {'items':current}
        roots = list(dict.fromkeys(path for group in self.roots().values() for path in group))
        with self.database() as db:
            saved = db.execute('''SELECT f.source,f.model,f.version,f.file,f.path,h.stamp FROM files f
                JOIN hashes h ON h.path=f.path AND h.sha=f.sha ORDER BY f.rowid DESC LIMIT 200''').fetchall()
        seen = {identity(Path(job['destination']) / job['filename']) for job in current if job['status'] == 'completed'}
        for source, model, version, item, value, stamp in saved:
            path = Path(value)
            key = identity(path)
            if key in seen:
                continue
            try:
                if not self.valid_local(path, roots) or file_stamp(path) != stamp:
                    continue
                size = path.stat().st_size
            except OSError:
                continue
            current.append({'id':'local-'+key,'source':source,'modelId':model,'versionId':version,'fileId':item,
                            'filename':path.name,'destination':str(path.parent),'status':'completed',
                            'received':size,'total':size,'error':'','fromLibrary':True})
            seen.add(key)
        return {'items':current}

    def cancel(self, job_id):
        with self.lock:
            job = self.records.get(str(job_id))
            if not job:
                raise civitai.GalleryError('ダウンロードが見つかりません。', 404)
            if job['status'] in ('queued', 'downloading'):
                job['status'] = 'cancelled'
            return job.copy()

    def run(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.worker = None
                    # Keep recent results in the queue. Installed-file records stay on disk.
                    for old_id in list(self.records)[:-100]:
                        self.records.pop(old_id)
                    return
                job, model, version, item = self.pending.popleft()
                if job['status'] == 'cancelled':
                    continue
                job['status'] = 'downloading'
            try:
                self.download(job, model, version, item)
            except Exception as exc:
                error_status = None
                if isinstance(exc, civitai.GalleryError):
                    error = str(exc)
                    error_status = exc.status
                elif isinstance(exc, OSError):
                    error = '保存できませんでした。保存先の権限と空き容量を確認してください。'
                else:
                    error = '取得元に接続できませんでした。時間を置いて再試行してください。'
                with self.lock:
                    if job['status'] == 'saving_assets':
                        job.update(status='completed', assetWarnings=['incomplete'])
                    elif job['status'] != 'cancelled':
                        job.update(status='failed', error=error, errorStatus=error_status)
                        if isinstance(exc, EarlyAccessError):
                            job.update(errorReason='earlyAccess', earlyAccessUntil=exc.deadline)
                        if error_status in (401, 403):
                            job['errorProvider'] = download_origin(job['source'], item['url'])

    def stream_file(self, job, item, handle):
        url = str(item['url'])
        origin = download_origin(job['source'], url)
        digest = hashlib.sha256()
        received = 0
        with httpx.Client(timeout=httpx.Timeout(35, connect=12), headers={
                'User-Agent': 'Civitai-Model-Info', 'Accept-Encoding': 'identity'}) as client:
            for _ in range(7):
                if job['status'] == 'cancelled':
                    return None
                headers = {}
                # Use the gallery's saved key on official Civitai download requests,
                # including links to this endpoint listed by another catalog.
                target = urlsplit(url)
                if (origin == 'civitai' and target.hostname in ('civitai.com', 'www.civitai.com', 'civitai.red')
                        and target.path.startswith('/api/download/models/')):
                    token = self.token_callback()
                    if token:
                        headers['Authorization'] = 'Bearer ' + token
                with client.stream('GET', url, headers=headers, follow_redirects=False) as response:
                    if response.is_redirect:
                        location = response.headers.get('location')
                        if not location:
                            raise civitai.GalleryError('配布先の情報を確認できませんでした。')
                        url = urljoin(url, location)
                        if not redirect_allowed(origin, url):
                            raise civitai.GalleryError('対応していない配布先です。配布元ページを確認してください。')
                        continue
                    if (response.status_code == 403 and origin == 'civitai' and target.hostname in CIVITAI_HOSTS
                            and 'application/json' in response.headers.get('content-type', '').lower()):
                        try:
                            info = json.loads(next(response.iter_bytes(chunk_size=4096), b''))
                        except (ValueError, httpx.HTTPError):
                            info = None
                        if isinstance(info, dict) and (info.get('error') == 'Early Access' or info.get('message') == 'Early Access'):
                            raise EarlyAccessError(info.get('deadline'))
                    errors = {401: '認証が必要です。取得元のアクセス条件を確認してください。',
                              403: 'ダウンロードする権限がありません。配布元ページを確認してください。',
                              404: 'ファイルが見つかりません。配布元で公開状況を確認してください。',
                              429: '取得元の利用制限に達しました。時間を置いて再試行してください。'}
                    if response.status_code != 200:
                        message = errors.get(response.status_code, '配布元からファイルを取得できませんでした。')
                        raise civitai.GalleryError(message, response.status_code)
                    mime = response.headers.get('content-type', '').lower().split(';')[0]
                    if mime.startswith('text/') or mime in ('application/json', 'application/xml', 'application/xhtml+xml'):
                        raise civitai.GalleryError('配布元がモデルファイルを返しませんでした。')
                    header_length = response.headers.get('content-length', '')
                    exact = int(header_length) if header_length.isdecimal() and not response.headers.get('content-encoding') else 0
                    expected = int(item.get('size') or 0) if job['source'] == 'hf' else 0
                    if exact and expected and exact != expected:
                        raise civitai.GalleryError('ファイルのサイズが配布情報と一致しません。')
                    total = exact or expected or job['total']
                    oid = git_value(item) if job['source'] == 'hf' else ''
                    blob = blob_hash(expected or exact) if oid and (expected or exact) else None
                    if total and shutil.disk_usage(job['destination']).free < total:
                        raise civitai.GalleryError('保存先の空き容量が不足しています。')
                    with self.lock:
                        job['total'] = total
                    for data in response.iter_bytes(256 * 1024):
                        if job['status'] == 'cancelled':
                            return None
                        if not received:
                            begin = data[:256].lstrip().lower()
                            if (begin.startswith((b'<!doctype html', b'<html', b'<?xml', b'#!', b'\x7felf'))
                                    or data.startswith(b'MZ')):
                                raise civitai.GalleryError('配布元がモデルファイルを返しませんでした。')
                        handle.write(data)
                        digest.update(data)
                        if blob:
                            blob.update(data)
                        received += len(data)
                        with self.lock:
                            job['received'] = received
                    if not received or (exact and received != exact) or (expected and received != expected):
                        raise civitai.GalleryError('ダウンロードが途中で終了しました。')
                    if blob and blob.hexdigest() != oid:
                        raise civitai.GalleryError('ファイルのGitハッシュが配布情報と一致しません。')
                    return digest.hexdigest()
        raise civitai.GalleryError('配布先を確認できませんでした。')

    def download(self, job, model, version, item):
        target = Path(job['destination']) / job['filename']
        groups = self.roots()
        roots = groups.get(kind_key(download_kind(model, item))) or [p for folders in groups.values() for p in folders]
        if not registered_directory(target.parent, roots):
            raise civitai.GalleryError('保存先が変更されました。フォルダを選び直してください。', 409)
        # Stage in the resolved destination so publishing never crosses file systems.
        expected = sha_value(item.get('sha256'))
        if item.get('sha256') and not expected:
            raise civitai.GalleryError('配布元のSHA-256が不正です。')

        def save_assets(sha, stamp):
            def unchanged():
                return registered_directory(target.parent, roots) and file_stamp(target) == stamp
            limit = max(1, min(100, int(self.example_limit())))
            warnings = browser_assets.save(target, model, version, item, sha, unchanged, limit)
            with self.lock:
                job.update(status='completed', assetWarnings=warnings)

        if os.path.lexists(target):
            prior = self.model_records(job['source'], model['id'], roots).get((str(version['id']), str(item['id'])))
            if not expected and prior and prior[0] == target:
                expected = prior[3]
            if (not expected and git_value(item) and self.valid_local(target, roots)
                    and self.known_hash(target, calculate=True, git=True) == git_value(item)):
                expected = self.known_hash(target, calculate=True)
            if expected and self.valid_local(target, roots) and self.known_hash(target, True) == expected:
                with self.lock:
                    if job['status'] == 'cancelled':
                        return
                    self.record(job['source'], model, version, item, target, expected)
                    stamp = file_stamp(target)
                    size = target.stat().st_size
                    job.update(status='saving_assets', received=size, total=size)
                save_assets(expected, stamp)
                return
            raise civitai.GalleryError('保存先に同名のファイルがあります。別の保存先を選んでください。', 409)
        staged = None
        try:
            with tempfile.NamedTemporaryFile(prefix='.model-browser-', suffix='.part', dir=target.parent, delete=False) as handle:
                staged = Path(handle.name)
                actual = self.stream_file(job, item, handle)
            if actual is None:
                return
            if expected and actual != expected:
                raise civitai.GalleryError('SHA-256が配布情報と一致しません。ファイルを保存できませんでした。')
            with self.lock:
                if job['status'] == 'cancelled':
                    return
                if not registered_directory(target.parent, roots):
                    raise civitai.GalleryError('保存先が変更されました。フォルダを選び直してください。', 409)
                try:
                    file_actions.rename_file(staged, target)
                except FileExistsError as exc:
                    raise civitai.GalleryError('保存先に同名のファイルがあります。', 409) from exc
                self.record(job['source'], model, version, item, target, actual)
                stamp = file_stamp(target)
                job.update(status='saving_assets', total=job['received'])
            with self.scan_lock:
                self.scans.clear()
                self.misses.clear()
            save_assets(actual, stamp)
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)
