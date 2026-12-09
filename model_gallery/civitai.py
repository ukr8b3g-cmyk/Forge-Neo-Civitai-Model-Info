import hashlib
import io
import json
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from .storage import image_exists, put_example


WEBP_QUALITY = 80


class GalleryError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ('br', 'p', 'div', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre'):
            self.parts.append('\n')

    def handle_data(self, data):
        self.parts.append(data)


def plain_text(value):
    parser = PlainText()
    parser.feed(str(value or ''))
    return ''.join(parser.parts).strip()


def comfy_graph(value):
    if isinstance(value, str) and value.lstrip().startswith('{'):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return {}
    if not isinstance(value, dict):
        return {}
    nodes = value.get('prompt', value)
    if isinstance(nodes, dict) and any(isinstance(node, dict) and 'class_type' in node for node in nodes.values()):
        return nodes
    return {}


def conditioning_prompts(nodes):
    def inputs(link):
        if isinstance(link, list) and len(link) == 2:
            node = nodes.get(str(link[0]))
            if isinstance(node, dict) and isinstance(node.get('inputs'), dict):
                return node['inputs']
        return {}

    candidates = {'prompt': set(), 'negativePrompt': set()}
    for node in nodes.values():
        if not isinstance(node, dict) or not isinstance(node.get('inputs'), dict):
            continue
        pins = node['inputs']
        if 'positive' not in pins or 'negative' not in pins:
            continue
        for role, field in [('positive', 'prompt'), ('negative', 'negativePrompt')]:
            text = inputs(pins[role]).get('text')
            if isinstance(text, list):
                text = inputs(text).get('value')
            if isinstance(text, str) and text.strip():
                candidates[field].add(text)
    return {key: next(iter(texts)) for key, texts in candidates.items() if len(texts) == 1}


def example_recipe(image):
    """Read reusable values from this image only. Keep prompt whitespace intact."""
    meta = image.get('meta') or {}
    if not isinstance(meta, dict) or not meta:
        return {}
    values = {str(k).lower(): v for k, v in meta.items()}
    prompt_graph = comfy_graph(values.get('prompt'))
    prompts = {}
    for key, aliases in [('prompt', ('prompt', 'positive prompt', 'positive_prompt', 'positiveprompt')), ('negativePrompt', ('negativeprompt', 'negative prompt', 'negative_prompt'))]:
        for alias in aliases:
            value = values.get(alias)
            if isinstance(value, str) and value.strip() and not (alias == 'prompt' and prompt_graph):
                prompts[key] = value
                break
    if len(prompts) < 2:
        nodes = prompt_graph or comfy_graph(values.get('comfy'))
        for key, value in conditioning_prompts(nodes).items():
            prompts.setdefault(key, value)
    settings = {}
    for label, key in [('Steps','steps'), ('Sampler','sampler'), ('Schedule type','scheduler'),
                       ('CFG scale','cfgscale'), ('Seed','seed'), ('Shift','shift'),
                       ('Denoising strength','denoising strength'), ('Denoising strength','denoise'),
                       ('Engine','engine'), ('Model','model')]:
        value = values.get(key)
        if isinstance(value, (str, int, float)) and str(value).strip():
            settings[label] = str(value)
    width, height = values.get('width') or image.get('width'), values.get('height') or image.get('height')
    if width:
        settings['Width'] = str(width)
    if height:
        settings['Height'] = str(height)
    if not width or not height:
        size = values.get('size')
        if isinstance(size, str) and size.strip():
            settings['Size'] = size
    if settings:
        prompts['settings'] = settings
    resources = []
    names = values.get('resources')
    if isinstance(names, list):
        for row in names:
            if not isinstance(row, dict):
                continue
            name = row.get('name')
            if not isinstance(name, str) or not name.strip():
                continue
            kind = row.get('type') or ''
            version = row.get('versionName') or ''
            resource = {'name': name, 'type': str(kind), 'version': str(version)}
            weight = row.get('weight', row.get('strength'))
            if weight is not None and isinstance(weight, (str, int, float)):
                resource['weight'] = str(weight)
            model_id = str(row.get('modelId') or '')
            version_id = str(row.get('modelVersionId') or row.get('versionId') or '')
            if re.fullmatch(r'[0-9]+', model_id):
                resource['url'] = 'https://civitai.com/models/' + model_id
                if re.fullmatch(r'[0-9]+', version_id):
                    resource['url'] += '?modelVersionId=' + version_id
            if resource not in resources:
                resources.append(resource)
    if resources:
        prompts['resources'] = resources
    return prompts


def version_id(value):
    value = value.strip()
    if not value:
        return None
    if not value.isascii() or not value.isdigit():
        if not site_from_url(value):
            raise GalleryError('CivitaiのバージョンURLまたはバージョンIDを入力してください。')
        url = urlsplit(value)
        if re.fullmatch(r'/api/v1/model-versions/\d+/?', url.path):
            value = url.path.rstrip('/').split('/')[-1]
        elif re.fullmatch(r'/models/\d+(?:/[^/]*)?/?', url.path):
            value = parse_qs(url.query).get('modelVersionId', [''])[0]
    if not re.fullmatch('[1-9][0-9]{0,17}', value):
        raise GalleryError('URLにバージョンIDがありません。Civitaiで対象バージョンを選んでください。')
    return int(value)


def site_from_url(value):
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value.strip())
    except ValueError:
        return None
    if url.scheme == 'https':
        if url.hostname in ('civitai.red', 'www.civitai.red'):
            return 'red'
        if url.hostname in ('civitai.com', 'www.civitai.com', 'civitai.green'):
            return 'com'
    return None


API = 'https://civitai.com/api/v1/'
RED_API = 'https://civitai.red/api/v1/'
IMAGE_HOSTS = {'image.civitai.com', 'image.civitai.green', 'images.civitai.com', 'blobs-b2.civitai.com'}


def request_json(client, endpoint, token, *, site='com', **params):
    headers = {'Authorization': 'Bearer ' + token} if token else {}
    response = client.get((RED_API if site == 'red' else API) + endpoint, headers=headers, params=params)
    messages = {401: 'APIキーを確認してください。', 403: 'このモデルの情報を取得する権限がありません。',
                404: 'Civitaiで一致するバージョンが見つかりません。', 429: 'Civitaiの利用制限に達しました。時間を置いて再試行してください。'}
    if not response.is_success:
        raise GalleryError(messages.get(response.status_code, 'Civitaiから情報を取得できませんでした。'),
                           response.status_code if response.status_code in messages else 502)
    try:
        data = response.json()
    except ValueError as exc:
        raise GalleryError('Civitaiから有効な情報が返りませんでした。', 502) from exc
    if not isinstance(data, dict):
        raise GalleryError('Civitaiの応答を読み取れませんでした。', 502)
    return data


def webp_image(raw, quality, max_edge=None):
    raw.seek(0)
    with Image.open(raw) as im:
        if im.width * im.height > (Image.MAX_IMAGE_PIXELS or 89478485) or getattr(im, 'is_animated', False):
            raise GalleryError('この画像は静止画として保存できません。')
        im = ImageOps.exif_transpose(im)
        if max_edge:
            im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        mode = 'RGBA' if 'A' in im.getbands() or 'transparency' in im.info else 'RGB'
        output = io.BytesIO()
        im.convert(mode).save(output, format='WEBP', quality=quality)
        return output.getvalue()


def fetch_image(client, url, quality, allowed_host=IMAGE_HOSTS.__contains__, *, max_edge=None):
    return webp_image(fetch_image_bytes(client, url, allowed_host), quality, max_edge)


def fetch_image_bytes(client, url, allowed_host):
    for _ in range(4):
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not allowed_host(parsed.hostname or '') or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise GalleryError('対応していない作例URLです。')
        with client.stream('GET', url) as response:
            if response.is_redirect and response.headers.get('location'):
                url = urljoin(url, response.headers['location'])
                continue
            response.raise_for_status()
            raw = io.BytesIO()
            for chunk in response.iter_bytes():
                raw.write(chunk)
                if raw.tell() > 64 * 1024 * 1024:
                    raise GalleryError('作例のファイルが大きすぎます。')
        raw.seek(0)
        return raw
    raise GalleryError('画像の取得先を確認できませんでした。')


def example_identity(entry):
    url = entry['url']
    image_id = entry.get('id')
    if not image_id:
        match = re.search(r'/(\d+)\.[a-zA-Z0-9]+$', urlsplit(url).path)
        image_id = int(match[1]) if match else None
    url_key = hashlib.sha256(url.encode()).hexdigest()
    keys = (hashlib.sha256(str(image_id).encode()).hexdigest(), url_key) if image_id else (url_key,)
    return image_id, keys


def example_key(folder, keys, cover=None):
    if cover in keys and image_exists(folder, cover):
        return cover
    return next((key for key in keys if image_exists(folder, key)), keys[0])


def collect(client, version, token, folder, old, limit, quality, *, site='com', cover=None, matched=None):
    rows = []
    seen = matched if matched is not None else set()
    skipped = 0
    previous = {row['key']: row for row in old}
    for entry in version.get('images') or []:
        url = entry.get('url')
        if not url or entry.get('type', 'image') != 'image':
            continue
        image_id, keys = example_identity(entry)
        if seen.intersection(keys):
            seen.update(keys)
            continue
        key = example_key(folder, keys, cover)
        if not image_exists(folder, key):
            try:
                data = fetch_image(client, url, quality)
            except (GalleryError, httpx.HTTPError, UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError):
                skipped += 1
                continue
            put_example(folder, key, data)
        seen.update(keys)
        meta = entry.get('meta') or previous.get(key, {}).get('meta') or {}
        if not meta and isinstance(image_id, int):
            try:
                items = request_json(client, 'images', token, site=site, imageId=image_id, withMeta='true', limit=1).get('items', [])
                meta = next((i.get('meta') for i in items if i.get('id') == image_id), {}) or {}
            except (GalleryError, httpx.HTTPError):
                pass  # The image is still useful when generation data is unavailable.
        row = {'key': key, 'meta': meta if isinstance(meta, dict) else {},
               'width': entry.get('width'), 'height': entry.get('height')}
        if not row['meta'] and previous.get(key, {}).get('example'):
            row['example'] = previous[key]['example']
        rows.append(row)
        if len(rows) >= limit:
            break
    if skipped and not rows:
        raise GalleryError('作例画像を取得できませんでした。時間を置いて再試行してください。', 502)
    return rows, skipped
