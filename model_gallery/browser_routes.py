from pathlib import Path
import hashlib
import re
import threading
import time
from contextlib import ExitStack
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field
from typing import Literal
from ipaddress import ip_address

from modules import shared, ui_extra_networks
from modules.paths_internal import models_path
from . import browser_catalogs, browser_providers, civitai
from .browser_assets import fetch_preview
from .browser_downloads import DownloadManager
from .storage import atomic_write

Source = Literal['civitai', 'hf', 'archive', 'openmodeldb']


class Search(BaseModel):
    source: Source = 'civitai'
    filters: dict = Field(default_factory=dict)
    cursor: str | None = Field(default=None, max_length=4096)


class Download(BaseModel):
    source: Source
    site: Literal['red', 'com'] | None = None
    modelId: str = Field(min_length=1, max_length=512)
    versionId: str = Field(min_length=1, max_length=512)
    fileId: str = Field(min_length=1, max_length=2048)
    destination: str = Field(min_length=1, max_length=32767)


class Job(BaseModel):
    id: str = Field(min_length=1, max_length=128)


class Folder(BaseModel):
    path: str = Field(min_length=1, max_length=32767)
    kind: str = Field(default='', max_length=128)
    child: str = Field(default='', max_length=255)


class ProviderPreferences(BaseModel):
    filters: dict[str, str | list[str]] = Field(default_factory=dict)
    library: Literal['all', 'installed', 'missing'] = 'all'


class BrowserPreferences(BaseModel):
    source: Source | None = None
    civitai: ProviderPreferences | None = None
    hf: ProviderPreferences | None = None
    archive: ProviderPreferences | None = None
    openmodeldb: ProviderPreferences | None = None
    pageSize: int | None = Field(default=None, ge=1, le=9007199254740991)
    cardSize: int | None = Field(default=None, ge=132, le=292)


class ModelMark(BaseModel):
    source: Source
    modelId: str = Field(min_length=1, max_length=512)
    favorite: bool | None = None
    color: Literal['', 'red', 'orange', 'yellow', 'green', 'blue', 'purple'] | None = None


def model_roots():
    """Use the same directories as the active Forge instance, including additional roots."""
    kinds = {'checkpoints': 'Checkpoint', 'lora': 'LORA', 'textual inversion': 'TextualInversion'}
    roots = {kinds[page.name]: list(page.allowed_directories_for_previews())
             for page in ui_extra_networks.extra_pages if page.name in kinds}
    args = shared.cmd_opts
    base = Path(models_path)
    roots.update({
        'VAE': [*getattr(args, 'vae_dirs', []), base / 'VAE'],
        'Controlnet': [getattr(shared.opts, 'control_net_models_path', None), getattr(args, 'controlnet_dir', None), base / 'ControlNet'],
        'TextEncoder': [*getattr(args, 'text_encoder_dirs', []), base / 'text_encoder'],
        'Upscaler': [getattr(args, 'esrgan_models_path', None), base / 'ESRGAN'],
    })
    return {kind: list(dict.fromkeys(Path(p).absolute() for p in paths if p and Path(p).is_dir()))
            for kind, paths in roots.items()}


def endpoint(fn, *args):
    try:
        return fn(*args)
    except civitai.GalleryError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except (httpx.HTTPError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(502, '取得元または保存先にアクセスできません。') from exc
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, '指定した条件または配布元の応答を確認できません。') from exc


def loopback_request(request):
    hosts = (request.client.host if request.client else '', request.url.hostname or '')
    for host in hosts:
        if host == 'localhost':
            continue
        try:
            if ip_address(host).is_loopback:
                continue
        except ValueError:
            pass
        return False
    return True


def can_manage_shared(request, app):
    # The gallery router's dependency authenticates requests before they reach this check.
    return bool(getattr(app, 'auth_dependency', None) or getattr(app, 'auth', None) or loopback_request(request))


def local_or_authenticated(request, app):
    if not can_manage_shared(request, app):
        raise HTTPException(403, '共有サーバーでファイルを保存するには認証を設定してください。')


def detail(source, model_id, token, version=None, site=None):
    if source in browser_catalogs.SOURCES:
        return browser_catalogs.detail(source, model_id)
    if source == 'civitai':
        if site:
            return browser_providers.detail(source, model_id, token, version, site=site)
        try:
            return browser_providers.detail(source, model_id, token, version, site='red')
        except civitai.GalleryError as exc:
            if exc.status != 404:
                raise
        return browser_providers.detail(source, model_id, token, version, site='com')
    if version:
        return browser_providers.detail(source, model_id, token, version)
    return browser_providers.detail(source, model_id, token)


def search(source, filters, cursor, token):
    if source in browser_catalogs.SOURCES:
        return browser_catalogs.search(source, filters, cursor)
    return browser_providers.search(source, filters, cursor, token)


def original_image_url(url):
    parsed = urlsplit(url)
    if parsed.hostname not in ('image.civitai.com', 'image.civitai.green', 'images.civitai.com'):
        return url
    parts = parsed.path.strip('/').split('/')
    if len(parts) not in (3, 4) or not all(parts):
        return url
    options = parts[2].split(',') if len(parts) == 4 else []
    # Keep video previews as stills, using their native size when available.
    variant = 'anim=false,transcode=true,original=false' if 'transcode=true' in options else 'original=true'
    return parsed._replace(path='/' + '/'.join([*parts[:2], variant, parts[-1]])).geturl()


def browser_router(root, token, app):
    router = APIRouter(prefix='/browser')
    cache = root / 'browser'
    downloads = DownloadManager(cache, model_roots, token, detail, lambda: getattr(shared.opts, 'fmg_limit', 20))
    thumb_dir = cache / 'thumbnails'
    locks = [threading.Lock() for _ in range(16)]
    cleaned_at = 0.0
    thumbnail_revision = str(time.time_ns())
    account_lock = threading.Lock()
    account_cache = None

    @router.get('/options')
    def options(request: Request):
        data = endpoint(browser_providers.options, token())
        capabilities = dict(data['capabilities'])
        capabilities['civitai'] = list(dict.fromkeys([*capabilities['civitai'], 'from', 'to']))
        capabilities['archive'] = ['q', 'sort', 'types', 'bases', 'username', 'tags', 'mature']
        capabilities['openmodeldb'] = ['q', 'sort']
        local = loopback_request(request)
        return {**data, 'capabilities': capabilities,
                'preferences': downloads.preferences() if local else None,
                'marks': downloads.marks() if local else None,
                'accountHistory': local,
                'thumbnailRevision': thumbnail_revision,
                'statuses': list(dict.fromkeys([*data['statuses'], 'Featured', 'Hidden'])),
                'sorts': {**data['sorts'], 'archive': ['Top', 'Newest', 'Oldest', 'Relevancy'],
                          'openmodeldb': ['Newest', 'Name']}}

    @router.post('/preferences')
    def save_preferences(body: BrowserPreferences, request: Request):
        if not loopback_request(request):
            raise HTTPException(403, '共有サーバーでファイルを保存するには認証を設定してください。')
        preferences = body.model_dump(exclude_none=True) if hasattr(body, 'model_dump') else body.dict(exclude_none=True)
        for provider in ('civitai', 'hf', 'archive', 'openmodeldb'):
            if len(preferences.get(provider, {}).get('filters', {})) > 16:
                raise HTTPException(422, 'At most 16 filters per provider are supported.')
        endpoint(downloads.save_preferences, preferences)
        return {'saved': True}

    @router.post('/marks')
    def save_mark(body: ModelMark, request: Request):
        if not loopback_request(request):
            raise HTTPException(403)
        if body.favorite is None and body.color is None:
            raise HTTPException(422)
        mark = endpoint(downloads.save_mark, body.source, body.modelId, body.favorite, body.color)
        return {'saved': True, **mark}

    @router.post('/search')
    def find(body: Search):
        result = endpoint(search, body.source, body.filters, body.cursor, token())
        downloads.decorate(result['items'])
        return result

    @router.get('/detail')
    def show(source: Source, id: str, version: str = '', versionId: str = '', site: Literal['red', 'com'] | None = None):
        model = endpoint(detail, source, id, token(), version or versionId, site)
        downloads.decorate([model], deep=True, version_id=version or versionId)
        return model

    @router.get('/destinations')
    def destinations(type: str, request: Request):
        return {**endpoint(downloads.destinations, type), 'canChooseFolder':loopback_request(request)}

    @router.post('/folders/{action}')
    def folders(action: Literal['list','select'], body: Folder, request: Request):
        if not loopback_request(request):
            raise HTTPException(403,'フォルダーの選択にはローカル接続が必要です。')
        if action == 'list':
            return endpoint(downloads.browse_folders, body.path)
        return endpoint(downloads.choose_folder, body.kind, body.path, body.child)

    @router.post('/download')
    def download(body: Download, request: Request):
        local_or_authenticated(request, app)
        return endpoint(downloads.enqueue, body.source, body.modelId, body.versionId,
                        body.fileId, body.destination, body.site)

    @router.post('/cancel')
    def cancel(body: Job, request: Request):
        local_or_authenticated(request, app)
        return endpoint(downloads.cancel, body.id)

    @router.get('/jobs')
    def jobs(includeSaved: bool = True):
        return downloads.jobs(includeSaved)

    @router.get('/account-downloads')
    def account_downloads(request: Request, response: Response, offset: int = Query(0, ge=0), refresh: bool = False):
        nonlocal account_cache
        if not loopback_request(request):
            raise HTTPException(403, {'en':'Account history is available from this PC.',
                                      'ja':'アカウント履歴はこのPCから開けます。'})
        with account_lock:
            key = token()
            if not key:
                account_cache = None
                raise HTTPException(401, {'en':'Set a Civitai API key to view your account history.',
                                          'ja':'アカウント履歴を見るにはCivitai APIキーを登録してください。'})
            digest = hashlib.sha256(key.encode()).digest()
            if refresh or account_cache is None or account_cache[0] != digest or account_cache[1] <= time.monotonic():
                account_cache = None
                items = endpoint(browser_providers.download_history, key)
                account_cache = (digest, time.monotonic() + 300, items)
            items = account_cache[2]
        page_size = 20
        results = downloads.account_local_states(items[offset:offset + page_size], refresh=refresh)
        response.headers['Cache-Control'] = 'no-store'
        return {'items':results,'total':len(items),'pageSize':page_size}

    def thumb(url):
        nonlocal cleaned_at
        if len(url) > 8192:
            raise civitai.GalleryError('画像URLが長すぎます。')
        key = hashlib.sha256(f'{civitai.WEBP_QUALITY}|{url}'.encode()).hexdigest()
        path = thumb_dir / (key + '.webp')
        with locks[int(key[:2], 16) % len(locks)]:
            if not path.is_file():
                atomic_write(path, fetch_preview(url, 640))
            if time.monotonic() - cleaned_at > 3600:
                cleaned_at = time.monotonic()
                expiry = time.time() - 30 * 86400
                for old in thumb_dir.glob('*.webp'):
                    if old != path and re.fullmatch(r'[a-f0-9]{64}', old.stem):
                        try:
                            if old.stat().st_mtime < expiry:
                                old.unlink(missing_ok=True)
                        except OSError:
                            pass
        return path

    @router.get('/thumbnail')
    def thumbnail(url: str):
        path = endpoint(thumb, url)
        return FileResponse(path, media_type='image/webp', headers={'Cache-Control': 'private, max-age=86400'})

    @router.get('/original-preview')
    def original_preview(url: str):
        data = endpoint(fetch_preview, endpoint(original_image_url, url), None)
        return Response(data, media_type='image/webp', headers={'Cache-Control': 'private, max-age=86400'})

    @router.post('/thumbnails/clear')
    def clear_thumbnails(request: Request):
        nonlocal thumbnail_revision
        local_or_authenticated(request, app)
        removed = 0
        with ExitStack() as held:
            for lock in locks:
                held.enter_context(lock)
            if thumb_dir.exists() and thumb_dir.resolve() != thumb_dir:
                raise HTTPException(409, '保存先フォルダを確認してください。')
            for path in thumb_dir.glob('*.webp'):
                if re.fullmatch(r'[a-f0-9]{64}', path.stem) and path.is_file():
                    path.unlink()
                    removed += 1
            thumbnail_revision = str(time.time_ns())
        return {'removed': removed, 'revision': thumbnail_revision}

    return router
