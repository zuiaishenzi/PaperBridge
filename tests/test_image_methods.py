import sys
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps'),str(ROOT/'tests')]
import test_translation as fixtures
import pymupdf as fitz
from paperbridge.llm import Translator
from paperbridge.pdf import run, extract

class TestImageMethods(unittest.TestCase):
    setUp=fixtures.TestCore.setUp
    tearDown=fixtures.TestCore.tearDown

    def test_auto_uses_embedded_text_without_vision(self):
        source=self.dir/'vector.pdf'
        d=fitz.open();p=d.new_page()
        p.insert_text((40,70),'A plot with embedded labels.')
        p.draw_rect(fitz.Rect(40,120,320,260))
        p.insert_text((60,150),'Friction estimation results')
        p.insert_text((60,190),'Tangential force and normal load')
        d.save(source);d.close()
        conf={**self.conf,'images':'translate','mode':'chinese','image_method':'auto'}
        translator=Translator(conf)
        with patch.object(translator,'translate_image',side_effect=AssertionError('must not send vision request')):
            result=run(source,conf,translator)
        self.assertEqual(result['translated_images'],1)
        self.assertEqual(result['warnings'],[])
        self.assertTrue(any('从图表提取' in req['messages'][0]['content'] for req in self.mock.requests))
        self.assertFalse(any(isinstance(req['messages'][1]['content'],list) for req in self.mock.requests))

    def test_explicit_ocr_routes_recognition_to_text_model(self):
        source=self.dir/'ocr.pdf'
        d=fitz.open();p=d.new_page()
        p.insert_text((40,70),'OCR test.')
        p.draw_rect(fitz.Rect(40,120,320,260))
        d.save(source);d.close()
        conf={**self.conf,'images':'translate','mode':'chinese','image_method':'ocr'}
        with patch('paperbridge.ocr.recognize',return_value='Friction estimation\nValidation method') as ocr:
            result=run(source,conf,Translator(conf))
        ocr.assert_called_once()
        self.assertEqual(result['warnings'],[])
        self.assertEqual(result['translated_images'],1)
        self.assertFalse(any(isinstance(req['messages'][1]['content'],list) for req in self.mock.requests))

    @unittest.skipUnless(fixtures.SOURCE.exists(),'source PDF unavailable')
    def test_dense_vector_tables_are_auto_ocr_candidates(self):
        pages,_=extract(fixtures.SOURCE,self.conf)
        for index in (10,11):
            images=[r for r in pages[index] if r.kind=='image']
            self.assertEqual(len(images),1)
            self.assertTrue(images[0].dense_table)
            self.assertEqual(images[0].embedded_text,'')
