import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from model_gallery import browser_assets, civitai
from model_gallery.browser_downloads import DownloadManager
from model_gallery.storage import cover_path


class DownloadAssetsTests(unittest.TestCase):
    def test_transfer_and_retry_save_only_selected_version_sidecars(self):
        data = b'test weights'
        digest = hashlib.sha256(data).hexdigest()
        item = dict(id='8', name='sample.safetensors', size=len(data), sha256=digest,
                    url='https://civitai.com/api/download/models/3')
        version = dict(id='3', name='selected', files=[item], image='https://image.civitai.com/selected',
                       triggers=['word'], example={'prompt': 'example'})
        model = dict(source='civitai', id='1', name='Model', type='LORA', description='notes',
                     versions=[dict(id='2', image='wrong', files=[]), version])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'weights'
            folder.mkdir()
            target = folder / item['name']
            def detail(source, mid, token, vid):
                self.assertEqual((source, mid, vid), ('civitai', '1', '3'))
                return model
            manager = DownloadManager(root / 'db', lambda: {'LORA': [folder]}, lambda: '', detail)
            def transfer(job, selected, handle):
                handle.write(data)
                job['received'] = len(data)
                return digest
            def run():
                job = manager.enqueue('civitai','1','3','8',str(folder))
                worker = manager.worker
                if worker:
                    worker.join(5)
                result = manager.jobs(False)['items'][0]
                self.assertEqual(result['id'], job['id'])
                self.assertEqual(result['status'], 'completed', result.get('error'))
                return result['assetWarnings']
            with patch.object(manager,'stream_file',side_effect=transfer) as stream:
                with patch.object(browser_assets,'fetch_preview',side_effect=civitai.GalleryError('offline')):
                    self.assertEqual(run(), ['image'])
                self.assertEqual(target.read_bytes(), data)
                info = browser_assets.read_info(target)
                self.assertEqual(info['sha256'], digest)
                self.assertEqual(info['remote']['triggers'], ['word'])
                self.assertEqual(info['remote']['id'], '3')
                self.assertEqual(info['example']['prompt'], 'example')
                with patch.object(browser_assets,'fetch_preview',return_value=b'cover') as image:
                    self.assertEqual(run(), [])
                    image.assert_called_once_with(version['image'], 1280)
                    self.assertEqual(cover_path(target).read_bytes(), b'cover')
                    cover_path(target).write_bytes(b'my cover')
                    target.with_suffix('.metadata.json').write_text('{"notes":"my notes"}')
                    self.assertEqual(run(), ['metadata'])
                    self.assertEqual(cover_path(target).read_bytes(), b'my cover')
                    self.assertEqual(target.with_suffix('.metadata.json').read_text(), '{"notes":"my notes"}')
                stream.assert_called_once()
