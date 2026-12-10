import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps'),str(ROOT/'tests')]
import test_translation as fixtures
from paperbridge.llm import Translator, Cancelled
from paperbridge.pdf import run
import pymupdf as fitz

class TestWaiting(unittest.TestCase):
    setUp=fixtures.TestCore.setUp
    tearDown=fixtures.TestCore.tearDown
    synthetic=fixtures.TestCore.synthetic
    def test_cancel_during_active_http_returns_promptly(self):
        self.mock.delay=2
        event=threading.Event()
        timer=threading.Timer(.2,event.set);timer.start()
        started=time.monotonic()
        try:
            with self.assertRaises(Cancelled):
                run(self.synthetic(),self.conf,Translator(self.conf,event),cancel=event)
            self.assertLess(time.monotonic()-started,1.5)
        finally:timer.cancel()

    def test_whole_request_deadline_includes_retries(self):
        self.mock.delay=2
        started=time.monotonic()
        with self.assertRaisesRegex(RuntimeError,'总超时'):
            Translator({**self.conf,'timeout':.25}).translate('deadline-test')
        self.assertLess(time.monotonic()-started,1)
        self.assertEqual(len(self.mock.requests),1)

    def test_slow_image_has_heartbeat_then_fallback_pdf(self):
        source=self.dir/'slow-image.pdf'
        d=fitz.open();p=d.new_page()
        p.insert_text((40,70),'Body text that must remain translated.')
        p.draw_rect(fitz.Rect(40,120,300,250),color=(0,0,0))
        d.save(source);d.close()
        translator=Translator(self.conf)
        def hanging_image(png):
            translator._status('等待接口响应')
            time.sleep(1.2)
            raise RuntimeError('LLM 请求总超时（1 秒）')
        progress=[]
        with patch.object(translator,'translate_image',side_effect=hanging_image):
            report=run(source,{**self.conf,'images':'translate','mode':'chinese'},translator,
                       lambda d,t,m:progress.append(m))
        self.assertEqual(report['status'],'completed_with_warnings')
        self.assertEqual(len(report['warnings']),1)
        self.assertEqual(report['translated_images'],0)
        self.assertTrue(any('等待' in m and '图片' in m for m in progress))
        with fitz.open(report['output']) as out:
            text=''.join(p.get_text() for p in out)
            self.assertIn('图片翻译未完成',text)
            self.assertIn('Body text',text)
            self.assertGreater(sum(len(p.get_images()) for p in out),0)
