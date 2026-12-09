"""Read the public OpenModelDB catalog and the Civitai records in CivArchive."""
import json
import re
import threading
import time
from pathlib import PurePosixPath
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import httpx
from .browser_downloads import valid_weight_name
from .civitai import GalleryError, example_recipe, plain_text

SOURCES = {'archive', 'openmodeldb'}
IMAGE_HOSTS = {'openmodeldb.info', 'civarchive.com', 'c.genur.art', 'imgsli.com'}
OM = 'https://openmodeldb.info'
ARCHIVE = 'https://civarchive.com'
PAGE = 24
_catalog_lock = threading.Lock()
_catalog = {}
_catalog_time = 0.0


def catalog():
    global _catalog, _catalog_time
    with _catalog_lock:
        if not _catalog or time.monotonic() - _catalog_time > 900:
            r = httpx.get(OM + '/api/v1/models.json', timeout=20)
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, dict):
                raise GalleryError('OpenModelDBの一覧を読み取れません。', 502)
            _catalog, _catalog_time = data, time.monotonic()
        return _catalog


def direct_priority(url):
    """Prefer mirrors that serve the file itself. Share pages remain accessible on the source site."""
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None, 443):
        return 0
    host, path = parsed.hostname, parsed.path
    if host == 'objectstorage.us-phoenix-1.oraclecloud.com' and path.startswith('/n/ax6ygfvpvzka/b/open-modeldb-files/o/'):
        return 5
    if host == 'huggingface.co' and '/resolve/' in path:
        return 4
    if host in ('civitai.com', 'civitai.red') and path.startswith('/api/download/models/'):
        return 3
    if host == 'github.com' and '/releases/download/' in path:
        return 2
    return int(host == 'archive.org' and path.startswith('/download/'))


def open_model(key, data):
    images = data.get('images') or []
    cover = next((pic['thumbnail'] for pic in images if pic.get('thumbnail')), '')
    files = []
    for index, file in enumerate(data.get('resources') or []):
        links = [link for link in file.get('urls', []) if isinstance(link, str) and direct_priority(link)]
        if not links:
            continue
        url = max(links, key=direct_priority)
        name = unquote(PurePosixPath(urlsplit(url).path).name)
        if not valid_weight_name(name):
            continue
        files.append({'id': str(index), 'name': name, 'size': file.get('size') or 0,
                      'sha256': file.get('sha256') or '', 'format': file.get('type') or '',
                      'url': url, 'primary': not files})
    name = data.get('name') or key
    base = ' · '.join(str(x) for x in (data.get('architecture'), f"{data['scale']}×" if data.get('scale') else '') if x)
    author = data.get('author') or ''
    if isinstance(author, list):
        author = ', '.join(map(str, author))
    cover = urljoin(OM, cover) if cover else ''
    return {'source': 'openmodeldb', 'id': key, 'name': name, 'author': author, 'type': 'Upscaler',
            'url': OM + '/models/' + key, 'image': cover, 'description': plain_text(data.get('description')),
            'license': data.get('license'), 'tags': data.get('tags') or [], 'versions': [
                {'id': key, 'name': data.get('date') or name, 'base': base, 'image': cover,
                 'description': '', 'triggers': [], 'files': files}]}


def archive_page(path, params):
    # Request the public page directly so a new site's build ID cannot invalidate local URLs.
    with httpx.Client(timeout=20) as client:
        for _ in range(4):
            r = client.get(ARCHIVE + path, params=params)
            if not r.is_redirect:
                break
            parsed = urlsplit(urljoin(str(r.url), r.headers.get('location', '')))
            if parsed.scheme != 'https' or parsed.netloc != 'civarchive.com':
                raise GalleryError('CivArchiveの転送先を確認できません。', 502)
            path, params = parsed.path, parse_qs(parsed.query)
        r.raise_for_status()
    script = re.search(r'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
    if not script:
        raise GalleryError('CivArchiveの公開データを読み取れません。', 502)
    return json.loads(script[1])['props']['pageProps']


def archive_id(url):
    parts = urlsplit(url)
    if parts.netloc != 'civarchive.com' or parts.scheme != 'https':
        return None
    model = re.fullmatch(r'/(?:civitai/)?models/([0-9]+)(?:/versions/([0-9]+)|/[^/?]+)?/?', parts.path)
    if not model:
        return None
    ver = model[2] or parse_qs(parts.query).get('modelVersionId', [''])[0]
    if ver and not re.fullmatch('[0-9]+', ver):
        return None
    return model[1] + ('/' + ver if ver else '')


def archive_model(model_id, version_id, name, kind, author, cover, description=''):
    url = f'{ARCHIVE}/models/{model_id}' + (f'?modelVersionId={version_id}' if version_id else '')
    return {'source': 'archive', 'id': archive_id(url), 'name': name, 'type': kind,
            'author': author or '', 'url': url, 'image': cover or '', 'description': plain_text(description)}


def archive_detail(key):
    if not re.fullmatch(r'[0-9]{1,22}(?:/[0-9]{1,22})?', key):
        raise GalleryError('CivArchiveのモデルURLを確認してください。')
    mid, _, requested = key.partition('/')
    props = archive_page('/models/' + mid, {'modelVersionId': requested} if requested else {})
    data = props.get('model')
    if not data:
        raise GalleryError('アーカイブにモデル情報がありません。', 404)
    v = props.get('version') or data.get('version') or {}
    vid = str(v.get('id') or '')
    if requested and vid != requested:
        raise GalleryError('指定のアーカイブ版が見つかりません。', 404)
    cover_image = next((pic for pic in v.get('images') or []
                        if pic.get('image_url') or (pic.get('type') != 'video' and pic.get('url'))), {})
    cover = cover_image.get('image_url') or cover_image.get('url') or ''
    result = archive_model(mid, vid, data.get('name'), data.get('type'), data.get('creator_username')
                           or data.get('username'), cover, data.get('description'))
    files = []
    if v.get('allow_download') is not False:
        for file in v.get('files') or []:
            if not valid_weight_name(file.get('name')):
                continue
            urls = [file.get('download_url')]
            urls.extend(m.get('url') for m in file.get('mirrors') or []
                        if not m.get('deleted_at') and not m.get('is_gated') and not m.get('is_paid'))
            direct = [u for u in urls if u and direct_priority(u)]
            if not direct:
                continue
            url = next((u for u in direct if urlsplit(u).hostname == 'huggingface.co'), direct[0])
            files.append({'id': str(file['id']), 'name': file['name'], 'size': round((file.get('size_kb') or 0)*1024),
                          'format': PurePosixPath(file['name']).suffix.lstrip('.'), 'sha256': file.get('sha256') or '',
                          'url': url, 'primary': bool(file.get('is_primary'))})
    triggers = v.get('trigger') or []
    selected = {'id': vid, 'name': v.get('name') or vid, 'base': v.get('base_model') or '',
                'description': plain_text(v.get('description')), 'image': cover, 'example': example_recipe(cover_image),
                'triggers': triggers if isinstance(triggers,list) else [str(triggers)], 'files': files}
    result['versions'] = [selected] + [
        {'id': str(other['id']), 'name': other.get('name') or str(other['id']), 'detailId': f"{mid}/{other['id']}",
         'base': '', 'image': '', 'description': '', 'triggers': [], 'files': []}
        for other in data.get('versions') or [] if str(other.get('id', '')) != vid and str(other.get('id', '')).isdigit()]
    result['tags'] = data.get('tags') or []
    return result


def search(source, filters, cursor):
    page = int(cursor or 1)
    if not 1 <= page <= 100000:
        raise GalleryError('ページ番号を確認してください。')
    q = str(filters.get('q') or '').strip()
    if source == 'openmodeldb':
        models = catalog()
        parsed = urlsplit(q)
        if parsed.scheme:
            if parsed.hostname != 'openmodeldb.info' or not parsed.path.startswith('/models/'):
                raise GalleryError('OpenModelDBのモデルURLを入力してください。')
            return {'items': [detail(source, parsed.path.rsplit('/', 1)[-1])], 'next': None}
        text = q.casefold()
        rows = [(k,d) for k,d in models.items() if text in ' '.join(map(str, (k, d.get('name',''),
                d.get('author',''), d.get('architecture',''), *(d.get('tags') or [])))).casefold()]
        if filters.get('sort') == 'Name':
            rows.sort(key=lambda row: row[1].get('name', row[0]).casefold())
        else:
            rows.sort(key=lambda row: row[1].get('date') or '', reverse=True)
        start = (page-1)*PAGE
        return {'items': [open_model(k,d) for k,d in rows[start:start+PAGE]],
                'next': str(page+1) if start+PAGE < len(rows) else None, 'total': len(rows)}

    if q.startswith(('https://','http://')):
        key = archive_id(q)
        if not key:
            raise GalleryError('CivArchiveのモデルURLを入力してください。')
        return {'items': [archive_detail(key)], 'next': None}
    sort = {'Newest': 'newest', 'Oldest': 'oldest', 'Relevancy': 'relevance'}.get(filters.get('sort'), 'top')
    params = {'q': q, 'platform': 'civitai', 'kind': 'version', 'page': page, 'sort': sort}
    rating = {'include': 'all', 'exclude': 'safe'}.get(str(filters.get('mature')))
    if rating:
        params['rating'] = rating
    for field, target in [('types','type'), ('bases','base_model'), ('username','username'), ('tags','tags')]:
        value = filters.get(field)
        if value:
            params[target] = ','.join(value) if isinstance(value,list) else value
    data = archive_page('/search', params)['data']
    items = []
    for row in data.get('results') or []:
        mid, vid = str(row.get('model_id') or ''), str(row.get('version_id') or '')
        if not mid.isdigit() or not vid.isdigit():
            continue
        model = archive_model(mid, vid, row.get('name'), row.get('type'), row.get('username'), row.get('image_url'))
        model['versions'] = [{'id': vid, 'name': row.get('name') or vid, 'base': row.get('base_model') or '',
                              'image': model['image'], 'description': '', 'triggers': [], 'files': []}]
        items.append(model)
    total = int(data.get('total_hits') or 0)
    more = bool(data.get('results')) and page*50 < total
    return {'items': items, 'next': str(page+1) if more else None, 'total': total}


def detail(source, key):
    if source == 'archive':
        return archive_detail(key)
    data = catalog().get(key)
    if not data:
        raise GalleryError('OpenModelDBに該当するモデルがありません。', 404)
    return open_model(key, data)
