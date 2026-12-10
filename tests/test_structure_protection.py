import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps'),str(ROOT/'tests')]
import pymupdf as fitz
import test_translation as fixtures
from paperbridge.pdf import extract,run
from paperbridge.llm import Translator

class TestStructureProtection(unittest.TestCase):
    setUp=fixtures.TestCore.setUp
    tearDown=fixtures.TestCore.tearDown
    def test_single_block_ieee_reference_column_is_protected(self):
        from paperbridge.pdf import Region,mark_references
        rows=[Region(0,(30,60,280,400),'This is still the conclusion of the paper.'),
              Region(0,(100,500,200,515),'REFERENCES'),
              Region(0,(30,530,280,700),'[1] Y. Wang, A. Chen, Journal, 2024.'),
              Region(0,(310,60,560,700),'[7] T. Kato, I. Okumura, Journal, 2015. [8] A. Gao, R. Roy, Robot Journal, 2017. [9] J. Ha, G. Fagogenis, Robot Journal, 2019.')]
        mark_references(rows,600,0,{},(False,None,False))
        self.assertEqual(rows[0].kind,'text')
        self.assertTrue(all(r.kind=='reference' for r in rows[1:]))
    def test_complex_inline_math_and_unmapped_glyphs_are_protected(self):
        from paperbridge.structure import formula_line
        self.assertTrue(formula_line({'spans':[{'text':'The long explanation uses the following matrix ', 'font':'Times-Roman','flags':0},
                                              {'text':'xyz','font':'CMMI10','flags':0}]}))
        self.assertTrue(formula_line({'spans':[{'text':'E = (cid:12)','font':'Times-Roman','flags':0}]}))
        self.assertFalse(formula_line({'spans':[{'text':'Trial 1 estimates the contact force.','font':'Times-Roman','flags':0}]}))
    def test_numbered_two_column_prose_is_not_borderless_table(self):
        from paperbridge.structure import borderless_boxes
        with fitz.open() as doc:
            p=doc.new_page()
            for i in range(5):
                p.insert_text((40,100+i*22),f'Trial {i} measures contact.',fontsize=10)
                p.insert_text((320,100+i*22),f'Trial {i} evaluates force.',fontsize=10)
            self.assertEqual(borderless_boxes(p),[])
    def synthetic(self):
        path=self.dir/'structure.pdf';doc=fitz.open();p=doc.new_page(width=600,height=800)
        p.insert_text((40,90),'An introductory paragraph on stable robotic manipulation.',fontsize=10)
        # One native text block containing prose / equation / prose.
        p.insert_text((40,160),'We estimate the contact energy as follows:\nE = m c^2 (1)\nThe following paragraph explains the experimental results.',fontsize=10)
        for y in (280,310,340,370,400):p.draw_line((40,y),(280,y))
        for x in (40,160,280):p.draw_line((x,280),(x,400))
        for i,(a,b) in enumerate((('Load','Force'),('1.0','2.0'),('2.0','4.0'),('3.0','6.0'))):
            p.insert_text((50,300+i*30),a,fontsize=10);p.insert_text((170,300+i*30),b,fontsize=10)
        for i,(a,b) in enumerate((('Trial','Value'),('A','12.0'),('B','18.0'),('C','24.0'))):
            p.insert_text((40,530+i*24),a,fontsize=10);p.insert_text((180,530+i*24),b,fontsize=10)
        p.insert_text((40,680),'References',fontsize=12)
        p.insert_text((40,710),'[1] Author. Original English reference. 2020.',fontsize=10)
        doc.save(path);doc.close();return path
    def test_mixed_formula_and_both_table_types_preserved_pixel_for_pixel(self):
        source=self.synthetic();conf={**self.conf,'structure_protection':True,'layout':'original','flow_paragraphs':True,
                                     'mode':'both','formulas':'translate'}
        rows,analysis=extract(source,conf)
        formula=[r for r in rows[0] if r.protection_reason=='formula']
        tables=[r for r in rows[0] if r.protection_reason=='table']
        self.assertEqual(len(formula),1);self.assertGreaterEqual(len(tables),2)
        self.assertTrue(any(r.kind=='text' and 'following paragraph' in r.text for r in rows[0]))
        result=run(source,conf,Translator(conf))
        sent=' '.join(req['messages'][1]['content'] for req in self.mock.requests)
        self.assertNotIn('E =',sent);self.assertNotIn('12.0',sent);self.assertNotIn('Original English reference',sent)
        with fitz.open(source) as original,fitz.open(result['outputs']['chinese']) as translated:
            for region in formula+tables:
                box=fitz.Rect(region.bbox)
                a=original[0].get_pixmap(clip=box,matrix=fitz.Matrix(2,2))
                b=translated[0].get_pixmap(clip=box,matrix=fitz.Matrix(2,2))
                self.assertEqual(a.samples,b.samples,region.protection_reason)
