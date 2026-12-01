"""Portable information and cover saved alongside a browser download."""
import json
import os
import tempfile
from pathlib import Path

import httpx
from PIL import Image

from . import civitai, file_actions, huggingface
from .storage import cover_path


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
        stat = target.stat()
        if (isinstance(info, dict) and info.get('schema') == 'forge-model-browser/1'
                and (info.get('size'), info.get('mtimeNs')) == (stat.st_size, stat.st_mtime_ns)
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


def save(target, model, version, item, sha, valid_target):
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
    try:
        if not valid_target():
            raise OSError()
        if not os.path.lexists(path):
            if not url:
                warnings.append('no_image')
            else:
                data = fetch_preview(url, 1280)
                if not valid_target():
                    raise OSError()
                create_file(path, data)
        elif file_actions.linked(path) or not path.is_file():
            warnings.append('image')
    except (OSError, ValueError, httpx.HTTPError, civitai.GalleryError, Image.DecompressionBombError):
        warnings.append('image')
    return warnings
