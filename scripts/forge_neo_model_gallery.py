import os
import hashlib
import io
import re
from contextlib import ExitStack
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import gradio as gr
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from PIL import Image
from pydantic import BaseModel, Field

from modules import hashes, script_callbacks, shared, ui_extra_networks
from modules.options import OptionHTML
from modules.paths_internal import data_path
from model_gallery import browser_assets, civitai, file_actions, huggingface
from model_gallery.storage import (GALLERY_LOCKS, asset, atomic_write, cover_path, gallery_lock_index,
                                   gallery_state, identity, image_exists, prepare_examples, put_example, signature, write_examples)


ROOT = Path(data_path).absolute() / 'model-gallery'
PRIVATE = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.config') / 'Forge-Neo-Model-Gallery' / identity(ROOT)
PAGES = {'lora', 'checkpoints', 'textual inversion'}


class Card(BaseModel):
    page: str
    name: str


class Sync(Card):
    version: str = Field(default='', max_length=2048)
    only_missing: bool = False


class Cover(Card):
    key: str


class FileSelection(Card):
    action: Literal['move', 'recycle']
    selected: str = Field(min_length=64, max_length=64)


class FileChange(FileSelection):
    revision: str = Field(min_length=64, max_length=64)
    destination: str = Field(default='', max_length=32767)


class Key(BaseModel):
    value: str = Field(max_length=1024)


class ImageLink(Card):
    url: str = Field(max_length=4096)


def gallery_language():
    locale = getattr(shared.opts, 'fmg_locale', 'Auto')
    if locale == 'Auto':
        locale = shared.opts.localization
    return 'ja' if re.match(r'^(ja(?:$|[-_ (])|japanese(?:$|[-_ (])|日本語)', str(locale).strip(), re.I) else 'en'


def browser_html():
    return f'<div data-fmg-browser lang="{gallery_language()}"></div>'


def browser_tab():
    with gr.Blocks() as page:
        gr.HTML(browser_html())
    return [(page, 'モデルブラウザ' if gallery_language() == 'ja' else 'Model Browser', 'fmg_model_browser')]


def options():
    section = ('forge_model_gallery', 'Civitai Model Info')
    language = shared.OptionInfo('Auto', 'Language / 言語', gr.Radio,
                                 {'choices': ['Auto', 'English', '日本語']}, section=section)
    shared.opts.add_option('fmg_locale', language.needs_reload_ui())
    ja = gallery_language() == 'ja'
    open_label = 'モデルブラウザを開く' if ja else 'Open Model Browser'
    tab_title = 'モデルブラウザ' if ja else 'Model Browser'
    browser = OptionHTML(browser_html() if tab_title in shared.opts.hidden_tabs else
                         f'<button type="button" data-fmg-launch>{open_label}</button>')
    browser.section = section
    shared.opts.add_option('fmg_browser', browser)
    def slider(default, label, maximum):
        return shared.OptionInfo(default, label, gr.Slider, {'minimum': 1, 'maximum': maximum, 'step': 1}, section=section)
    shared.opts.add_option('fmg_limit', slider(20, '1モデルの作例取得枚数' if ja else 'Examples to fetch per model', 100))


def resolve(page_name, name):
    page = next((p for p in ui_extra_networks.extra_pages if p.name == page_name and p.name in PAGES), None)
    item = page.items.get(name) if page else None
    if not item or not item.get('filename'):
        raise HTTPException(404, '一覧を更新して、モデルを選び直してください。')
    model = Path(item['filename']).absolute()
    if not model.is_file():
        raise HTTPException(404, 'モデルファイルが見つかりません。')
    return page, item, model, ROOT / identity(model)


def token():
    try:
        return (PRIVATE / 'civitai.key').read_text(encoding='utf-8').strip()
    except FileNotFoundError:
        return ''


def native_cover(page, item, model):
    # Include files added after Forge last populated its directory cache.
    stem = model.with_suffix('')
    for ext in ui_extra_networks.allowed_preview_extensions():
        for suffix in ('.' + ext, '.preview.' + ext):
            if Path(str(stem) + suffix).is_file():
                return True
    return bool(item.get('preview') and 'cover-images?' in item['preview'])


def cover_status(model, state):
    expected = state.get('cover_stamp')
    if expected:
        try:
            path = cover_path(model)
            if not file_actions.linked(path) and signature(path) == expected:
                return state.get('cover')
        except FileNotFoundError:
            pass
    return None


def detail(page, item, model, folder):
    stamp = signature(model)
    _, state = gallery_state(model, folder, stamp)
    user = item.get('user_metadata') or {}
    portable = browser_assets.read_info(model) if not state.get('remote') else {}
    remote = state.get('remote') or portable.get('remote') or {}
    return {'name': item['name'], 'file': model.name, 'folder': str(model.parent), 'size': stamp[0],
            'selected': file_actions.digest(file_actions.version(model)) if page.name in {'checkpoints', 'lora'} else None,
            'type': page.title, 'sha256': state.get('sha256') or portable.get('sha256') or '', 'shortHash': item.get('shorthash') or '',
            'localDescription': civitai.plain_text(item.get('description') or user.get('description')),
            'notes': user.get('notes') or '', 'activation': user.get('activation text') or '',
            'remote': remote, 'images': state.get('images', []), 'coverExample': portable.get('example'),
            'cover': cover_status(model, state),
            'preview': item.get('preview'), 'skipped': state.get('skipped', 0), 'remoteCount': state.get('remoteCount')}


def detail_response(data, recipes):
    """Send this UI the reusable values without transferring raw generation graphs."""
    if recipes and 'images' in data:
        data['images'] = [dict({k: v for k, v in row.items() if k != 'meta'}, example=row.get('example') or civitai.example_recipe(row))
                          for row in data['images']]
    return data


def set_cover(page, item, model, folder, state, row):
    path = cover_path(model)
    atomic_write(path, asset(folder, row['key']).read_bytes())
    page.lister.update_file_entry(str(path))
    item['preview'] = page.link_preview(str(path))
    state.update(cover=row['key'], cover_stamp=signature(path))


def model_sha256(page, item, model):
    if page.name == 'checkpoints':
        from modules import sd_models
        checkpoint = sd_models.checkpoint_aliases.get(item['name'])
        if checkpoint and Path(checkpoint.filename).absolute() == model:
            return hashes.sha256(str(model), 'checkpoint/' + checkpoint.name)
    return hashes.sha256(str(model), 'forge-model-gallery/' + identity(model))


def fetch_civitai(card, page, item, model, folder, old, limit, quality, *, matched=None):
    saved = old.get('remote') or {}
    chosen = civitai.version_id(card.version) or saved.get('id')
    site = civitai.site_from_url(card.version) or civitai.site_from_url(saved.get('url')) or 'com'
    sha = old.get('sha256')
    if not chosen and not sha:
        sha = model_sha256(page, item, model)
        if not sha:
            raise civitai.GalleryError('ハッシュ計算が無効です。CivitaiのバージョンURLを指定してください。')
    endpoint = f'model-versions/{chosen}' if chosen else f'model-versions/by-hash/{sha}'
    key = token()
    with httpx.Client(timeout=httpx.Timeout(25.0, connect=10.0), headers={'User-Agent': 'Civitai-Model-Info'}) as client:
        version = civitai.request_json(client, endpoint, key, site=site)
        if not isinstance(version.get('id'), int) or not isinstance(version.get('modelId'), int):
            raise civitai.GalleryError('Civitaiのバージョン情報が不完全です。', 502)
        rows, skipped = civitai.collect(client, version, key, folder, old.get('images', []), limit, quality,
                                       site=site, cover=old.get('cover'), matched=matched)
        model_info = version.get('model') or {}
        description = model_info.get('description')
        same_version = str(version['id']) == str(saved.get('id'))
        if description is None:
            try:
                description = civitai.request_json(client, 'models/' + str(version['modelId']), key, site=site).get('description')
            except (civitai.GalleryError, httpx.HTTPError):
                description = saved.get('modelDescription') if same_version else None
    host = 'civitai.red' if site == 'red' else 'civitai.com'
    remote = {'provider': 'civitai', 'id': version['id'], 'modelId': version['modelId'], 'name': model_info.get('name'),
              'url': f"https://{host}/models/{version['modelId']}?modelVersionId={version['id']}",
              'version': version.get('name'), 'base': version.get('baseModel'), 'triggers': version.get('trainedWords') or [],
              'description': civitai.plain_text(version.get('description')), 'modelDescription': civitai.plain_text(description)}
    return remote, rows, skipped, sha, same_version


def sync_card(card, page, item, model, folder):
    stamp = signature(model)
    legacy = folder
    folder, old = prepare_examples(model, legacy, stamp)
    saved = old.get('remote') or {}
    if not saved or (saved.get('provider') == 'civitai' and not saved.get('url')):
        portable = browser_assets.read_info(model)
        remote = portable.get('remote') or {}
        if not saved and remote.get('provider') in ('hf', 'civitai'):
            old = dict(old, remote=remote, sha256=portable.get('sha256'))
        elif (remote.get('provider') == 'civitai' and str(remote.get('id')) == str(saved.get('id'))
              and civitai.site_from_url(remote.get('url'))):
            old = dict(old, remote=dict(saved, url=remote['url']))
    limit = max(1, min(100, int(shared.opts.fmg_limit)))
    quality = civitai.WEBP_QUALITY
    saved = old.get('remote') or {}
    if card.only_missing and saved and not old.get('skipped'):
        examples = [row for row in old.get('images', []) if not row.get('local')]
        previous_limit = old.get('fetchLimit', limit)
        increased_limit = previous_limit < limit and len(examples) >= previous_limit
        if examples and not increased_limit and all(asset(folder, row['key']).is_file() for row in examples):
            if native_cover(page, item, model):
                return {'result': 'existing'}
            chosen = next((row for row in old['images'] if row['key'] == old.get('cover') and asset(folder, row['key']).is_file()), examples[0])
            set_cover(page, item, model, folder, old, chosen)
            write_examples(model, folder, old)
            return dict(detail(page, item, model, legacy), coverAdded=True, examplesFetched=0)
    hf = huggingface.reference(card.version) if card.version.strip() else saved.get('hf')
    matched = set()
    if hf:
        with httpx.Client(timeout=25, headers={'User-Agent':'Civitai-Model-Info'}) as client:
            remote, rows, skipped = huggingface.fetch(client,hf,folder,old.get('images',[]),limit,quality)
        sha = old.get('sha256')
        same_version = hf == saved.get('hf')
    else:
        remote, rows, skipped, sha, same_version = fetch_civitai(card,page,item,model,folder,old,limit,quality,
                                                                 matched=matched)
    if signature(model) != stamp:
        raise civitai.GalleryError('取得中にモデルが変更されました。一覧を更新してください。', 409)
    remote_count = len(rows)
    if same_version and len(rows) < limit:
        found = matched | {r['key'] for r in rows}
        for row in old.get('images', []):
            if not row.get('local') and row['key'] not in found and asset(folder, row['key']).is_file():
                rows.append(row)
                if len(rows) == limit:
                    break
    included = {row['key'] for row in rows}
    rows.extend(row for row in old.get('images',[]) if row.get('local') and row['key'] not in included)
    state = dict(old, remote=remote, sha256=sha, signature=stamp, images=rows, skipped=skipped,
                 remoteCount=remote_count, fetchLimit=limit, downloadedExamples=False)
    cover_added = bool(rows) and not native_cover(page, item, model)
    if cover_added:
        set_cover(page, item, model, folder, state, rows[0])
    write_examples(model, folder, state)
    # Retire only this gallery's previously indexed copies after the new index is durable.
    keep = {asset(folder, r['key']) for r in rows}
    for row in old.get('images', []):
        path = asset(folder, row['key'])
        if path not in keep:
            path.unlink(missing_ok=True)
    return dict(detail(page, item, model, legacy), coverAdded=cover_added, examplesFetched=remote_count)


def routes(demo, app):
    if demo is None:
        return
    demo.blocked_paths = [*(demo.blocked_paths or []), str(PRIVATE)]

    def guard(request: Request):
        if getattr(app, 'auth_dependency', None):
            if app.auth_dependency(request) is None:
                raise HTTPException(401)
        elif getattr(app, 'auth', None) is not None:
            cookies = request.cookies
            suffix = f'-{app.cookie_id}' if hasattr(app, 'cookie_id') else ''
            session = cookies.get(f'access-token{suffix}') or cookies.get(f'access-token-unsecure{suffix}')
            if not session or session not in app.tokens:
                raise HTTPException(401)
        if request.method == 'POST':
            origin = request.headers.get('origin')
            if (origin and urlsplit(origin).netloc != request.headers.get('host')) or request.headers.get('x-forge-model-gallery') != '1':
                raise HTTPException(403)

    api = APIRouter(prefix='/forge-model-gallery', dependencies=[Depends(guard)])
    from model_gallery.browser_routes import browser_router, can_manage_shared
    api.include_router(browser_router(ROOT, token, app))

    @api.get('/detail')
    def get_detail(page: str, name: str, recipes: bool = False):
        return detail_response(detail(*resolve(page, name)), recipes)

    @api.get('/targets')
    def targets(page: str):
        group = next((p for p in ui_extra_networks.extra_pages if p.name == page and page in PAGES),None)
        if not group:
            raise HTTPException(404)
        if not group.items:
            for entry in group.list_items():
                group.items.setdefault(entry['name'],entry)
        roots = [Path(p).absolute() for p in group.allowed_directories_for_previews()]
        result = []
        for entry in list(group.items.values()):
            path = Path(entry['filename']).absolute().parent
            folder = next((path.relative_to(root).as_posix() for root in roots if path.is_relative_to(root)), str(path))
            result.append({'name':entry['name'],'folder':folder,'covered':bool(entry.get('preview'))})
        return result

    @api.post('/summaries')
    def summaries(cards: list[Card]):
        if len(cards) > 128:
            raise HTTPException(400)
        result = []
        for card in cards:
            try:
                _, _, model, folder = resolve(card.page, card.name)
                # A card grid refresh must not checksum multi-gigabyte weights.
                _, state = gallery_state(model, folder, signature(model), verify_hash=False)
                result.append({'count': len(state.get('images', [])), 'cover': bool(cover_status(model, state)),
                               'stamp': str((state.get('cover_stamp') or ['', ''])[-1])})
            except (HTTPException, OSError, ValueError):
                result.append({})
        return result

    @api.get('/image')
    def image(page: str, name: str, key: str):
        _, _, model, folder = resolve(page, name)
        folder, state = gallery_state(model, folder, signature(model))
        if key == 'cover' and cover_status(model, state):
            path = cover_path(model)
        elif any(row['key'] == key for row in state.get('images', [])) and image_exists(folder, key):
            path = asset(folder, key)
        else:
            raise HTTPException(404)
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type='image/webp', headers={'Cache-Control': 'private, no-cache'})

    def change(card, operation):
        page, item, model, folder = resolve(card.page, card.name)
        lock = GALLERY_LOCKS[gallery_lock_index(model)]
        with lock:
            try:
                current = resolve(card.page, card.name)
                if current[2] != model:
                    raise HTTPException(409, '一覧を更新して、モデルを選び直してください。')
                return operation(card, *current)
            except civitai.GalleryError as exc:
                raise HTTPException(exc.status, str(exc)) from exc
            except httpx.HTTPError as exc:
                raise HTTPException(502, '取得元に接続できませんでした。時間を置いて再試行してください。') from exc
            except OSError as exc:
                raise HTTPException(500, 'ファイルを読み書きできません。保存先の空き容量や権限を確認してください。') from exc

    def manage(card, apply, request):
        if card.page not in {'checkpoints', 'lora'}:
            raise HTTPException(400)
        if not can_manage_shared(request, app):
            raise HTTPException(403, {'en': 'Sign in to manage files on a shared server.', 'ja': '共有サーバーでファイルを操作するには認証を設定してください。'})
        _, _, original, folder = resolve(card.page, card.name)
        locks = {gallery_lock_index(original)}
        if apply and card.action == 'move':
            locks.add(gallery_lock_index(Path(card.destination) / original.name))
        try:
            with ExitStack() as stack:
                for index in sorted(locks):
                    stack.enter_context(GALLERY_LOCKS[index])
                page, item, model, _ = resolve(card.page, card.name)
                roots = [Path(p).absolute() for p in page.allowed_directories_for_previews() if p and Path(p).is_dir()]
                previews = ui_extra_networks.allowed_preview_extensions()
                files, revision = file_actions.inspect_files(model, roots, previews)
                revision = file_actions.digest([card.action, revision])
                if (model != original or card.selected != file_actions.digest(file_actions.version(model))
                        or (apply and card.revision != revision)):
                    raise file_actions.FileActionError('The files changed. Reopen model details.', 'ファイルが変更されました。モデル詳細を開き直してください。')
                if not apply:
                    return {'files': [str(p.relative_to(model.parent)) for p in files], 'revision': revision,
                            'folders': file_actions.destinations(roots, model.parent) if card.action == 'move' else []}
                if card.action == 'move':
                    file_actions.move(files, Path(card.destination), roots, previews, folder)
                else:
                    # Keep the path-keyed gallery so restoring the originals also restores the examples.
                    file_actions.recycle(files)
                if page.items.get(card.name) is item:
                    page.items.pop(card.name, None)
                return {'ok': True}
        except file_actions.FileActionError as exc:
            raise HTTPException(exc.status, exc.detail) from exc
        except OSError as exc:
            raise HTTPException(409, {'en': 'File operation failed. Check file access and free space.',
                                      'ja': 'ファイルを操作できません。使用状況、アクセス権、空き容量を確認してください。'}) from exc

    @api.post('/file-preview')
    def file_preview(card: FileSelection, request: Request):
        return manage(card, False, request)

    @api.post('/file-change')
    def file_change(card: FileChange, request: Request):
        return manage(card, True, request)

    @api.post('/sync')
    def sync(card: Sync, recipes: bool = False):
        return detail_response(change(card, sync_card), recipes)

    def choose(card, page, item, model, folder):
        legacy = folder
        folder, state = prepare_examples(model, legacy, signature(model))
        row = next((r for r in state.get('images', []) if r['key'] == card.key), None)
        if not row:
            raise HTTPException(404, '作例が見つかりません。')
        set_cover(page, item, model, folder, state, row)
        write_examples(model, folder, state)
        return detail(page, item, model, legacy)

    @api.post('/cover')
    def cover(card: Cover, recipes: bool = False):
        return detail_response(change(card, choose), recipes)

    def import_image(card, raw):
        def save(card, page, item, model, folder):
            stamp = signature(model)
            legacy = folder
            try:
                data = civitai.webp_image(io.BytesIO(raw), civitai.WEBP_QUALITY)
                with Image.open(io.BytesIO(raw)) as im:
                    width,height = im.size
                    from modules.images import read_info_from_image
                    from modules.infotext_utils import parse_generation_parameters
                    infotext,_ = read_info_from_image(im)
                    params = parse_generation_parameters(infotext,skip_fields=[]) if infotext else {}
            except (ValueError, OSError, Image.DecompressionBombError) as exc:
                raise civitai.GalleryError('対応する静止画を選択してください。') from exc
            fields = {'Prompt':'prompt','Negative prompt':'negativePrompt','Seed':'seed','Steps':'steps',
                      'CFG scale':'cfgScale','Sampler':'sampler','Schedule type':'scheduler','Model':'Model'}
            key = hashlib.sha256(raw).hexdigest()
            folder, state = prepare_examples(model, legacy, stamp)
            rows = list(state.get('images',[]))
            if not any(row['key']==key for row in rows):
                rows.append({'key':key,'local':True,'width':width,'height':height,
                             'meta':{dest:params[src] for src,dest in fields.items() if params.get(src) is not None}})
            if not image_exists(folder,key):
                put_example(folder,key,data)
            state.update(signature=stamp,images=rows)
            if not native_cover(page,item,model):
                set_cover(page,item,model,folder,state,next(row for row in rows if row['key']==key))
            write_examples(model,folder,state)
            return dict(detail(page,item,model,legacy), imported=key)
        return change(card,save)

    @api.post('/import')
    async def upload(request: Request, page: str, name: str, recipes: bool = False):
        resolve(page,name)
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk) > 64*1024*1024:
                raise HTTPException(413,'作例のファイルが大きすぎます。')
            raw.extend(chunk)
        data = await run_in_threadpool(import_image, Card(page=page, name=name), bytes(raw))
        return detail_response(data, recipes)

    @api.post('/import-url')
    def import_url(card: ImageLink, recipes: bool = False):
        resolve(card.page,card.name)
        def allowed(host):
            return huggingface.allowed_host(host) or host in civitai.IMAGE_HOSTS
        with httpx.Client(timeout=25) as client:
            try:
                url = card.url
                if huggingface.allowed_host(urlsplit(url).hostname or ''):
                    url = url.replace('/blob/','/resolve/',1)
                raw = civitai.fetch_image_bytes(client,url,allowed).getvalue()
            except (civitai.GalleryError,httpx.HTTPError,ValueError,OSError,Image.DecompressionBombError) as exc:
                raise HTTPException(400,'画像を取得できません。画像ファイルを追加してください。') from exc
        return detail_response(import_image(card, raw), recipes)

    @api.get('/credential')
    def credential(request: Request):
        return {'configured': bool(token()), 'canEdit': not shared.cmd_opts.freeze_settings and can_manage_shared(request, app)}

    @api.post('/credential')
    def save_key(body: Key, request: Request):
        if shared.cmd_opts.freeze_settings:
            raise HTTPException(403, '設定変更が無効です。')
        if not can_manage_shared(request, app):
            raise HTTPException(403, {'en': 'Sign in to change the API key on a shared server.',
                                      'ja': '共有サーバーのAPIキーを変更するには、Forgeにログインしてください。'})
        value = body.value.strip()
        if value and (not value.isascii() or not value.isprintable() or any(ch.isspace() for ch in value)):
            raise HTTPException(400, 'APIキーの形式を確認してください。')
        if value:
            atomic_write(PRIVATE / 'civitai.key', value.encode('ascii'))
        else:
            (PRIVATE / 'civitai.key').unlink(missing_ok=True)
        return {'configured': bool(value)}

    app.include_router(api)


script_callbacks.on_ui_settings(options)
script_callbacks.on_ui_tabs(browser_tab)
script_callbacks.on_app_started(routes)
