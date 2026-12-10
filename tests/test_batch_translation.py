import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.config import DEFAULTS
from paperbridge.llm import Translator,Cancelled
from paperbridge.pdf import Region,translate_regions,translation_batches

class TestBatchTranslation(unittest.TestCase):
    def translator(self,directory,batch=True):
        conf={**DEFAULTS,'base_url':'http://127.0.0.1:1/v1','model':'offline','cache_dir':str(directory),'batch_requests':batch}
        trans=Translator(conf)
        def request(body,*_):
            time.sleep(.06)
            value=json.loads(body);text=value['messages'][1]['content']
            if '输入为编号到段落' in value['messages'][0]['content']:
                # Deliberately reverse response order to verify mapping by ID.
                result=json.dumps({k:'中文 '+v for k,v in reversed(list(json.loads(text).items()))},ensure_ascii=False)
            else:result='中文 '+text
            return {'choices':[{'message':{'content':result},'finish_reason':'stop'}]}
        trans._request=request
        return conf,trans

    def test_batches_reduce_requests_preserve_order_references_and_reuse_cache(self):
        with tempfile.TemporaryDirectory() as temp,fitz.open() as doc:
            doc.new_page();measurements={}
            for enabled in (False,True):
                conf,trans=self.translator(Path(temp)/str(enabled),enabled)
                rows=[Region(0,(0,0,100,20),f'Paragraph {i}: scientific detail.') for i in range(24)]
                reference=Region(0,(0,0,100,20),'[1] Original English reference',kind='reference')
                started=time.monotonic()
                completed=translate_regions([rows+[reference]],doc,conf,trans,lambda *_:None,None)
                elapsed=time.monotonic()-started
                self.assertEqual(completed,24)
                self.assertEqual([r.translation for r in rows],['中文 '+r.text for r in rows])
                self.assertEqual(reference.translation,'')
                measurements[str(enabled)]={'seconds':round(elapsed,3),'requests':trans.metrics['requests']}
                if enabled:
                    self.assertEqual(trans.translate(rows[7].text),rows[7].translation)
                    self.assertEqual(trans.metrics['requests'],4)
            self.assertEqual(measurements['False']['requests'],24)
            self.assertEqual(measurements['True']['requests'],4)
            self.assertLess(measurements['True']['seconds'],measurements['False']['seconds']*.65)
            print('Batch benchmark (local fixed-delay mock): '+json.dumps(measurements))

    def test_incomplete_batch_falls_back_without_dropping_paragraphs(self):
        with tempfile.TemporaryDirectory() as temp:
            _,trans=self.translator(temp);original=trans._request
            def request(body,*args):
                if '输入为编号到段落' in json.loads(body)['messages'][0]['content']:
                    return {'choices':[{'message':{'content':'{"0":"部分译文"}'}}]}
                return original(body,*args)
            trans._request=request
            self.assertEqual(trans.translate_batch(['one','two']),['中文 one','中文 two'])
            self.assertEqual(trans.metrics['batch_fallbacks'],1)
            trans.cancel=threading.Event();trans.cancel.set()
            with self.assertRaises(Cancelled):trans.translate_batch(['one','two'])

    def test_limits_and_nontext_regions_separate_batches(self):
        rows=[Region(0,(0,0,10,10),'x'*100) for _ in range(9)]
        rows.insert(3,Region(0,(0,0,10,10),'formula',kind='formula'))
        groups=translation_batches(rows,{**DEFAULTS,'max_chars':250})
        self.assertEqual([r for group in groups for r in group],rows)
        for group in groups:
            if group[0].kind!='text':self.assertEqual(len(group),1)
            else:self.assertLessEqual(len(json.dumps({str(i):r.text for i,r in enumerate(group)},ensure_ascii=False)),250)
