"""Model browser providers. Model and version IDs are opaque strings to the UI."""
import json
import re
import threading
import time
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlsplit

import httpx

from . import civitai, huggingface
from .browser_downloads import valid_weight_name
from .civitai import GalleryError, plain_text


PAGE_SIZE = 24
CIV_SITE = 'https://civitai.com'
CIV_RED_SITE = 'https://civitai.red'
CIV_RED_HOSTS = {'civitai.red', 'www.civitai.red'}
SORTS = {
    'civitai': ['Hot', 'Highest Rated', 'Most Downloaded', 'Most Liked', 'Most Discussed',
                'Most Collected', 'Most Images', 'Newest', 'Oldest', 'Relevancy'],
    'hf': ['Trending', 'Most Downloaded', 'Most Liked', 'Newest', 'Recently Updated'],
}
HF_SORTS = dict(zip(SORTS['hf'], ('trendingScore', 'downloads', 'likes', 'createdAt', 'lastModified')))
STATUSES = {'Early Access': 'earlyAccess', 'Paid Access': 'paidAccess', 'On Sale': 'onSale',
            'Hide Paid': 'hidePaid', 'On-site Generation': 'supportsGeneration', 'Made On-site': 'fromPlatform',
            'Hidden': 'hidden'}
FORMATS = ['SafeTensor', 'PickleTensor', 'GGUF', 'Diffusers', 'Core ML', 'ONNX', 'Pt', 'Other']
TYPE_FALLBACK = ['Checkpoint', 'TextualInversion', 'Hypernetwork', 'AestheticGradient', 'LORA',
                 'LoCon', 'DoRA', 'Controlnet', 'Upscaler', 'MotionModule', 'VAE', 'TextEncoder',
                 'UNet', 'CLIPVision', 'Poses', 'Wildcards', 'Workflows', 'ComfyWorkflows',
                 'Detection', 'VisionLanguage', 'CLIP', 'LLM', 'Other']
HF_MODEL_FORMATS = {'.safetensors': 'SafeTensor', '.sft': 'SafeTensor', '.ckpt': 'Checkpoint', '.bin': 'Binary',
                    '.pt': 'PyTorch', '.pth': 'PyTorch', '.gguf': 'GGUF', '.onnx': 'ONNX',
                    '.tflite': 'TFLite', '.mlmodel': 'Core ML', '.h5': 'HDF5', '.msgpack': 'Flax', '.param': 'NCNN'}
CAPABILITIES = {'civitai': ['q', 'sort', 'bases', 'types', 'category', 'period', 'checkpoint',
                            'formats', 'status', 'username', 'tags', 'from', 'to'],
                'hf': ['q', 'sort', 'username', 'tags']}
_option_cache = None
_option_lock = threading.Lock()


def _client():
    return httpx.Client(timeout=httpx.Timeout(22, connect=10), headers={'User-Agent': 'Civitai-Model-Info'})


def _values(filters, key):
    value = filters.get(key)
    values = value if isinstance(value, (tuple, list)) else [value]
    return list(dict.fromkeys(str(item).strip() for item in values if item is not None and str(item).strip()))


def _first(filters, key):
    return next(iter(_values(filters, key)), '')


def _civ_json(client, endpoint, token, **params):
    return civitai.request_json(client, endpoint, token or '', **params)


def options(token=''):
    # Group names mirror the Models picker. Refresh the actual candidate IDs from the public
    # API so newly introduced active models can still be selected before the group map is updated.
    global _option_cache
    with _option_lock:
        now = time.monotonic()
        if _option_cache and now < _option_cache[0]:
            return _option_cache[1]
        with Path(__file__).with_name('browser_base_groups.json').open(encoding='utf-8') as f:
            families = json.load(f)
        fallback = False
        try:
            with _client() as client:
                enums = _civ_json(client, 'enums', '')
            active = enums['ActiveBaseModel']
            types = enums['ModelType']
            if not isinstance(active, list) or not isinstance(types, list) or not active or not types:
                raise ValueError('invalid model enums')
        except (httpx.HTTPError, GalleryError, KeyError, ValueError):
            active = [name for names in families.values() for name in names]
            types = TYPE_FALLBACK
            fallback = True
        active_set = set(active)
        groups = []
        for family, members in families.items():
            names = [name for name in members if name in active_set]
            if names:
                groups.append({'group': family, 'items': names})
                active_set.difference_update(names)
        if active_set:
            groups.append({'group': 'Other', 'items': [name for name in active if name in active_set]})
        data = {'bases': groups, 'types': types, 'formats': FORMATS, 'statuses': [*STATUSES, 'Featured'],
                'sorts': SORTS, 'capabilities': CAPABILITIES, 'cachedFallback': fallback}
        _option_cache = (now + (60 if fallback else 6 * 3600), data)
        return data


def _civ_images(images):
    for item in images or []:
        url = item.get('url') or ''
        parsed = urlsplit(url)
        if parsed.hostname not in civitai.IMAGE_HOSTS:
            continue
        kind = item.get('type', 'image')
        if kind == 'image':
            yield item
        elif kind == 'video' and parsed.hostname in ('image.civitai.com', 'image.civitai.green', 'images.civitai.com'):
            # The Civitai image CDN can transcode a video to its first frame.
            parts = parsed.path.strip('/').split('/')
            if len(parts) in (3, 4) and all(parts):
                name = parts[-1].rsplit('.', 1)[0] + '.jpeg'
                path = '/' + '/'.join([*parts[:2], 'anim=false,transcode=true,width=640,original=false', name])
                yield {**item, 'url': parsed._replace(path=path, query='', fragment='').geturl()}


def _civ_model(data, site='com'):
    model_id = str(data['id'])
    versions = []
    for version in data.get('modelVersions') or []:
        files = []
        for file in version.get('files') or []:
            name = file.get('name')
            if not file.get('id') or not file.get('downloadUrl') or not valid_weight_name(name):
                continue
            if file.get('type') in ('Archive', 'Training Data', 'Config', 'Workflow'):
                continue
            metadata = file.get('metadata') or {}
            hashes = file.get('hashes') or {}
            files.append({'id': str(file['id']), 'name': name, 'type': file.get('type', ''),
                          'size': round((file.get('sizeKB') or 0) * 1024), 'format': metadata.get('format') or '',
                          'precision': metadata.get('fp') or '', 'sha256': hashes.get('SHA256') or '',
                          'autoV2': hashes.get('AutoV2') or '',
                          'url': file['downloadUrl'], 'primary': bool(file.get('primary'))})
        if len(files) == 1 and files[0]['type'] in ('Model', 'Pruned Model'):
            files[0]['primary'] = True
        media = _civ_images(version.get('images'))
        images = list(media) if version.get('_detailLoaded') else [next(media, {})]
        cover = images[0] if images else {}
        previews = [{'url': image['url'], 'id': image.get('id'), 'example': civitai.example_recipe(image)}
                    for image in images] if version.get('_detailLoaded') else []
        stats = version.get('stats') or {}
        settings = version.get('settings') or version.get('usageTips') or {}
        words = version.get('trainedWords')
        triggers = [word for word in words if isinstance(word, str) and word.strip()] if isinstance(words, list) else []
        paid = version.get('paidAccess')
        timed = isinstance(paid, dict) and paid.get('permanent') is False
        deadline = version.get('earlyAccessDeadline') or version.get('earlyAccessEndsAt') or (paid.get('endsAt') if timed else None)
        versions.append({'id': str(version['id']), 'name': version.get('name') or str(version['id']),
                         'base': version.get('baseModel') or '', 'image': cover.get('url', ''),
                         'example': previews[0]['example'] if previews else {}, 'previews': previews,
                         'description': plain_text(version.get('description')), 'triggers': triggers,
                         'publishedAt': version.get('publishedAt') or '', 'availability': version.get('availability') or '',
                         'earlyAccess': timed or version.get('availability') == 'EarlyAccess',
                         'earlyAccessUntil': deadline if isinstance(deadline, str) else '',
                         'downloads': stats.get('downloadCount'), 'likes': stats.get('thumbsUpCount'),
                         'reviews': stats.get('ratingCount'), 'rating': stats.get('rating'), 'air': version.get('air') or '',
                         'strength': settings.get('strength') if isinstance(settings, dict) else None,
                         'detailLoaded': bool(version.get('_detailLoaded')), 'files': files})
    stats = data.get('stats') or {}
    return {'source': 'civitai', 'id': model_id, 'name': data.get('name') or model_id,
            'author': (data.get('creator') or {}).get('username') or '', 'type': data.get('type') or '',
            'site': site, 'url': (CIV_RED_SITE if site == 'red' else CIV_SITE) + '/models/' + model_id,
            'image': next((v['image'] for v in versions if v['image']), ''),
            'description': plain_text(data.get('description')), 'tags': data.get('tags') or [],
            'downloads': stats.get('downloadCount'), 'likes': stats.get('thumbsUpCount'),
            'availability': data.get('mode') or data.get('availability') or '', 'versions': versions}


def _native_result(url, message):
    return {'items': [], 'next': None, 'nativeOnly': True, 'nativeUrl': url, 'notice': message}


def download_history(token):
    headers = {'Authorization': 'Bearer ' + token}
    with _client() as client:
        response = client.get(CIV_SITE + '/api/trpc/download.getAllByUser', headers=headers, follow_redirects=False)
        if response.status_code in (401, 403):
            raise GalleryError('APIキーを確認してください。', response.status_code)
        if response.status_code == 429:
            raise GalleryError('Civitaiの利用制限に達しました。時間を置いて再試行してください。', 429)
        response.raise_for_status()
        try:
            items = response.json()['result']['data']['json']['items']
        except (ValueError, KeyError, TypeError) as exc:
            raise GalleryError('Civitaiの応答を読み取れませんでした。', 502) from exc
    if not isinstance(items, list):
        raise GalleryError('Civitaiの応答を読み取れませんでした。', 502)
    history = []
    for row in items:
        version = row.get('modelVersion') or {}
        model = version.get('model') or {}
        file = row.get('file') or {}
        if not model.get('id') or not version.get('id'):
            continue
        history.append({'source':'civitai', 'modelId':str(model['id']), 'name':model.get('name') or '',
                        'versionId':str(version['id']), 'versionName':version.get('name') or '',
                        'base':version.get('baseModel') or '', 'kind': model.get('type') or '',
                        'fileId':str(file.get('id') or ''), 'filename':file.get('name') or '',
                        'downloadedAt':row.get('downloadAt') or ''})
    return history


def _civ_feed_url(filters, site):
    params = []
    for key, param in [('q', 'query'), ('sort', 'sort'), ('types', 'types'), ('bases', 'baseModels'),
                       ('category', 'tag'), ('period', 'period'), ('checkpoint', 'checkpointType'),
                       ('formats', 'fileFormats'), ('from', 'publishedFrom'), ('to', 'publishedTo'), ('username', 'username')]:
        params.extend((param, value) for value in _values(filters, key))
    if not _first(filters, 'category') and _values(filters, 'tags'):
        params.append(('tag', _first(filters, 'tags')))
    for status in _values(filters, 'status'):
        param = STATUSES.get(status) or {'Featured': 'isFeatured', 'Hidden': 'hidden'}.get(status)
        if param:
            params.append((param, 'true'))
    return (CIV_RED_SITE if site == 'red' else CIV_SITE) + '/models?' + urlencode(params)


def _civ_reference(client, value, token, site):
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or parsed.hostname not in ('civitai.com', 'civitai.red', 'civitai.green',
                                                          'www.civitai.com', 'www.civitai.red'):
        return '', ''
    model = re.fullmatch(r'/models/([1-9][0-9]{0,17})(?:/[^/]*)?/?', parsed.path)
    if model:
        version = next(iter(parse_qs(parsed.query).get('modelVersionId', [])), '')
        if version and not re.fullmatch(r'[1-9][0-9]{0,17}', version):
            raise GalleryError('Civitai URLのバージョンIDを確認してください。')
        return model[1], version
    version = re.fullmatch(r'/api/(?:v1/model-versions|download/models)/([1-9][0-9]{0,17})/?', parsed.path)
    if version:
        data = _civ_json(client, 'model-versions/' + version[1], token, site=site)
        return str(data['modelId']), version[1]
    raise GalleryError('CivitaiのモデルまたはバージョンのURLを指定してください。')


def _civ_search(client, filters, cursor, token):
    values = lambda key: _values(filters, key)
    first = lambda key: _first(filters, key)
    query = first('q')
    site = 'com' if first('site') == 'com' else 'red'
    host = urlsplit(query).hostname
    if host in CIV_RED_HOSTS:
        site = 'red'
    elif host in ('civitai.com', 'www.civitai.com', 'civitai.green'):
        site = 'com'
    model_id, requested_version = _civ_reference(client, query, token, site)
    if model_id:
        model = _civ_json(client, 'models/' + model_id, token, site=site)
        if str(model.get('id')) != model_id:
            raise GalleryError('モデル情報が選択中のモデルと一致しません。', 502)
        card = _civ_model(model, site)
        if requested_version:
            selected = next((item for item in card['versions'] if item['id'] == requested_version), None)
            if selected is None:
                return {'items': [], 'next': None}
            card.update(image=selected['image'], preferredVersion=requested_version)
        return {'items': [card], 'next': None}

    statuses = values('status')
    sort = first('sort') or ('Relevancy' if first('q') else 'Hot')
    if sort not in SORTS['civitai']:
        raise GalleryError('Civitaiの並べ替え項目を選んでください。')
    if first('from') or first('to') or any(item not in STATUSES for item in statuses):
        notice = 'この条件はCivitaiのモデル一覧で確認できます。'
        if len(set(values('category') + values('tags'))) > 1:
            notice += ' リンク先に引き継げるカテゴリ・タグは先頭の1件です。'
        return _native_result(_civ_feed_url(filters, site), notice)
    params = {'limit': PAGE_SIZE}
    if site == 'red':
        # The REST list endpoint otherwise uses its safe-only default even on Red.
        params['nsfw'] = 'true'
    for key, param in [('q', 'query'), ('period', 'period'), ('checkpoint', 'checkpointType'), ('username', 'username')]:
        value = first(key)
        if value:
            params[param] = value
    if sort and sort != 'Relevancy':
        params['sort'] = sort
    for key, param in [('types', 'types'), ('bases', 'baseModels')]:
        items = values(key)
        if items:
            params[param] = items
    bases, formats = values('bases'), values('formats')
    match_pt = 'Pt' in formats
    reported_formats = set(formats) - {'Pt'}
    if formats and not match_pt:
        # The v1 schema expects an array even for a single format. A .pt file can have
        # another reported format, so filtering upstream would discard valid OR matches.
        params['fileFormats'] = formats * 2 if len(formats) == 1 else formats
    params.update({STATUSES[status]: 'true' for status in statuses})
    tags = list(dict.fromkeys(values('category') + values('tags')))
    if tags:
        params['tag'] = tags[0].casefold()
    needed_tags = {tag.casefold() for tag in tags}
    items = []
    for _ in range(4):
        if cursor:
            params['cursor'] = cursor
        page = _civ_json(client, 'models', token, site=site, **params)
        for model in page.get('items') or []:
            if needed_tags.issubset({t.casefold() for t in model.get('tags') or []}):
                card = _civ_model(model, site)
                candidates = [v for v in card['versions'] if (not bases or v['base'] in bases)
                              and (not formats or any(f['format'] in reported_formats
                                   or (match_pt and f['name'].casefold().endswith('.pt')) for f in v['files']))]
                if not candidates and (bases or formats):
                    continue
                if candidates:
                    selected = candidates[0]
                    card['image'] = selected['image']
                    if bases or formats:
                        card['preferredVersion'] = selected['id']
                items.append(card)
        metadata = page.get('metadata') or {}
        next_cursor = metadata.get('nextCursor')
        if not next_cursor and metadata.get('nextPage'):
            next_cursor = next(iter(parse_qs(urlsplit(metadata['nextPage']).query).get('cursor', [])), None)
        next_cursor = str(next_cursor) if next_cursor is not None and str(next_cursor) != cursor else None
        if items or not next_cursor:
            return {'items': items, 'next': next_cursor}
        cursor = next_cursor
    return {'items': [], 'next': cursor, 'notice': 'ここまでの結果に一致はありません。次の結果を読み込めます。'}


def _hf_response(client, url, params=None):
    response = client.get(url, params=params)
    if not response.is_success:
        status = response.status_code
        messages = {401: 'このHugging Faceリポジトリにはアクセス権が必要です。',
                    403: 'このHugging Faceリポジトリにはアクセス権が必要です。',
                    404: 'Hugging Faceのモデルが見つかりません。',
                    429: 'Hugging Faceの利用制限に達しました。時間を置いて再試行してください。'}
        raise GalleryError(messages.get(status, 'Hugging Faceからモデル情報を取得できませんでした。'),
                           status if status in messages else 502)
    return response


def _hf_image_candidates(body, data, repo_url, revision):
    base = repo_url + '/resolve/' + quote(revision, safe='') + '/'
    siblings = {item.get('rfilename') for item in data.get('siblings') or []}
    seen = set()
    for src in huggingface.card_images(body, data):
        if not isinstance(src, str) or not src.strip():
            continue
        url = urljoin(base, src).replace('/blob/', '/resolve/', 1)
        try:
            p = urlsplit(url)
            allowed = (p.scheme == 'https' and huggingface.allowed_host(p.hostname or '') and not p.username
                       and not p.password and p.port in (None, 443))
        except ValueError:
            continue
        if not allowed or not huggingface.IMAGE_SUFFIX.search(p.path):
            continue
        if url in seen or re.search(r'(?:^|[/_.-])(?:badge|logo|icon)(?:[/_.-]|$)', p.path, re.I):
            continue
        if 'siblings' in data and url.startswith(base):
            if unquote(p.path[len(urlsplit(base).path):]) not in siblings:
                continue
        seen.add(url)
        yield url


def _is_hf_image(client, url):
    try:
        for _ in range(4):
            parsed = urlsplit(url)
            if (parsed.scheme != 'https' or not huggingface.allowed_host(parsed.hostname or '')
                    or parsed.username or parsed.password or parsed.port not in (None, 443)):
                return False
            with client.stream('GET', url, headers={'Range': 'bytes=0-63'}, timeout=5.0) as response:
                if response.is_redirect and response.headers.get('location'):
                    url = urljoin(url, response.headers['location'])
                    continue
                if not response.is_success:
                    return False
                # Some repositories serve valid images as application/octet-stream.
                header = next(response.iter_bytes(chunk_size=32), b'')
                return (header.startswith((b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff', b'BM'))
                        or header[8:12] == b'WEBP' or (header[4:8] == b'ftyp' and b'avif' in header))
    except (httpx.HTTPError, ValueError):
        pass
    return False


def _hf_model(data, body='', client=None):
    repo = data['id']
    url = huggingface.HUB + '/' + quote(repo, safe='/')
    commit = data.get('sha') or ''
    card = data.get('cardData') or {}
    tags = data.get('tags') or []
    base = card.get('base_model') or ''
    if isinstance(base, list):
        base = ', '.join(str(item) for item in base)
    candidates = _hf_image_candidates(body, data, url, commit or 'main')
    social = 'https://cdn-thumbnails.huggingface.co/social-thumbnails/models/' + quote(repo, safe='/') + '.png'
    if client is None:  # A results page must not make a separate request per card.
        image = next(candidates, social)
    else:
        image = ''
        for index, candidate in enumerate(candidates):
            if index >= 4:
                break
            if _is_hf_image(client, candidate):
                image = candidate
                break
        if not image and _is_hf_image(client, social):
            image = social
    files = []
    if re.fullmatch(r'[0-9a-fA-F]{40,64}', commit):
        for item in data.get('siblings') or []:
            name = item.get('rfilename') or ''
            path = PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or '\\' in name or not valid_weight_name(path.name):
                continue
            fmt = HF_MODEL_FORMATS.get(path.suffix.lower(), path.suffix[1:].upper())
            files.append({'id': name, 'name': path.name, 'type': '', 'size': item.get('size') or 0,
                          'format': fmt, 'sha256': (item.get('lfs') or {}).get('sha256') or '',
                          'gitBlobId': item.get('blobId') or '' if not item.get('lfs') else '',
                          'url': f'{url}/resolve/{commit}/{quote(name, safe="/")}', 'primary': False})
    if len(files) == 1:
        files[0]['primary'] = True
    model_type = 'LORA' if 'lora' in tags else data.get('pipeline_tag') or data.get('library_name') or ''
    version = {'id': commit, 'name': commit[:8] or 'HEAD', 'base': base, 'image': image,
               'description': '', 'triggers': [], 'files': files, 'publishedAt': data.get('lastModified') or ''}
    return {'source': 'hf', 'id': repo, 'name': repo.split('/')[-1], 'author': data.get('author') or repo.partition('/')[0],
            'url': url, 'image': image, 'description': body, 'type': model_type, 'tags': tags, 'versions': [version],
            'downloads': data.get('downloads'), 'likes': data.get('likes'), 'availability': 'Gated' if data.get('gated') else 'Public'}


def _hf_search(client, filters, cursor):
    unsupported = [key for key in ('types', 'bases', 'category', 'period', 'checkpoint', 'formats', 'status', 'from', 'to')
                   if _values(filters, key)]
    if unsupported:
        raise GalleryError('Hugging Faceでは検索語、作者、タグ、並べ替えを指定できます。')
    sort = _first(filters, 'sort') or 'Trending'
    if sort not in HF_SORTS:
        raise GalleryError('Hugging Faceの並べ替え項目を選んでください。')
    query = _first(filters, 'q')
    ref = huggingface.reference(query)
    if ref:
        model = _hf_detail(client, ref['repo'], ref['revision'])
        author = _first(filters, 'username').casefold()
        tags = set(_values(filters, 'tags'))
        matches = (not author or author == model['author'].casefold()) and tags.issubset(set(model['tags']))
        model['preferredVersion'] = model['versions'][0]['id']
        return {'items': [model] if matches else [], 'next': None}
    params = {'limit': PAGE_SIZE, 'sort': HF_SORTS[sort], 'expand': ['sha', 'cardData', 'tags', 'lastModified',
              'likes', 'downloads', 'author', 'pipeline_tag', 'gated']}
    for key, param in [('q', 'search'), ('username', 'author')]:
        value = _first(filters, key)
        if value:
            params[param] = value
    if _values(filters, 'tags'):
        params['filter'] = _values(filters, 'tags')
    if cursor:
        params['cursor'] = cursor
    response = _hf_response(client, huggingface.HUB + '/api/models', params)
    next_url = response.links.get('next', {}).get('url') or ''
    next_cursor = next(iter(parse_qs(urlsplit(next_url).query).get('cursor', [])), None)
    return {'items': [_hf_model(model) for model in response.json()], 'next': next_cursor}


def search(source, filters=None, cursor=None, token=''):
    filters = filters or {}
    query = _first(filters, 'q')
    if query.lower().startswith(('http://', 'https://')):
        host = (urlsplit(query).hostname or '').removeprefix('www.')
        if source != 'hf' and host in ('huggingface.co', 'hf.co'):
            raise GalleryError('このURLはHugging Faceのモデルです。取得元でHugging Faceを選んでください。')
        if source != 'civitai' and host in ('civitai.com', 'civitai.red', 'civitai.green'):
            raise GalleryError('このURLはCivitaiのモデルです。取得元でCivitaiを選んでください。')
    try:
        with _client() as client:
            if source == 'civitai':
                return _civ_search(client, filters, cursor, token)
            if source == 'hf':
                return _hf_search(client, filters, cursor)
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise GalleryError('モデルの検索結果を取得できませんでした。時間を置いて再試行してください。', 502) from exc
    raise GalleryError('モデルの取得元を選んでください。')


def _hf_detail(client, repo, revision=''):
    if not re.fullmatch(huggingface.PART + '(?:/' + huggingface.PART + ')?', repo):
        raise GalleryError('Hugging Faceのリポジトリ名を確認してください。')
    url = huggingface.HUB + '/api/models/' + quote(repo, safe='/')
    if revision:
        if not isinstance(revision, str) or revision in ('.', '..') or len(revision) > 255:
            raise GalleryError('Hugging Faceのリビジョンを確認してください。')
        url += '/revision/' + quote(revision, safe='')
    data = _hf_response(client, url, {'blobs': 'true'}).json()
    commit = data.get('sha') or ''
    body = ''
    if re.fullmatch(r'[0-9a-fA-F]{40,64}', commit):
        # The raw route returns repository Markdown directly, including for repositories with LFS weights.
        try:
            with client.stream('GET', f'{huggingface.HUB}/{quote(repo, safe="/")}/raw/{commit}/README.md') as readme:
                if readme.is_success:
                    chunks = bytearray()
                    for chunk in readme.iter_bytes(chunk_size=16 * 1024):
                        chunks.extend(chunk)
                        if len(chunks) >= 256 * 1024:
                            break
                    text = chunks.decode('utf-8', errors='replace').replace('\r\n', '\n')
                    body = re.sub(r'^---\s*\n.*?\n---(?:\n|$)', '', text, count=1, flags=re.S).strip()
        except httpx.HTTPError:
            pass
    return _hf_model(data, body, client)


def detail(source, id, token='', version_id=None, *, site='com'):
    try:
        with _client() as client:
            if source == 'civitai' and re.fullmatch('[1-9][0-9]{0,17}', str(id)):
                data = _civ_json(client, 'models/' + str(id), token, site=site)
                if str(data.get('id')) != str(id):
                    raise GalleryError('モデル情報が選択中のモデルと一致しません。', 502)
                versions = data.get('modelVersions') or []
                selected = next(iter(versions), None)
                if version_id:
                    selected = next((v for v in versions if str(v.get('id')) == str(version_id)), None)
                if version_id and selected is None:
                    raise GalleryError('このモデルのバージョンが見つかりません。', 404)
                if selected:
                    expanded = _civ_json(client, 'model-versions/' + str(selected['id']), token, site=site)
                    if str(expanded.get('modelId')) != str(id) or str(expanded.get('id')) != str(selected['id']):
                        raise GalleryError('バージョン情報が選択中のモデルと一致しません。', 502)
                    selected.update(expanded, _detailLoaded=True)
                return _civ_model(data, site)
            if source == 'hf':
                return _hf_detail(client, str(id), version_id or '')
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise GalleryError('モデルの詳細を取得できませんでした。時間を置いて再試行してください。', 502) from exc
    raise GalleryError('モデルIDを確認してください。')
