import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
from paperbridge.config import DEFAULTS
from paperbridge.llm import Translator
from paperbridge.model_options import thinking_parameters

class TestModelOptions(unittest.TestCase):
    def test_supported_modes_and_fixed_models(self):
        url='https://api.siliconflow.cn/v1'
        for model in ('deepseek-ai/DeepSeek-V3.2','Qwen/Qwen3.5-35B-A3B'):
            for mode,expected in (('auto',False),('off',False),('on',True)):
                self.assertEqual(thinking_parameters(url,model,mode),{'enable_thinking':expected})
        fixed='Qwen/Qwen3-30B-A3B-Instruct-2507'
        self.assertEqual(thinking_parameters(url,fixed,'off'),{})
        with self.assertRaises(ValueError):thinking_parameters(url,fixed,'on')
        with self.assertRaises(ValueError):thinking_parameters(url,'deepseek-ai/DeepSeek-R1','off')
        with self.assertRaises(ValueError):thinking_parameters('https://example.com/v1','Qwen/Qwen3.5-27B','off')
        self.assertEqual(thinking_parameters('https://example.com/v1','other','auto'),{})

    def test_actual_payload_and_cache_separate_thinking(self):
        with tempfile.TemporaryDirectory() as temp:
            requests=[]
            def request(body,*args):
                value=json.loads(body);requests.append(value)
                return {'choices':[{'message':{'content':'思考译文' if value['enable_thinking'] else '直接译文'}}]}
            def translator(mode):
                result=Translator({**DEFAULTS,'base_url':'https://api.siliconflow.cn/v1',
                    'model':'Qwen/Qwen3.5-35B-A3B','api_key':'test-only','thinking_mode':mode,'cache_dir':temp})
                result._request=request
                return result
            self.assertEqual(translator('off')._one('same paragraph'),'直接译文')
            self.assertEqual(translator('on')._one('same paragraph'),'思考译文')
            self.assertEqual(translator('auto')._one('same paragraph'),'直接译文')
            self.assertEqual([r['enable_thinking'] for r in requests],[False,True])

