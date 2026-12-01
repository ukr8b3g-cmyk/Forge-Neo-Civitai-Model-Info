import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI


class CredentialAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_gallery_key_respects_client_authentication_and_frozen_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            options = SimpleNamespace(freeze_settings=False)
            forge = SimpleNamespace(hashes=None, script_callbacks=Mock(), shared=SimpleNamespace(cmd_opts=options),
                                    ui_extra_networks=None)
            modules = {'gradio': SimpleNamespace(), 'modules': forge, 'modules.options': SimpleNamespace(OptionHTML=None),
                       'modules.paths_internal': SimpleNamespace(data_path=directory, models_path=directory)}
            script = Path(__file__).resolve().parents[1] / 'scripts' / 'forge_neo_model_gallery.py'
            with patch.dict(os.environ, LOCALAPPDATA=directory), patch.dict(sys.modules, modules):
                gallery = runpy.run_path(str(script))
                app = FastAPI()
                gallery['routes'](SimpleNamespace(blocked_paths=[]), app)

                endpoint = '/forge-model-gallery/credential'
                def client(address):
                    transport = httpx.ASGITransport(app=app, client=(address, 1234))
                    return httpx.AsyncClient(transport=transport, base_url='http://' + address,
                                             headers={'X-Forge-Model-Gallery': '1'})

                async with client('127.0.0.1') as local, client('192.0.2.1') as remote:
                    preferences = '/forge-model-gallery/browser/preferences'
                    filters = {'q': 'a search term longer than sixteen characters', 'types': ['LORA']}
                    self.assertEqual((await local.post(preferences, json={'civitai': {'filters': filters}})).status_code, 200)
                    too_many = {str(i): 'x' for i in range(17)}
                    self.assertEqual((await local.post(preferences, json={'civitai': {'filters': too_many}})).status_code, 422)
                    self.assertEqual((await local.get(endpoint)).json(), {'configured': False, 'canEdit': True})
                    self.assertEqual((await local.post(endpoint, json={'value': 'fixture'})).status_code, 200)
                    self.assertEqual((await remote.get(endpoint)).json(), {'configured': True, 'canEdit': False})
                    for value in ('replacement', ''):
                        self.assertEqual((await remote.post(endpoint, json={'value': value})).status_code, 403)
                    self.assertEqual(gallery['token'](), 'fixture')

                    app.auth, app.tokens, app.cookie_id = {'user': 'fixture'}, {'session': 'user'}, 'test'
                    self.assertEqual((await remote.get(endpoint)).status_code, 401)
                    remote.cookies.set('access-token', 'session')
                    self.assertEqual((await remote.get(endpoint)).status_code, 401)
                    remote.cookies.set('access-token-test', 'session')
                    self.assertTrue((await remote.get(endpoint)).json()['canEdit'])
                    self.assertEqual((await remote.post(endpoint, json={'value': 'updated'})).status_code, 200)

                    options.freeze_settings = True
                    self.assertFalse((await remote.get(endpoint)).json()['canEdit'])
                    self.assertEqual((await remote.post(endpoint, json={'value': ''})).status_code, 403)
                    self.assertEqual(gallery['token'](), 'updated')
                    options.freeze_settings = False
                    self.assertEqual((await remote.post(endpoint, json={'value': ''})).status_code, 200)
                    self.assertFalse(gallery['token']())
                    del app.cookie_id
                    remote.cookies.clear()
                    self.assertEqual((await remote.get(endpoint)).status_code, 401)
                    remote.cookies.set('access-token-unsecure', 'session')
                    self.assertEqual((await remote.get(endpoint)).status_code, 200)
