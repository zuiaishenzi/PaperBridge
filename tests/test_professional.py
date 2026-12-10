import sys
import tempfile
import threading
import unittest
import unicodedata
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.professional import protect_input,finish_outputs
from paperbridge.professional_layout import normalize_dropcaps,fit_first_page_title,restyle_section_titles
from paperbridge.llm import Cancelled

class TestProfessional(unittest.TestCase):
    def test_reference_is_not_extractable_in_engine_input_and_restored(self):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp);source=directory/'source.pdf';masked=directory/'masked.pdf'
            with fitz.open() as doc:
                p=doc.new_page(width=400,height=600)
                p.insert_text((30,100),'Scientific body text')
                p.insert_text((30,300),'ReferenceSentinel original title 2020')
                p.insert_link({'kind':fitz.LINK_URI,'from':fitz.Rect(30,285,260,305),'uri':'https://example.com/paper'})
                doc.save(source)
            zone=(25,280,290,310)
            with fitz.open(source) as original:
                protected=protect_input(original,[[SimpleNamespace(kind='reference',bbox=zone)]],masked)
            with fitz.open(masked) as masked_doc:
                self.assertNotIn('ReferenceSentinel',masked_doc[0].get_text())
                self.assertIn('Scientific body',masked_doc[0].get_text())
            paths=finish_outputs(source,masked,protected,{'mode':'both','output_dir':str(directory/'result')},lambda *_:None,None)
            with fitz.open(paths['chinese']) as mono,fitz.open(source) as original:
                self.assertIn('ReferenceSentinel',mono[0].get_text())
                self.assertEqual(mono[0].get_pixmap(clip=fitz.Rect(zone)).samples,original[0].get_pixmap(clip=fitz.Rect(zone)).samples)
                self.assertTrue(any(l.get('uri')=='https://example.com/paper' for l in mono[0].get_links()))
            with fitz.open(paths['bilingual']) as dual:
                self.assertEqual(dual[0].rect.width,800)
                self.assertEqual(sum(l.get('uri')=='https://example.com/paper' for l in dual[0].get_links()),2)

    def test_cancel_during_dual_does_not_publish_mono_or_leave_staging(self):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp);source=directory/'source.pdf'
            with fitz.open() as doc:doc.new_page();doc.save(source)
            cancel=threading.Event();out=directory/'result';out.mkdir()
            old=out/'source_mono.pdf';old.write_bytes(b'existing-result')
            def progress(*_):cancel.set()
            with self.assertRaises(Cancelled):finish_outputs(source,source,[],{'mode':'both','output_dir':str(out)},progress,cancel)
            self.assertEqual(old.read_bytes(),b'existing-result')
            self.assertEqual([p.name for p in out.iterdir()],['source_mono.pdf'])

    def test_dropcap_is_a_complete_word_before_translation(self):
        with fitz.open() as doc:
            p=doc.new_page(width=400,height=600)
            p.insert_text((30,130),'R',fontname='tibo',fontsize=28)
            p.insert_text((52,115),'OBOTS traditionally operate in laboratories.',fontname='tiro',fontsize=10)
            self.assertEqual(normalize_dropcaps(p,[]),1)
            self.assertIn('Robots traditionally',p.get_text())
            self.assertNotIn('OBOTS',p.get_text())

    def test_split_source_title_becomes_one_larger_chinese_line(self):
        fontfile=ROOT/'.runtime/babeldoc-home/.cache/babeldoc/fonts/SourceHanSerifCN-Regular.ttf'
        if not fontfile.exists():self.skipTest('Professional fonts not prepared')
        with fitz.open() as original,fitz.open() as translated:
            p=original.new_page(width=612,height=800);q=translated.new_page(width=612,height=800)
            for y,text in [(65,'Tactile Sensors for Friction Estimation and Incipient'),(95,'Slip Detection Toward Dexterous Robotics'),(125,'Manipulation A Review')]:
                p.insert_text((30,y),text,fontsize=23)
            p.insert_textbox(fitz.Rect(30,160,550,700),'Scientific body text in multiple lines. '*50,fontsize=10)
            q.insert_font(fontname='cn',fontfile=str(fontfile))
            q.insert_text((30,70),'用于摩擦估计和初始滑移检测的触觉传感器',fontname='cn',fontsize=20)
            q.insert_text((30,105),'迈向灵巧机器人操作综述',fontname='cn',fontsize=20)
            self.assertTrue(fit_first_page_title(p,q))
            lines=[l for b in q.get_text('dict')['blocks'] for l in b.get('lines',[]) if
                   any('综述' in s['text'] for s in l['spans'])]
            self.assertEqual(len(lines),1)
            self.assertIn('触觉传感器', unicodedata.normalize('NFKC',''.join(s['text'] for s in lines[0]['spans'])))
            self.assertGreater(lines[0]['spans'][0]['size'],11)

    def test_section_title_is_larger_without_removing_body(self):
        fontfile=ROOT/'.runtime/babeldoc-home/.cache/babeldoc/fonts/SourceHanSerifCN-Regular.ttf'
        if not fontfile.exists():self.skipTest('Professional fonts not prepared')
        with fitz.open() as doc:
            page=doc.new_page(width=612,height=800);page.insert_font(fontname='cn',fontfile=str(fontfile))
            page.insert_text((60,120),'III. 触觉传感器',fontname='cn',fontsize=8)
            sentence='本文研究接触力与滑移检测的关系。'
            page.insert_text((50,160),sentence,fontname='cn',fontsize=10)
            page.insert_text((50,180),sentence,fontname='cn',fontsize=10)
            self.assertEqual(restyle_section_titles(page),1)
            spans=[s for b in page.get_text('dict')['blocks'] for l in b.get('lines',[]) for s in l['spans']]
            title=next(s for s in spans if 'III.' in s['text'])
            self.assertGreater(title['size'],10)
            self.assertEqual(unicodedata.normalize('NFKC',page.get_text()).count(sentence),2)

if __name__=='__main__':unittest.main()
