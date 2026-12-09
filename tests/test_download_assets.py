import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from model_gallery import browser_assets, civitai
from model_gallery.browser_downloads import DownloadManager
from model_gallery.storage import (ExampleFiles, asset, cover_path, examples_path, gallery_state, prepare_examples,
                                   put_example, share_example_data, signature, write_state)


class DownloadAssetsTests(unittest.TestCase):
    def test_equal_size_alone_never_merges_images_and_link_failure_preserves_both(self):
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory) / 'sample.safetensors'
            cover = cover_path(model)
            cover.write_bytes(b'first')
            folder = ExampleFiles(model)
            rows = [{'key': char * 64} for char in 'ab']
            untouched = model.with_name('sample_0.webp')
            untouched.write_bytes(b'user image')
            for row, data in zip(rows, [b'other', b'first']):
                put_example(folder, row['key'], data)
            images = [asset(folder, row['key']) for row in rows]
            self.assertEqual(untouched.read_bytes(), b'user image')
            self.assertEqual([p.name for p in images], ['sample_1.webp', 'sample_2.webp'])
            with patch('os.link', side_effect=OSError):
                share_example_data(model, folder, rows)
            self.assertEqual([p.read_bytes() for p in images], [b'other', b'first'])
            share_example_data(model, folder, rows)
            self.assertFalse(cover.samefile(images[0]))
            self.assertTrue(cover.samefile(images[1]))

    def test_existing_native_cover_is_the_only_cover(self):
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory) / 'checkpoint.safetensors'
            weights = b'checkpoint weights'
            model.write_bytes(weights)
            cover = model.with_suffix('.png')
            cover.write_bytes(b'existing cover')
            with patch.object(browser_assets, 'fetch_preview') as fetch:
                warnings = browser_assets.save(model, {'id': '1', 'source': 'civitai'},
                                              {'id': '2', 'image': 'https://image.civitai.com/cover'},
                                              {'id': '3'}, hashlib.sha256(weights).hexdigest(), lambda: True)
            self.assertEqual(warnings, [])
            fetch.assert_not_called()
            self.assertEqual(cover.read_bytes(), b'existing cover')
            self.assertFalse(cover_path(model).exists())

    def test_examples_and_version_can_be_read_after_copy_without_old_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'sample.safetensors'
            weights = b'test weights'
            target.write_bytes(weights)
            sha = hashlib.sha256(weights).hexdigest()
            urls = ['https://image.civitai.com/one', 'https://image.civitai.com/two', 'https://image.civitai.com/three']
            version = dict(id='3', image=urls[0], previews=[{'url': url, 'example': {'prompt': url}} for url in urls])
            model = dict(id='1', source='civitai')
            with patch.object(browser_assets, 'fetch_preview', side_effect=[b'cover', b'another']) as fetch:
                self.assertEqual(browser_assets.save(target, model, version, {'id': '4'}, sha, lambda: True, 2), [])
                self.assertEqual([call.args[0] for call in fetch.call_args_list], urls[:2])
            folder, state = gallery_state(target, root / 'unused-cache', signature(target))
            first_example = asset(folder, hashlib.sha256(urls[0].encode()).hexdigest())
            self.assertEqual(first_example.name, 'sample_0.webp')
            self.assertFalse(any(path.is_dir() for path in root.iterdir()))
            self.assertTrue(cover_path(target).samefile(first_example))
            destination = root / 'copied'
            destination.mkdir()
            copied = destination / target.name
            for file in (target, cover_path(target), target.with_suffix('.metadata.json')):
                shutil.copy2(file, destination / file.name)
            shutil.copy2(examples_path(target), examples_path(copied))
            for row in state['images']:
                source = asset(folder, row['key'])
                shutil.copy2(source, destination / source.name)
            os.utime(copied, (10, 10))
            legacy = root / 'unused-cache'
            folder, state = gallery_state(copied, legacy, signature(copied))
            self.assertEqual([row['example']['prompt'] for row in state['images']], urls[:2])
            self.assertEqual([asset(folder, row['key']).read_bytes() for row in state['images']], [b'cover', b'another'])
            self.assertEqual(browser_assets.read_info(copied)['remote']['id'], '3')
            copied.write_bytes(b'bad content!')
            self.assertEqual(copied.stat().st_size, len(weights))
            self.assertEqual(gallery_state(copied, legacy, signature(copied))[1], {})
            self.assertEqual(browser_assets.read_info(copied), {})

    def test_existing_gallery_is_copied_to_model_folder_without_removing_legacy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = root / 'sample.safetensors'
            model.write_bytes(b'test')
            legacy = root / 'old-cache'
            key = 'a' * 64
            stamp = signature(model)
            write_state(legacy, {'signature': stamp, 'images': [{'key': key, 'meta': {'prompt': 'kept'}}]})
            asset(legacy, key).write_bytes(b'preserved')
            self.assertEqual(gallery_state(model, legacy, stamp)[0], legacy)
            folder, state = prepare_examples(model, legacy, stamp)
            self.assertTrue(examples_path(model).is_file())
            self.assertEqual(state['images'][0]['meta']['prompt'], 'kept')
            self.assertEqual(asset(folder, key).read_bytes(), asset(legacy, key).read_bytes())
            self.assertTrue(asset(folder, key).samefile(asset(legacy, key)))
            reopened, _ = gallery_state(model, legacy, stamp)
            self.assertEqual(asset(reopened, key), asset(folder, key))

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
