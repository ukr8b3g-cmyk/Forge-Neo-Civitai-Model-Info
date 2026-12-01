import io
import tempfile
import unittest
from pathlib import Path

import httpx
from PIL import Image

from model_gallery import civitai, huggingface
from model_gallery.storage import asset, read_state, write_state


class GalleryTests(unittest.TestCase):
    def image(self, fmt):
        output = io.BytesIO()
        Image.new('RGB', (16, 12), 'gold').save(output, fmt)
        return output.getvalue()

    def test_matching_and_conversion(self):
        for fmt in ('PNG', 'JPEG', 'WEBP'):
            with self.subTest(fmt=fmt), tempfile.TemporaryDirectory() as tmp:
                raw = self.image(fmt)
                calls = []
                def server(req):
                    calls.append(req)
                    if req.url.host == 'image.civitai.com':
                        self.assertNotIn('authorization', req.headers)
                        return httpx.Response(200, content=raw)
                    self.assertEqual(req.headers['authorization'], 'Bearer fixture')
                    self.assertEqual(req.url.params['withMeta'], 'true')
                    return httpx.Response(200, json={'items':[{'id':3,'meta':{'prompt':'gold'}}]})
                version = {'images':[{'type':'video'}, {'id':3,'url':'https://image.civitai.com/demo'}]*2}
                with httpx.Client(transport=httpx.MockTransport(server)) as client:
                    rows, skipped = civitai.collect(client, version, 'fixture', Path(tmp), [], 20, 80)
                    self.assertEqual((len(rows), skipped, rows[0]['meta']['prompt']), (1,0,'gold'))
                    file = asset(Path(tmp), rows[0]['key'])
                    with Image.open(file) as im:
                        self.assertEqual(im.format, 'WEBP')
                    if fmt == 'WEBP':
                        self.assertEqual(file.read_bytes(), raw)
                    self.assertEqual(civitai.collect(client,version,'fixture',Path(tmp),rows,20,80)[0], rows)
                    self.assertEqual(len(calls), 2)

    def test_model_link(self):
        self.assertEqual(civitai.version_id('https://civitai.com/models/1/test?modelVersionId=8'), 8)
        self.assertEqual(civitai.version_id('8'), 8)
        for value in ('https://civitai.com/models/8', 'https://example.org/models/1?modelVersionId=8'):
            with self.assertRaises(civitai.GalleryError):
                civitai.version_id(value)

    def test_hub_model_sources(self):
        self.assertEqual(huggingface.reference('owner/model'),{'repo':'owner/model','revision':''})
        self.assertEqual(huggingface.reference('https://huggingface.co/owner/model/blob/refs%2Fpr%2F1/weight.safetensors'),
                         {'repo':'owner/model','revision':'refs/pr/1'})
        self.assertIsNone(huggingface.reference('https://civitai.com/models/2?modelVersionId=5'))
        with self.assertRaises(civitai.GalleryError):
            huggingface.reference('https://huggingface.co/spaces/test/app')

    def test_hub_card_deduplicates_repo_images_and_handles_empty(self):
        for empty in [False, True]:
            with self.subTest(empty=empty), tempfile.TemporaryDirectory() as tmp:
                image_requests = []
                def server(req):
                    self.assertEqual(req.url.host,'huggingface.co')
                    self.assertNotIn('authorization', req.headers)
                    if req.url.path.startswith('/api/models/'):
                        files=[] if empty else [{'rfilename':'sample.png'},{'rfilename':'weights.safetensors'}]
                        return httpx.Response(200,json={'id':'owner/model','sha':'a'*40,'siblings':files})
                    if req.url.path.endswith('README.md'):
                        text='Public model' if empty else '![](https://huggingface.co/owner/model/blob/main/sample.png)'
                        return httpx.Response(200,text=text)
                    self.assertTrue(req.url.path.endswith('/sample.png'))
                    image_requests.append(req.url)
                    return httpx.Response(200,content=self.image('PNG'))
                with httpx.Client(transport=httpx.MockTransport(server)) as client:
                    remote, rows, skipped=huggingface.fetch(client,huggingface.reference('owner/model'),Path(tmp),[],20,80)
                    self.assertEqual(remote['provider'],'hf')
                    self.assertEqual((len(rows),len(image_requests),skipped),(0,0,0) if empty else (1,1,0))

    def test_cdn_redirect_and_separate_image_metadata(self):
        raw = self.image('JPEG')
        def server(req):
            if req.url.host == 'image.civitai.com':
                return httpx.Response(301, headers={'Location':'https://blobs-b2.civitai.com/file/sample'})
            if req.url.host == 'blobs-b2.civitai.com':
                self.assertNotIn('authorization',req.headers)
                return httpx.Response(200, content=raw)
            self.assertEqual(req.url.params['imageId'],'123')
            return httpx.Response(200,json={'items':[{'id':123,'meta':{'seed':7}}]})
        with tempfile.TemporaryDirectory() as tmp, httpx.Client(transport=httpx.MockTransport(server)) as client:
            rows, _ = civitai.collect(client,{'images':[{'url':'https://image.civitai.com/example/123.jpeg'}]},
                                       'fixture',Path(tmp),[],20,80)
            self.assertEqual(rows[0]['meta']['seed'],7)

    def test_state_is_bound_to_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            state = {'signature':[10, 20], 'images':[]}
            write_state(folder,state)
            self.assertEqual(read_state(folder,[10,20]),state)
            self.assertEqual(read_state(folder,[10,21]),{})

    def test_transient_failure_and_public_empty(self):
        with tempfile.TemporaryDirectory() as tmp, httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(503))) as client:
            with self.assertRaises(civitai.GalleryError):
                civitai.collect(client,{'images':[{'url':'https://image.civitai.com/unavailable'}]},'',Path(tmp),[],20,80)
            self.assertEqual(civitai.collect(client,{'images':[]},'',Path(tmp),[],20,80),([],0))
