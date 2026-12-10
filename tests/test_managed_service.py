import json
import secrets
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
from paperbridge.config import DEFAULTS
from paperbridge.managed_service import serve_session
from paperbridge.server import Bridge

class TestManagedService(unittest.TestCase):
    def test_zotero_exports_both_beside_source_and_desktop_keeps_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)/'storage'/'ATTACHMENT';folder.mkdir(parents=True)
            source=folder/'paper.pdf';source.write_bytes(b'%PDF-test')
            custom=Path(temp)/'desktop-output'
            conf={**DEFAULTS,'api_key':'test-only','output_dir':str(custom)}
            def export(path,settings,*args):
                from paperbridge.output_names import output_path
                destination=Path(settings['output_dir']);destination.mkdir(parents=True,exist_ok=True)
                outputs={}
                for mode,suffix in (('chinese','mono'),('bilingual','dual')):
                    file=output_path(settings,path,suffix);file.write_bytes(b'%PDF-result')
                    outputs[mode]=str(file)
                return {'outputs':outputs}
            for managed,expected in ((True,folder),(False,custom)):
                with self.subTest(zotero=managed),patch('paperbridge.server.run',side_effect=export):
                    bridge=Bridge(lambda:conf,port=0,token=secrets.token_urlsafe(32),
                                  settings_store=object() if managed else None)
                    bridge.start()
                    try:
                        req=urllib.request.Request(f'http://127.0.0.1:{bridge.http.server_port}/jobs',
                            json.dumps({'path':str(source),'metadata':{'author':'Leddy','year':'2020-02-01'},'options':{'mode':'both'}}).encode(),
                            {'Authorization':'Bearer '+bridge.token},method='POST')
                        with urllib.request.urlopen(req,timeout=3) as response:job_id=json.load(response)['id']
                        deadline=time.monotonic()+3
                        while bridge.jobs[job_id]['state'] not in ('done','error') and time.monotonic()<deadline:
                            time.sleep(.02)
                        job=bridge.jobs[job_id];self.assertEqual(job['state'],'done',job.get('message'))
                        self.assertEqual(len(job['result']['outputs']),2)
                        for file in job['result']['outputs'].values():
                            self.assertEqual(Path(file).parent,expected);self.assertTrue(Path(file).exists())
                        expected_names={'Leddy-2020-mono.pdf','Leddy-2020-dual.pdf'} if managed else {'paper_mono.pdf','paper_dual.pdf'}
                        self.assertEqual({Path(p).name for p in job['result']['outputs'].values()},expected_names)
                        self.assertEqual(source.read_bytes(),b'%PDF-test')
                        self.assertEqual(conf['output_dir'],str(custom))
                    finally:bridge.close()

    def test_owned_service_shutdown_and_session_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'session.json';token=secrets.token_urlsafe(32)
            path.write_text(json.dumps({'token':token,'instance_id':'isolated-test'}),encoding='utf-8')
            worker=threading.Thread(target=serve_session,args=(path,lambda:DEFAULTS,5))
            worker.start();ready=path.with_suffix('.ready.json')
            deadline=time.monotonic()+10
            while not ready.exists() and time.monotonic()<deadline:time.sleep(.02)
            status=json.loads(ready.read_text(encoding='utf-8'))
            base=f"http://127.0.0.1:{status['port']}"
            def request(method,endpoint):
                req=urllib.request.Request(base+endpoint, b'{}' if method=='POST' else None,
                                           {'Authorization':'Bearer '+token},method=method)
                with urllib.request.urlopen(req,timeout=3) as response:return json.load(response)
            health=request('GET','/health')
            self.assertTrue(health['managed']);self.assertEqual(health['instance_id'],'isolated-test')
            self.assertNotIn('token',health)
            self.assertTrue(request('POST','/shutdown')['stopping'])
            worker.join(5);self.assertFalse(worker.is_alive());self.assertFalse(path.exists())

    def test_orphan_service_exits_without_a_client(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'session.json'
            path.write_text(json.dumps({'token':secrets.token_urlsafe(32),'instance_id':'orphan'}),encoding='utf-8')
            worker=threading.Thread(target=serve_session,args=(path,lambda:DEFAULTS,.3))
            worker.start();worker.join(4)
            self.assertFalse(worker.is_alive());self.assertFalse(path.exists())

    def test_desktop_service_cannot_be_closed_by_plugin(self):
        bridge=Bridge(lambda:DEFAULTS,port=0,token=secrets.token_urlsafe(32));bridge.start()
        try:
            req=urllib.request.Request(f'http://127.0.0.1:{bridge.http.server_port}/shutdown',b'{}',
                                       {'Authorization':'Bearer '+bridge.token},method='POST')
            from urllib.error import HTTPError
            with self.assertRaises(HTTPError) as error:urllib.request.urlopen(req,timeout=3)
            self.assertEqual(error.exception.code,403);error.exception.close()
        finally:bridge.close()
