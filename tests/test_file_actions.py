import errno
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from model_gallery import file_actions as actions
from model_gallery.storage import (ExampleFiles, asset, examples_path, gallery_state, identity,
                                   put_example, read_state, signature, write_examples, write_state)


class FileActionsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        root = self.base / 'models'
        self.roots = [root]
        self.dest = root / 'target'
        self.dest.mkdir(parents=True)
        self.model = root / 'my.v2.safetensors'
        self.model.write_bytes(b'weights')
        self.cover = root / 'my.v2.preview.webp'
        self.cover.write_bytes(b'cover')
        self.gallery = self.base / 'galleries' / identity(self.model)
        write_state(self.gallery, {'signature': signature(self.model), 'images': [{'key': 'example'}]})
        self.files, self.revision = actions.inspect_files(self.model, self.roots, ['webp'])

    def move(self, dest):
        actions.move(self.files, dest, self.roots, ['webp'], self.gallery)

    def test_registered_empty_folder_and_scope(self):
        self.assertEqual(actions.destinations(self.roots, self.model.parent), [str(self.dest)])
        with self.assertRaises(actions.FileActionError):
            self.move(self.base)
        with self.assertRaises(actions.FileActionError):
            self.move(self.model.parent)
        self.assertTrue(self.model.is_file())

    def test_sidecar_collision_and_shared_file(self):
        (self.dest / self.cover.name).write_text('keep')
        with self.assertRaises(actions.FileActionError):
            self.move(self.dest)
        self.assertEqual((self.dest / self.cover.name).read_text(), 'keep')
        self.model.with_suffix('.gguf').write_bytes(b'other')
        with self.assertRaises(actions.FileActionError):
            actions.inspect_files(self.model, self.roots, ['webp'])

    def test_move_failure_rolls_back_and_can_retry(self):
        original = actions.move_file
        def fail_model(src, dst):
            if src == self.model:
                raise PermissionError()
            original(src, dst)
        with patch.object(actions, 'move_file', side_effect=fail_model), self.assertRaises(PermissionError):
            self.move(self.dest)
        self.assertTrue(self.cover.exists())
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertTrue(self.gallery.is_dir())
        self.move(self.dest)
        new = self.dest / self.model.name
        self.assertEqual(new.read_bytes(), b'weights')
        self.assertEqual((self.dest / self.cover.name).read_bytes(), b'cover')
        self.assertEqual(read_state(self.gallery.parent / identity(new), signature(new))['images'], [{'key': 'example'}])
        self.assertFalse(self.model.exists())

    def test_cross_volume_copy_and_changed_files(self):
        self.model.with_suffix('.json').write_text('{}')
        files, revision = actions.inspect_files(self.model, self.roots, ['webp'])
        self.assertNotEqual(revision, self.revision)
        self.files = files
        rename = actions.rename_file
        def different_volumes(src, dst):
            if src.parent != dst.parent:
                raise OSError(errno.EXDEV, 'different volumes')
            rename(src, dst)
        with patch.object(actions, 'rename_file', side_effect=different_volumes):
            self.move(self.dest)
        self.assertEqual((self.dest / self.model.name).read_bytes(), b'weights')
        self.assertFalse(self.cover.exists())

    def test_move_carries_model_examples_and_rolls_back_on_failure(self):
        folder = ExampleFiles(self.model)
        key = 'b' * 64
        put_example(folder, key, b'sample')
        write_examples(self.model, folder, {'signature': signature(self.model), 'images': [{'key': key}]})
        self.files, _ = actions.inspect_files(self.model, self.roots, ['webp'])
        self.assertIn(asset(folder, key), self.files)
        new_model = self.dest / self.model.name
        original = actions.move_file
        def fail_model(src, dst):
            if src == self.model:
                raise PermissionError()
            original(src, dst)
        with patch.object(actions, 'move_file', side_effect=fail_model), self.assertRaises(PermissionError):
            self.move(self.dest)
        self.assertTrue(asset(folder, key).is_file())
        self.assertFalse(examples_path(new_model).exists())
        self.move(self.dest)
        new_folder, _ = gallery_state(new_model, self.dest / 'unused', signature(new_model))
        self.assertEqual(asset(new_folder, key).read_bytes(), b'sample')
        self.assertFalse(examples_path(self.model).exists())

    def test_unavailable_trash_preserves_source(self):
        import os
        if os.name != 'nt':
            self.skipTest('Windows Shell implementation')
        with patch.object(actions.subprocess, 'run', side_effect=OSError()), self.assertRaises(actions.FileActionError):
            actions.recycle(self.files)
        self.assertTrue(all(p.is_file() for p in self.files))
