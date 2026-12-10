import json
import secrets
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from urllib.error import HTTPError
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.config import DEFAULTS
from paperbridge.server import Bridge
from paperbridge.professional import finish_outputs
from paperbridge.document_jobs import file_limit,file_settings


class DocumentJobsTests(unittest.TestCase):
    def test_warning_export_keeps_pdfs_and_problem_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);source=folder/'paper.pdf'
            with fitz.open() as doc:
                p=doc.new_page();p.insert_text((30,100),'The remaining paragraph is still in English.')
                p.insert_text((30,150),'这里存在被遮挡的中文段落。',fontname='china-s')
                p.draw_rect((25,130,350,160),fill=(1,1,1),color=None)
                doc.save(source)
            warnings=[]
            result=finish_outputs(source,source,[],{'mode':'both','output_dir':str(folder/'out'),'allow_incomplete':True},lambda *_:None,None,quality_warnings=warnings)
            self.assertEqual(len(result),2);self.assertTrue(all(Path(p).is_file() for p in result.values()))
            self.assertTrue(any(w.get('cause')=='occluded_text' for w in warnings))
            self.assertTrue(any(w.get('excerpt') for w in warnings))
            self.assertFalse(list((folder/'out').glob('.paperbridge-export-*')))

    def test_file_limits_split_request_budget(self):
        conf={**DEFAULTS,'file_concurrency':4,'concurrency':8,'qps':2}
        self.assertEqual(file_limit(conf),2)
        child=file_settings(conf,2)
        self.assertEqual((child['concurrency'],child['qps']),(4,1))
        self.assertEqual(conf['concurrency'],8)

    def test_two_documents_run_and_queued_cancel_does_not_stop_others(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);paths=[]
            for name in ('one.pdf','two.pdf','queued.pdf'):
                p=folder/name;p.write_bytes(b'%PDF-test');paths.append(p)
            gate=threading.Event();two_running=threading.Event();mutex=threading.Lock();active=0;peak=0
            def fake_run(source,conf,*args):
                nonlocal active,peak
                with mutex:
                    active+=1;peak=max(peak,active)
                    if active==2:two_running.set()
                try:
                    self.assertTrue(gate.wait(4))
                    warnings=[{'kind':'translation','page':6,'message':'needs review'}] if str(source).endswith('one.pdf') else []
                    return {'output':source,'outputs':{'chinese':source},'allow_incomplete':True,'warnings':warnings}
                finally:
                    with mutex:active-=1
            conf={**DEFAULTS,'api_key':'test-only','file_concurrency':2}
            with patch('paperbridge.server.run',side_effect=fake_run):
                bridge=Bridge(lambda:conf,port=0,token=secrets.token_urlsafe(32));bridge.start()
                def req(method,path,body=None):
                    request=urllib.request.Request(f'http://127.0.0.1:{bridge.http.server_port}'+path,
                        json.dumps(body or {}).encode() if method=='POST' else None,{'Authorization':'Bearer '+bridge.token},method=method)
                    with urllib.request.urlopen(request,timeout=3) as response:return json.load(response)
                try:
                    ids=[req('POST','/jobs',{'path':str(p)})['id'] for p in paths]
                    self.assertTrue(two_running.wait(2));self.assertEqual(bridge.jobs[ids[2]]['state'],'queued')
                    with self.assertRaises(HTTPError) as duplicate:req('POST','/jobs',{'path':str(paths[0])})
                    self.assertEqual(duplicate.exception.code,409);duplicate.exception.close()
                    req('POST','/jobs/'+ids[2]+'/cancel');gate.set()
                    deadline=time.monotonic()+4
                    while bridge.running_lock.locked() and time.monotonic()<deadline:time.sleep(.02)
                    self.assertEqual(peak,2)
                    self.assertEqual([bridge.jobs[i]['state'] for i in ids],['done','done','cancelled'])
                    self.assertIn('6',bridge.jobs[ids[0]]['message']);self.assertFalse(bridge.running_lock.locked())
                finally:gate.set();bridge.close()


if __name__=='__main__':unittest.main()
