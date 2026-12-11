import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
from paperbridge import config
from paperbridge.zotero_config import ZoteroConfigStore

def fake_protect(value,decrypt=False):
    return value[4:][::-1] if decrypt else 'enc:'+value[::-1]

class TestZoteroConfig(unittest.TestCase):
    def test_scan_review_model_defaults_and_save_preserve_key_and_other_settings(self):
        with tempfile.TemporaryDirectory() as temp,patch('paperbridge.config.protect',side_effect=fake_protect):
            store=ZoteroConfigStore(Path(temp)/'settings.json')
            self.assertEqual(store.public()['scan_ocr_model'],'auto')
            store.save({'model':'translation-model','api_key':'test-key','scan_ocr_model':'custom-vision'})
            store.save({'scan_ocr_model':'off'})
            self.assertEqual(store.load()['api_key'],'test-key');self.assertEqual(store.load()['model'],'translation-model')
            self.assertEqual(store.public()['scan_ocr_model'],'off')
            for value in ('',None,42):
                with self.assertRaises(ValueError):store.save({'scan_ocr_model':value})

    def test_independent_settings_and_masked_key(self):
        with tempfile.TemporaryDirectory() as temp,patch('paperbridge.config.protect',side_effect=fake_protect),patch('paperbridge.config.load',side_effect=AssertionError('Desktop config read')):
            path=Path(temp)/'profile/paperbridge/settings.json';store=ZoteroConfigStore(path)
            self.assertFalse(store.public()['configured'])
            with self.assertRaises(ValueError):store.load()
            result=store.save({'base_url':'https://example.com/v1','model':'zotero-model','api_key':'private-test-key','concurrency':8,'timeout':60})
            self.assertNotIn('api_key',result);self.assertTrue(result['has_key'])
            self.assertNotIn('private-test-key',path.read_text())
            with patch.dict(os.environ,{'PAPERBRIDGE_API_KEY':'desktop-env-key'}):
                loaded=store.load()
                self.assertEqual(loaded['api_key'],'private-test-key')
                self.assertEqual(loaded['model'],'zotero-model')
            self.assertEqual(loaded['cache_dir'],str(path.parent/'cache'))
            store.save({'model':'different-model','api_key':''})
            self.assertEqual(store.load()['api_key'],'private-test-key')
            store.save({'clear_key':True})
            self.assertEqual(store.load()['api_key'],'');self.assertFalse(store.public()['has_key'])

    def test_two_profiles_do_not_share_model_or_key(self):
        with tempfile.TemporaryDirectory() as temp,patch('paperbridge.config.protect',side_effect=fake_protect):
            a=ZoteroConfigStore(Path(temp)/'a/settings.json');b=ZoteroConfigStore(Path(temp)/'b/settings.json')
            a.save({'model':'first','api_key':'key-a'});b.save({'model':'second','api_key':'key-b'})
            a.save({'concurrency':12})
            self.assertEqual(b.load()['concurrency'],config.DEFAULTS['concurrency'])
            self.assertEqual(b.load()['api_key'],'key-b');self.assertEqual(b.load()['model'],'second')

    def test_invalid_draft_does_not_change_saved_settings(self):
        with tempfile.TemporaryDirectory() as temp,patch('paperbridge.config.protect',side_effect=fake_protect):
            store=ZoteroConfigStore(Path(temp)/'settings.json');store.save({'model':'valid'})
            before=store.path.read_bytes()
            for value in [{'concurrency':17},{'timeout':-1},{'base_url':'http://remote.example/v1'},{'model':''},{'clear_key':'true'},{'thinking_mode':'invalid'}]:
                with self.assertRaises(ValueError):store.save(value)
                self.assertEqual(store.path.read_bytes(),before)

    def test_thinking_mode_saved_independently(self):
        with tempfile.TemporaryDirectory() as temp,patch('paperbridge.config.protect',side_effect=fake_protect):
            a=ZoteroConfigStore(Path(temp)/'a/settings.json');b=ZoteroConfigStore(Path(temp)/'b/settings.json')
            a.save({'base_url':'https://api.siliconflow.cn/v1','model':'deepseek-ai/DeepSeek-V3.2','thinking_mode':'on'})
            self.assertEqual(a.load()['thinking_mode'],'on')
            self.assertEqual(a.public()['thinking_mode'],'on')
            self.assertEqual(b.public()['thinking_mode'],'auto')
