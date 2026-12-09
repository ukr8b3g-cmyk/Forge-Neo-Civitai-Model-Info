"""Portable information and images saved alongside a browser download."""
import hashlib
import json
import os
import tempfile
from pathlib import Path

import httpx
from PIL import Image

from . import civitai, file_actions, huggingface
from .storage import (GALLERY_LOCKS, cover_path, gallery_lock_index, image_exists, legacy_examples_path,
                      matches_model, prepare_examples, put_example, signature, write_examples)

# These sidecar names and still-image formats are read by the hosts' native model cards.
PREVIEW_EXTENSIONS = ('.webp', '.png', '.jpg', '.jpeg', '.gif')


def fetch_preview(url, max_edge):
    from .browser_catalogs import IMAGE_HOSTS

    if len(url) > 8192:
        raise civitai.GalleryError('画像URLが長すぎます。')

    def allowed(host):
        return host in civitai.IMAGE_HOSTS or huggingface.allowed_host(host) or host in IMAGE_HOSTS

    with httpx.Client(timeout=httpx.Timeout(20, connect=8)) as client:
        return civitai.fetch_image(client, url, civitai.WEBP_QUALITY, allowed, max_edge=max_edge)


def read_info(target):
    path = target.with_suffix('.metadata.json')
    try:
        if not path.is_file() or file_actions.linked(path):
            return {}
        info = json.loads(path.read_text(encoding='utf-8'))
        if (isinstance(info, dict) and info.get('schema') == 'forge-model-browser/1'
                and matches_model(target, [info.get('size'), info.get('mtimeNs')], signature(target), info.get('sha256'))
                and isinstance(info.get('remote'), dict)):
            return info
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def create_file(path, data):
    # Publish complete sidecars without replacing a cover or information edited by the user.
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.part', delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        staged.write_bytes(data)
        try:
            file_actions.rename_file(staged, path)
        except FileExistsError:
            pass
    finally:
        staged.unlink(missing_ok=True)


def save(target, model, version, item, sha, valid_target, example_limit=20):
    with GALLERY_LOCKS[gallery_lock_index(target)]:
        return _save(target, model, version, item, sha, valid_target, example_limit)


def _save(target, model, version, item, sha, valid_target, example_limit):
    source = model['source']
    remote = dict(provider=source, modelId=model['id'], id=version['id'], name=model.get('name'),
                  version=version.get('name'), base=version.get('base'), author=model.get('author'),
                  url=model.get('url'), triggers=version.get('triggers') or [], description=version.get('description'),
                  modelDescription=model.get('description'), publishedAt=version.get('publishedAt'))
    if source == 'hf':
        remote['hf'] = {'repo': model['id'], 'revision': version['id']}
    warnings = []
    try:
        if not valid_target():
            raise OSError()
        metadata = target.with_suffix('.metadata.json')
        if not os.path.lexists(metadata):
            stat = target.stat()
            info = dict(schema='forge-model-browser/1', remote=remote, modelType=model.get('type'),
                        fileId=item['id'], filename=target.name, size=stat.st_size, mtimeNs=stat.st_mtime_ns, sha256=sha,
                        example=version.get('example') or {})
            create_file(metadata, json.dumps(info, ensure_ascii=False, indent=2).encode('utf-8'))
        elif read_info(target).get('sha256') != sha:
            warnings.append('metadata')
    except (OSError, ValueError):
        warnings.append('metadata')
    url = version.get('image')
    path = cover_path(target)
    cover_data = None
    try:
        if not valid_target():
            raise OSError()
        previews = [target.with_name(target.stem + suffix + ext)
                    for suffix in ('', '.preview') for ext in PREVIEW_EXTENSIONS]
        has_preview = any(p.is_file() and not file_actions.linked(p) for p in previews)
        if not has_preview:
            if os.path.lexists(path):
                warnings.append('image')
            elif not url:
                warnings.append('no_image')
            else:
                data = fetch_preview(url, 1280)
                if not valid_target():
                    raise OSError()
                create_file(path, data)
                cover_data = data
    except (OSError, ValueError, httpx.HTTPError, civitai.GalleryError, Image.DecompressionBombError):
        warnings.append('image')
    previews = version.get('previews') or []
    if previews:
        try:
            if not save_examples(target, remote, previews[:example_limit], url, cover_data, sha, valid_target):
                warnings.append('examples')
        except (OSError, ValueError):
            warnings.append('examples')
    return warnings


def save_examples(target, remote, previews, cover_url, cover_data, sha, valid_target):
    if not valid_target():
        return False
    stamp = signature(target)
    folder, old = prepare_examples(target, legacy_examples_path(target), stamp)
    if old and not old.get('downloadedExamples'):
        return True
    rows, aliases = {}, {}
    skipped = 0
    for preview in previews:
        url = preview.get('url')
        if not url:
            continue
        keys = (civitai.example_identity(preview)[1] if remote.get('provider') == 'civitai'
                else (hashlib.sha256(url.encode()).hexdigest(),))
        known = next((aliases[key] for key in keys if key in aliases), None)
        if known is not None:
            aliases.update(dict.fromkeys(keys, known))
            continue
        key = civitai.example_key(folder, keys, old.get('cover'))
        if not image_exists(folder, key):
            try:
                data = cover_data if url == cover_url and cover_data is not None else fetch_preview(url, 1280)
                if not valid_target():
                    return False
                put_example(folder, key, data)
            except (OSError, ValueError, httpx.HTTPError, civitai.GalleryError, Image.DecompressionBombError):
                skipped += 1
                continue
            if not image_exists(folder, key):
                skipped += 1
                continue
        rows[key] = {'key': key, 'example': preview.get('example') or {}}
        aliases.update(dict.fromkeys(keys, key))
    if rows and valid_target():
        images = {**rows, **{row['key']: row for row in old.get('images', []) if row['key'] not in rows}}
        state = dict(old, signature=stamp, sha256=sha, remote=remote, images=list(images.values()),
                     downloadedExamples=True, skipped=skipped, remoteCount=len(rows), fetchLimit=len(previews))
        if cover_data is not None and cover_url:
            key = hashlib.sha256(cover_url.encode()).hexdigest()
            key = aliases.get(key, key)
            if key in images:
                state.update(cover=key, cover_stamp=signature(cover_path(target)))
        write_examples(target, folder, state)
        return not skipped
    return False
