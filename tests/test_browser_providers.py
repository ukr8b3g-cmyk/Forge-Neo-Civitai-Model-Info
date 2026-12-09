import unittest
from unittest.mock import patch

import httpx

from model_gallery import browser_catalogs as catalogs, browser_providers as providers


class BrowserProviderTests(unittest.TestCase):
    def client(self, fn):
        return patch.object(providers, '_client', side_effect=lambda: httpx.Client(transport=httpx.MockTransport(fn)))

    def test_only_selectable_weights_are_listed(self):
        specs = [('model.safetensors', 'Model'), ('vae.sft', 'VAE'), ('metadata.json', 'Config'),
                 ('training.bin', 'Training Data'), ('aux.pt', 'Model'), ('../weights.pt', 'Model')]
        files = [{'id': i, 'name': name, 'type': kind, 'downloadUrl': 'https://civitai.com/api/download/models/1'}
                 for i, (name, kind) in enumerate(specs, start=1)]
        model = providers._civ_model({'id': 1, 'modelVersions': [{'id': 2, 'files': files}]})
        self.assertEqual([item['name'] for item in model['versions'][0]['files']], ['model.safetensors', 'vae.sft'])
        files = [{'rfilename': path} for path in ['network/weights.param', 'config.json', 'aux.sft', '../weights.pt']]
        model = providers._hf_model({'id': 'owner/repo', 'sha': 'c' * 40, 'siblings': files})
        self.assertEqual([item['id'] for item in model['versions'][0]['files']], ['network/weights.param'])

    def test_civitai_filters_continue_past_empty_page_and_select_matching_version(self):
        calls = []
        def serve(request):
            params = request.url.params
            self.assertEqual(params.get_list('baseModels'), ['A', 'B'])
            self.assertEqual(params.get_list('fileFormats'), ['GGUF', 'GGUF'])
            self.assertEqual(params['tag'], 'character')
            self.assertEqual(request.headers['authorization'], 'Bearer test')
            calls.append(params.get('cursor'))
            model = {'id': 4, 'name': 'sample', 'tags': ['character'], 'modelVersions': [
                {'id': 5, 'baseModel': 'A', 'files': []},
                {'id': 6, 'baseModel': 'B', 'files': [{'id': 1, 'type': 'Model', 'name': 'sample.gguf',
                 'metadata': {'format': 'GGUF'}, 'downloadUrl': 'https://civitai.com/api/download/models/6'}]}]}
            if params.get('cursor'):
                model['tags'].append('blue')
            return httpx.Response(200, json={'items': [model], 'metadata': {} if params.get('cursor') else {'nextCursor': 'second'}})
        with self.client(serve):
            result = providers.search('civitai', {'types': ['LORA'], 'bases': ['A', 'B'], 'category': 'Character',
                                      'tags': ['blue'], 'formats': ['GGUF']}, token='test')
        self.assertEqual(calls, [None, 'second'])
        self.assertIsNone(result['next'])
        self.assertEqual(result['items'][0]['preferredVersion'], '6')

    def test_hf_url_and_repo_name_use_exact_repo_and_pinned_file(self):
        def serve(request):
            self.assertNotIn('authorization', request.headers)
            if request.url.host == 'cdn-thumbnails.huggingface.co':
                return httpx.Response(404)
            if '/raw/' in request.url.path:
                return httpx.Response(200, text='---\nlicense: abc\n---\nExample')
            self.assertEqual(request.url.path, '/api/models/owner/repo')
            return httpx.Response(200, json={'id': 'owner/repo', 'sha': 'a' * 40, 'siblings': [
                {'rfilename': 'sub/weight.safetensors', 'size': 10, 'blobId': 'b' * 40},
                {'rfilename': 'README.md'}]})
        for query in ['https://huggingface.co/owner/repo', 'owner/repo']:
            with self.subTest(query=query), self.client(serve):
                model = providers.search('hf', {'q': query}, token='civitai-only')['items'][0]
                self.assertEqual(model['preferredVersion'], 'a' * 40)
                self.assertEqual(model['description'], 'Example')
                file = model['versions'][0]['files'][0]
                self.assertEqual(file['gitBlobId'], 'b' * 40)
                self.assertEqual(file['id'], 'sub/weight.safetensors')
                self.assertEqual(file['url'], f'https://huggingface.co/owner/repo/resolve/{"a"*40}/sub/weight.safetensors')

    def test_hf_cover_skips_missing_files_and_verifies_remote_examples(self):
        data = {'id': 'owner/repo', 'sha': 'a' * 40, 'siblings': [{'rfilename': 'README.md'}]}
        body = '![](./missing.png)\n![](https://huggingface.co/datasets/a/b/resolve/main/example.png)'
        for available in ('example', 'social', 'neither'):
            with self.subTest(available=available):
                urls = []
                def serve(request):
                    url = str(request.url)
                    urls.append(url)
                    if (available == 'social' and 'social-thumbnails/' in url) or (available == 'example' and '/example.png' in url):
                        return httpx.Response(206, content=b'\x89PNG\r\n\x1a\n' + b'\0' * 32)
                    return httpx.Response(404)
                with httpx.Client(transport=httpx.MockTransport(serve)) as client:
                    model = providers._hf_model(data, body, client)
                self.assertFalse(any('missing.png' in url for url in urls))
                if available == 'example':
                    self.assertTrue(model['image'].endswith('/example.png'))
                elif available == 'social':
                    self.assertIn('/social-thumbnails/', model['image'])
                else:
                    self.assertEqual(model['image'], '')

    def test_pasted_version_url_and_details(self):
        def serve(request):
            version = {'id': 13, 'name': 'v2'}
            model = {'id': 3, 'modelVersions': [{'id': 11, 'name': 'v1'}, version]}
            if request.url.path.endswith('/models'):
                self.assertEqual(request.url.params['ids'], '3')
                self.assertNotIn('query', request.url.params)
                return httpx.Response(200, json={'items': [model]})
            if request.url.path.endswith('/models/3'):
                return httpx.Response(200, json=model)
            self.assertTrue(request.url.path.endswith('/model-versions/13'))
            return httpx.Response(200, json={**version, 'modelId': 3, 'trainedWords': ['trigger']})
        with self.client(serve):
            result = providers.search('civitai', {'q': 'https://civitai.red/models/3/slug?modelVersionId=13'})
            model = result['items'][0]
            selected = providers.detail('civitai', model['id'], version_id=model['preferredVersion'])['versions'][1]
            self.assertTrue(selected['detailLoaded'])
            self.assertEqual(selected['triggers'], ['trigger'])

    def test_civitai_search_uses_the_selected_site_and_defaults_to_red(self):
        for choice, host, nsfw in [('', 'civitai.red', 'true'), ('red', 'civitai.red', 'true'), ('com', 'civitai.com', None)]:
            with self.subTest(choice=choice):
                def serve(request):
                    self.assertEqual(request.url.host, host)
                    self.assertEqual(request.url.params.get('nsfw'), nsfw)
                    self.assertEqual(request.url.params.get('query'), 'example')
                    return httpx.Response(200, json={'items': []})
                with self.client(serve):
                    providers.search('civitai', {'q': 'example', 'site': choice, 'mature': 'exclude'})

    def test_archive_content_filter_is_sent_only_when_the_user_selects_it(self):
        for choice, rating in [('', None), ('include', 'all'), ('exclude', 'safe')]:
            with self.subTest(choice=choice):
                with patch.object(catalogs, 'archive_page', return_value={'data': {'results': []}}) as archive:
                    catalogs.search('archive', {'q': 'example', 'mature': choice}, None)
                    self.assertEqual(archive.call_args.args[1].get('rating'), rating)

    def test_red_url_uses_direct_model_lookup_even_from_the_com_catalog(self):
        def serve(request):
            self.assertEqual(request.url.host, 'civitai.red')
            self.assertEqual(request.url.path, '/api/v1/models/3')
            self.assertNotIn('nsfw', request.url.params)
            self.assertEqual(request.headers.get('authorization'), 'Bearer test')
            return httpx.Response(200, json={'id': 3, 'nsfw': True, 'modelVersions': [{'id': 13}]})
        query = {'q': 'https://civitai.red/models/3?modelVersionId=13', 'site': 'com'}
        with self.client(serve):
            item = providers.search('civitai', query, token='test')['items'][0]
            self.assertEqual((item['url'], item['preferredVersion']), ('https://civitai.red/models/3', '13'))

    def test_card_cover_follows_version_from_url_or_filter(self):
        latest = 'https://image.civitai.com/latest.jpg'
        earlier = 'https://image.civitai.com/earlier.jpg'
        versions = [{'id': 11, 'baseModel': 'A', 'images': [{'url': latest}]},
                    {'id': 12, 'baseModel': 'B', 'images': [{'url': earlier}]},
                    {'id': 13, 'baseModel': 'C', 'images': []}]
        model = {'id': 3, 'modelVersions': versions}
        def serve(request):
            return httpx.Response(200, json=model if request.url.path.endswith('/models/3') else {'items': [model]})
        for filters, expected in [({}, latest), ({'bases': ['B']}, earlier),
                                  ({'q': 'https://civitai.com/models/3?modelVersionId=12'}, earlier),
                                  ({'bases': ['C']}, '')]:
            with self.subTest(filters=filters), self.client(serve):
                self.assertEqual(providers.search('civitai', filters)['items'][0]['image'], expected)

    def test_date_filters_have_explicit_native_fallback(self):
        result = providers.search('civitai', {'from': '2026-01-02', 'bases': ['MOSS Image']})
        self.assertTrue(result['nativeOnly'])
        self.assertIn('publishedFrom=2026-01-02', result['nativeUrl'])
        self.assertIn('baseModels=MOSS+Image', result['nativeUrl'])

    def test_pt_or_other_uses_filename_across_pages_and_keeps_reported_format(self):
        def model(id, name, format):
            return {'id': id, 'modelVersions': [{'id': id, 'files': [{'id': id, 'type': 'Model',
                    'name': name, 'metadata': {'format': format}, 'downloadUrl': 'https://civitai.com/api/download/models/1'}]}]}

        def serve(request):
            self.assertNotIn('fileFormats', request.url.params)
            if 'cursor' not in request.url.params:
                return httpx.Response(200, json={'items': [model(1, 'first.gguf', 'GGUF')], 'metadata': {'nextCursor': '2'}})
            return httpx.Response(200, json={'items': [model(2, 'second.PT', 'PickleTensor'), model(3, 'third.sft', 'Other'),
                                                      model(4, 'fourth.pth', 'PickleTensor')]})

        with self.client(serve):
            page = providers.search('civitai', {'formats': ['Pt', 'Other']})
        self.assertEqual([m['id'] for m in page['items']], ['2', '3'])
        self.assertEqual(page['items'][0]['versions'][0]['files'][0]['format'], 'PickleTensor')
