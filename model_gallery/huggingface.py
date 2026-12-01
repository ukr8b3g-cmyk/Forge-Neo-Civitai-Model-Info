import hashlib
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

import httpx
from PIL import Image

from . import civitai
from .storage import asset, atomic_write


HUB = 'https://huggingface.co'
PART = r'[\w-][\w.-]*'
IMAGE_SUFFIX = re.compile(r'\.(?:png|jpe?g|webp|avif|bmp)$', re.I)


def allowed_host(host):
    return host in ('huggingface.co', 'hf.co') or host.endswith(('.hf.co', '.huggingface.co'))


def reference(value):
    """Return a model repo and optional revision, never a user-provided fetch URL."""
    value = value.strip()
    if re.fullmatch(PART + '/' + PART, value):
        return {'repo': value, 'revision': ''}
    parsed = urlsplit(value)
    if parsed.hostname not in ('huggingface.co', 'www.huggingface.co', 'hf.co'):
        return None
    pieces = parsed.path.strip('/').split('/')
    if parsed.scheme != 'https' or pieces[0] in ('datasets','spaces','api','settings') or not re.fullmatch(PART, pieces[0]):
        raise civitai.GalleryError('Hugging FaceのモデルURLを指定してください。')
    length = 2 if len(pieces)>1 and pieces[1] not in ('blob','resolve','tree') else 1
    repo = '/'.join(pieces[:length])
    if not all(re.fullmatch(PART,p) and p not in ('.','..') for p in pieces[:length]):
        raise civitai.GalleryError('Hugging FaceのモデルURLを指定してください。')
    tail = pieces[length:]
    if tail and (tail[0] not in ('blob','resolve','tree') or len(tail)<2 or not tail[1]):
        raise civitai.GalleryError('Hugging FaceのモデルURLを指定してください。')
    return {'repo':repo, 'revision':unquote(tail[1]) if tail else ''}


class CardImages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == 'img' and dict(attrs).get('src'):
            self.images.append(dict(attrs)['src'])


def card_images(text, info):
    widget = (info.get('cardData') or {}).get('widget') or []
    if isinstance(widget, dict):
        widget = [widget]
    for entry in widget:
        if isinstance(entry, dict) and isinstance(entry.get('output'), dict):
            yield entry['output'].get('url')
    parser = CardImages()
    parser.feed(text)
    yield from parser.images
    yield from re.findall(r'!\[[^\]]*\]\(\s*<?([^\s)>]+)>?', text)
    refs = dict(re.findall(r'^\s*\[([^\]]+)\]:\s*<?([^\s>]+)',text,re.M))
    for label, key in re.findall(r'!\[([^\]]*)\]\[([^\]]*)\]',text):
        yield refs.get(key or label)
    for file in info.get('siblings') or []:
        path = file.get('rfilename', '')
        parts = PurePosixPath(path).parts
        if len(parts) == 1 or any(p.lower() in ('samples','examples','previews','images','assets') for p in parts[:-1]):
            yield path


def fetch(client, ref, folder, old, limit, quality):
    repo, revision = ref['repo'], ref['revision']
    route = '/api/models/' + repo + ('/revision/' + quote(revision,safe='') if revision else '')
    response = client.get(HUB + route, follow_redirects=True)
    if response.status_code in (401,403,404):
        raise civitai.GalleryError('公開モデルを確認できません。Hugging FaceのURLを確認してください。', response.status_code)
    response.raise_for_status()
    info = response.json()
    commit = info.get('sha')
    if not isinstance(commit,str) or not re.fullmatch(r'[0-9a-fA-F]{40,64}',commit):
        raise civitai.GalleryError('Hugging Faceのモデル情報を取得できませんでした。',502)
    base = f'{HUB}/{repo}/resolve/{commit}/'
    readme = client.get(base+'README.md', follow_redirects=True)
    if readme.status_code != 404:
        readme.raise_for_status()
    text = readme.text if readme.is_success else ''
    body = re.sub(r'^---\s*\n.*?\n---(?:\n|$)', '', text.replace('\r\n','\n'), count=1, flags=re.S)
    rows, seen, skipped = [], set(), 0
    previous = {r['key']:r for r in old}
    for src in card_images(body,info):
        if not isinstance(src,str) or not src.strip():
            continue
        parsed = urlsplit(urljoin(base,unescape(src)))
        path = parsed.path.replace('/blob/','/resolve/',1)
        if parsed.hostname in ('hf.co','huggingface.co','www.huggingface.co'):
            branch = f'/{repo}/resolve/{quote(revision or "main",safe="")}/'
            if path.startswith(branch):
                path = f'/{repo}/resolve/{commit}/' + path[len(branch):]
        if not allowed_host(parsed.hostname or '') or not (IMAGE_SUFFIX.search(path) or path.startswith('/front/thumbnails/') or '/user-attachments/assets/' in path):
            continue
        if re.search(r'(?:^|[/_.-])(?:badge|logo|icon)(?:[/_.-]|$)',path,re.I):
            continue
        url = urlunsplit((parsed.scheme,parsed.netloc,path,parsed.query,''))
        key = hashlib.sha256(url.encode()).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        file = asset(folder,key)
        if not file.is_file():
            try:
                content = civitai.fetch_image(client,url,quality,allowed_host)
            except (httpx.HTTPError, civitai.GalleryError, ValueError, OSError, Image.DecompressionBombError):
                skipped += 1
                continue
            atomic_write(file,content)
        rows.append(previous.get(key) or {'key':key,'meta':{}})
        if len(rows) >= limit:
            break
    remote = {'provider':'hf','hf':ref,'name':info.get('id') or repo,'version':revision or commit[:8],
              'url':f'{HUB}/{repo}' + ('/tree/'+quote(revision,safe='') if revision else ''),
              'base':(info.get('cardData') or {}).get('base_model'), 'modelDescription':body.strip()}
    if isinstance(remote['base'],list):
        remote['base'] = ', '.join(str(v) for v in remote['base'])
    return remote, rows, skipped
