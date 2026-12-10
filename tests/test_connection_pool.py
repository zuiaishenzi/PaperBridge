import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
from paperbridge.config import DEFAULTS
from paperbridge.llm import Translator,Cancelled

class TestConnectionPool(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.ports=[];self.redirect=False;self.delay=0
        test=self
        class Handler(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'
            def log_message(self,*_):pass
            def handle(self):
                try:super().handle()
                except (ConnectionAbortedError,ConnectionResetError):pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']));test.ports.append(self.client_address[1])
                body=json.dumps({'choices':[{'message':{'content':'中文译文'}}]}).encode()
                self.send_response(307 if test.redirect else 200)
                if test.redirect:self.send_header('Location','/redirected')
                self.send_header('Content-Length',str(len(body)));self.end_headers()
                time.sleep(test.delay)
                try:self.wfile.write(body)
                except (BrokenPipeError,ConnectionResetError):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.trans=Translator({**DEFAULTS,'base_url':f'http://127.0.0.1:{self.server.server_port}/v1',
                               'model':'test','cache_dir':self.temp.name})
    def tearDown(self):
        self.trans.close();self.server.shutdown();self.server.server_close();self.temp.cleanup()
    def test_sequential_requests_reuse_same_tcp_connection(self):
        for i in range(3):self.assertEqual(self.trans.translate(f'Paragraph {i}'),'中文译文')
        self.assertEqual(len(self.ports),3);self.assertEqual(len(set(self.ports)),1)
    def test_loopback_ignores_system_proxy_without_changing_remote_proxy(self):
        with patch('urllib.request.getproxies',return_value={'http':'http://proxy.invalid:8080','https':'http://proxy.invalid:8080'}),patch('urllib.request.proxy_bypass',return_value=False):
            local=Translator({**DEFAULTS,'base_url':'http://127.0.0.1:1234/v1','model':'local','cache_dir':self.temp.name})
            remote=Translator({**DEFAULTS,'base_url':'https://remote.example/v1','model':'remote','api_key':'synthetic','cache_dir':self.temp.name})
            try:
                self.assertEqual(type(local.http_pool).__name__,'PoolManager')
                self.assertEqual(type(remote.http_pool).__name__,'ProxyManager')
            finally:local.close();remote.close()
    def test_redirect_is_not_followed(self):
        self.redirect=True
        with self.assertRaisesRegex(RuntimeError,'HTTP 307'):self.trans.translate('redirect')
        self.assertEqual(len(self.ports),1)
    def test_cancel_during_response_body(self):
        self.delay=.8;self.trans.cancel=threading.Event()
        timer=threading.Timer(.15,self.trans.cancel.set);timer.start();started=time.monotonic()
        try:
            with self.assertRaises(Cancelled):self.trans.translate('cancel during body')
            self.assertLess(time.monotonic()-started,.6)
        finally:timer.cancel()
