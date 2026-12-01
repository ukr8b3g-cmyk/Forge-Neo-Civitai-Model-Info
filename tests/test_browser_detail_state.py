import json
import tempfile
import unittest

from model_gallery.browser_downloads import DownloadManager
from model_gallery.civitai import example_recipe


class BrowserDetailStateTests(unittest.TestCase):
    def test_separate_mark_edits_preserve_each_other(self):
        with tempfile.TemporaryDirectory() as root:
            first = DownloadManager(root, None, None, None)
            second = DownloadManager(root, None, None, None)
            first.save_mark('civitai', 'sample', True, None)
            self.assertEqual(second.save_mark('civitai', 'sample', None, 'red'),
                             {'favorite': True, 'color': 'red'})
            self.assertEqual(first.save_mark('civitai', 'sample', False, None),
                             {'favorite': False, 'color': 'red'})
            second.save_mark('civitai', 'sample', None, '')
            self.assertEqual(first.marks(), [])

    def test_extract_prompts_by_conditioning_input(self):
        nodes = {
            '1': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'positive\ntext'}},
            '2': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'negative'}},
            '3': {'class_type': 'KSampler', 'inputs': {'positive': ['1', 0], 'negative': ['2', 0]}},
        }
        for graph in (nodes, json.dumps({'prompt': nodes})):
            with self.subTest(graph=type(graph).__name__):
                result = example_recipe({'meta': {'prompt': graph}})
                self.assertEqual(result, {'prompt': 'positive\ntext', 'negativePrompt': 'negative'})
        metadata = {'prompt': 'authored', 'comfy': json.dumps(nodes)}
        self.assertEqual(example_recipe({'meta': metadata}), {'prompt': 'authored', 'negativePrompt': 'negative'})
        self.assertNotIn('prompt', example_recipe({'meta': {'comfy': '{"incomplete', 'engine': 'ComfyUI'}}))
