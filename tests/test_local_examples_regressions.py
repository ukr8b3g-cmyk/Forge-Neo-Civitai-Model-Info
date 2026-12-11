import hashlib
import json
import os
import runpy
import sys
import tempfile
import unittest
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI

from model_gallery import browser_assets, browser_providers, civitai, storage


class LocalExamplesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.model = self.root / 'fixture.safetensors'
        self.model.write_bytes(b'fixture')
        self.legacy = self.root / 'legacy'
        self.sha = hashlib.sha256(b'fixture').hexdigest()
        self.image = 'https://image.civitai.com/asset/cover.webp'
        self.red = 'https://civitai.red/models/4?modelVersionId=8'
        self.folder = storage.ExampleFiles(self.model)
        self.item = {'name': 'fixture', 'filename': str(self.model)}
        self.page = SimpleNamespace(name='lora', title='LoRA', items={'fixture': self.item})
        forge = SimpleNamespace(hashes=Mock(), script_callbacks=Mock(),
                                shared=SimpleNamespace(opts=SimpleNamespace(fmg_limit=20)),
                                ui_extra_networks=SimpleNamespace(extra_pages=[self.page]))
        self.modules = {'gradio': SimpleNamespace(), 'modules': forge, 'modules.options': SimpleNamespace(OptionHTML=None),
                   'modules.paths_internal': SimpleNamespace(data_path=str(self.root), models_path=str(self.root))}
        script = Path(__file__).resolve().parents[1] / 'scripts' / 'forge_neo_model_gallery.py'
        with patch.dict(sys.modules, self.modules), patch.dict(os.environ, LOCALAPPDATA=str(self.root)):
            self.gallery = runpy.run_path(str(script))

    def card(self, version=''):
        return self.gallery['Sync'](name='fixture', page='lora', version=version)

    def write_examples(self, images, **values):
        state = dict(signature=storage.signature(self.model), sha256=self.sha, images=images, **values)
        for row in images:
            storage.put_example(self.folder, row['key'], b'test image')
        storage.write_examples(self.model, self.folder, state)

    def test_refresh_honors_red_from_input_and_saved_source(self):
        for typed in (self.red, self.red.replace('://', '://www.'), ''):
            with self.subTest(typed=typed):
                calls = []
                def api(request):
                    calls.append(request.url.host)
                    if request.url.host != 'civitai.red':
                        return httpx.Response(404)
                    if request.url.path.endswith('/model-versions/8'):
                        return httpx.Response(200, json={'id': 8, 'modelId': 4})
                    return httpx.Response(200, json={'description': 'Model notes'})
                saved = {'remote': {'provider': 'civitai', 'id': 8, 'url': self.red}}
                client = httpx.Client(transport=httpx.MockTransport(api))
                with patch.object(httpx, 'Client', return_value=client):
                    remote, *_ = self.gallery['fetch_civitai'](
                        self.card(typed), self.page, self.item, self.model, self.folder, saved if not typed else {},
                        20, 80,
                    )
                self.assertEqual(remote['url'], self.red)
                self.assertEqual(calls, ['civitai.red', 'civitai.red'])

    def test_refresh_reuses_downloaded_examples_and_keeps_manual_images(self):
        old_key = hashlib.sha256(self.image.encode()).hexdigest()
        manual_key = 'b' * 64
        self.write_examples([{'key': old_key, 'example': {'prompt': 'stored prompt'}},
                             {'key': manual_key, 'local': True}],
                            remote={'provider': 'civitai', 'id': 8}, downloadedExamples=True)
        version = {'id': 8, 'modelId': 4, 'model': {'description': ''},
                   'images': [{'id': 39, 'url': self.image}]}
        with patch.object(civitai, 'request_json', side_effect=[version, {'items': []}]), \
             patch.object(civitai, 'fetch_image', return_value=b'test image') as fetch, \
             patch.dict(self.gallery['sync_card'].__globals__, native_cover=lambda *args: True):
            detail = self.gallery['sync_card'](self.card(), self.page, self.item, self.model, self.legacy)
        self.assertEqual([row['key'] for row in detail['images']], [old_key, manual_key])
        self.assertEqual(detail['images'][0]['example']['prompt'], 'stored prompt')
        self.assertEqual(len(list(self.root.glob('fixture_*.webp'))), 2)
        fetch.assert_not_called()

    def test_existing_duplicate_is_retired_without_replacing_the_cover(self):
        url_key = hashlib.sha256(self.image.encode()).hexdigest()
        id_key = hashlib.sha256(b'39').hexdigest()
        cover = storage.cover_path(self.model)
        cover.write_bytes(b'test image')
        self.write_examples([{'key': url_key}, {'key': id_key}], cover=url_key,
                            cover_stamp=storage.signature(cover), remote={'provider': 'civitai', 'id': 8})
        version = {'id': 8, 'modelId': 4, 'model': {'description': ''},
                   'images': [{'id': 39, 'url': self.image, 'meta': {'seed': 7}}]}
        with patch.object(civitai, 'request_json', return_value=version), \
             patch.object(civitai, 'fetch_image') as fetch, \
             patch.dict(self.gallery['sync_card'].__globals__, native_cover=lambda *args: True):
            detail = self.gallery['sync_card'](self.card(), self.page, self.item, self.model, self.legacy)
        self.assertEqual(detail['cover'], url_key)
        self.assertEqual([row['key'] for row in detail['images']], [url_key])
        self.assertEqual(cover.read_bytes(), b'test image')
        self.assertFalse(storage.asset(self.folder, id_key).exists())
        fetch.assert_not_called()

    def test_existing_index_without_url_can_use_the_matching_portable_info(self):
        self.write_examples([], remote={'provider': 'civitai', 'id': 8})
        size, modified = storage.signature(self.model)
        self.model.with_suffix('.metadata.json').write_text(json.dumps({
            'schema': 'forge-model-browser/1', 'size': size, 'mtimeNs': modified, 'sha256': self.sha,
            'remote': {'provider': 'civitai', 'id': '8', 'url': self.red},
        }))
        version = {'id': 8, 'modelId': 4, 'model': {'description': ''}}
        with patch.object(civitai, 'request_json', return_value=version) as request:
            detail = self.gallery['sync_card'](self.card(), self.page, self.item, self.model, self.legacy)
        self.assertEqual(request.call_args.kwargs['site'], 'red')
        self.assertEqual(detail['remote']['url'], self.red)

    def test_download_uses_the_civitai_image_id(self):
        model = browser_providers._civ_model({'id': 4, 'modelVersions': [
            {'id': 8, '_detailLoaded': True, 'images': [{'id': 39, 'url': self.image}]},
        ]}, 'red')
        version = model['versions'][0]
        with patch.object(browser_assets, 'fetch_preview', return_value=b'test image'):
            self.assertEqual(browser_assets.save(self.model, model, version, {'id': '1'}, self.sha, lambda: True), [])
        _, state = storage.gallery_state(self.model, self.legacy, storage.signature(self.model))
        self.assertEqual(state['images'][0]['key'], hashlib.sha256(b'39').hexdigest())
        self.assertEqual(state['cover'], state['images'][0]['key'])

    async def test_grid_reuses_detail_verification_without_a_weight_read(self):
        self.write_examples([{'key': 'a' * 64}])
        os.utime(self.model, (10, 10))
        app = FastAPI()
        with patch.dict(sys.modules, self.modules):
            self.gallery['routes'](SimpleNamespace(blocked_paths=[]), app)
        card = {'page': 'lora', 'name': 'fixture'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://localhost',
                                     headers={'X-Forge-Model-Gallery': '1'}) as client:
            index = storage.examples_path(self.model)
            original_index = index.read_bytes()
            open_path = Path.open
            weight_reads = []

            def observe_open(path, *args, **kwargs):
                if path == self.model:
                    weight_reads.append(path)
                return open_path(path, *args, **kwargs)

            with patch.dict(os.environ, LOCALAPPDATA=str(self.root)), patch.object(Path, 'open', observe_open):
                async def count():
                    response = await client.post('/forge-model-gallery/summaries', json=[card])
                    return response.json()[0]['count']

                proof_folder = self.root / 'Forge-Neo-Model-Gallery' / 'verified-models-v1'
                with patch.object(storage, '_MODEL_HASHES', OrderedDict()):
                    self.assertEqual(await count(), 0)
                    self.assertFalse(proof_folder.exists())
                    self.assertEqual(weight_reads, [])
                    detail = await client.get('/forge-model-gallery/detail', params=card)
                    self.assertEqual(len(detail.json()['images']), 1)
                    self.assertEqual(await count(), 1)
                    self.assertEqual(weight_reads, [self.model])
                proofs = list(proof_folder.iterdir())
                self.assertEqual(len(proofs), 1)
                original_proof = proofs[0].read_bytes()
                self.assertEqual(index.read_bytes(), original_index)
                with patch.object(storage, '_MODEL_HASHES', OrderedDict()):
                    self.assertEqual(await count(), 1)
                    self.assertEqual(weight_reads, [self.model])
                replacement = self.model.with_name('replacement.safetensors')
                replacement.write_bytes(b'replace')  # Same size and mtime, different file and bytes.
                os.utime(replacement, (10, 10))
                replacement.replace(self.model)
                with patch.object(storage, '_MODEL_HASHES', OrderedDict()):
                    self.assertEqual(await count(), 0)
                    self.assertEqual(weight_reads, [self.model])
                    detail = await client.get('/forge-model-gallery/detail', params=card)
                    self.assertEqual(detail.json()['images'], [])
                    self.assertEqual(weight_reads, [self.model, self.model])
                self.assertEqual(index.read_bytes(), original_index)
                self.assertEqual(proofs[0].read_bytes(), original_proof)
                with patch.object(storage, '_MODEL_HASHES', OrderedDict()):
                    self.assertEqual(await count(), 0)
                    self.assertEqual(weight_reads, [self.model, self.model])
