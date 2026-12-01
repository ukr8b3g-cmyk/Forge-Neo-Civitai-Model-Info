import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from model_gallery.browser_downloads import DownloadManager


class BrowserLibraryLookupTests(unittest.TestCase):
    def test_listing_defers_weight_reads_and_reuses_the_detail_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            weights = root / 'weights'
            weights.mkdir()
            manager = DownloadManager(root / 'db', lambda: {'LORA': [weights]}, None, None)
            expected = b'model contents'
            other = b'other contents'
            path = weights / 'sample.safetensors'
            path.write_bytes(expected)
            def card(content, version_id):
                file = {'id': version_id, 'name': path.name, 'size': len(content),
                        'sha256': hashlib.sha256(content).hexdigest()}
                return {'id': version_id, 'type': 'LORA', 'versions': [{'id': version_id, 'files': [file]}]}
            opened = []
            original_open = Path.open
            def counted_open(candidate, *args, **kwargs):
                if candidate == path:
                    opened.append(candidate)
                return original_open(candidate, *args, **kwargs)
            with patch.object(Path, 'open', counted_open):
                cards = [card(expected, '1'), card(other, '2')]
                alias = card(expected, '3')
                alias['versions'][0]['files'][0]['name'] = 'renamed.safetensors'
                manager.decorate([*cards, alias])
                self.assertEqual([c['installState'] for c in cards], ['unknown', 'unknown'])
                self.assertEqual(alias['installState'], 'unknown')
                self.assertFalse(opened)
                manager.decorate(cards, deep=True)
                self.assertEqual(opened, [path])
                self.assertEqual([c['installed'] for c in cards], [True, False])
                cards = [card(expected, '1'), card(other, '2')]
                manager.decorate([*cards, alias])
                self.assertEqual([c['installState'] for c in cards], ['installed', 'not_installed'])
                self.assertEqual(alias['installState'], 'installed')
                self.assertEqual(opened, [path])

    def test_listing_batches_hash_queries_across_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = DownloadManager(root / 'db', lambda: {'LORA': [root]}, None, None)
            def file(index):
                return {'id': str(index), 'name': f'{index}.safetensors', 'size': 1,
                        'sha256': hashlib.sha256(str(index).encode()).hexdigest()}
            def connections(count):
                model = {'id': 'remote', 'type': 'LORA',
                         'versions': [{'id': '1', 'files': [file(i) for i in range(count)]}]}
                with patch('sqlite3.connect', wraps=sqlite3.connect) as counter:
                    manager.decorate([model])
                    return counter.call_count
            self.assertEqual(connections(1), connections(24))

    def test_locon_uses_lora_destinations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lora, checkpoint = root / 'lora', root / 'checkpoint'
            lora.mkdir()
            checkpoint.mkdir()
            manager = DownloadManager(root / 'db', lambda: {'LORA': [lora], 'Checkpoint': [checkpoint]}, None, None)
            destinations = manager.destinations('LoCon')
            self.assertEqual([r['label'] for r in destinations['items']], [str(lora)])
            self.assertEqual(destinations['preferred'], destinations['items'][0]['id'])

    def test_batch_keeps_provider_identity_and_checks_current_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = DownloadManager(root / 'db', lambda: {'LORA': [root]}, None, None)
            archives = root / 'archive.safetensors'
            civitai = root / 'current.safetensors'
            for source, model_id, path in [('archive', '42/9', archives), ('civitai', '42', civitai)]:
                path.write_bytes(source.encode())
                manager.record(source, {'id': model_id}, {'id': '9'}, {'id': '5'}, path,
                               hashlib.sha256(path.read_bytes()).hexdigest())
            keys = {'civitai': ['42', '43'], 'archive': ['42']}
            saved = manager.library_records(keys, [root])
            self.assertEqual(saved['archive', '42']['9', '5'][0], archives)
            self.assertEqual(saved['civitai', '42']['9', '5'][0], civitai)
            self.assertNotIn(('civitai', '43'), saved)
            archives.write_bytes(b'changed')
            civitai.unlink()
            self.assertFalse(manager.library_records(keys, [root]))
