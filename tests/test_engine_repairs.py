import sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as N
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.engine_repairs import remove_duplicate_paragraphs,translate_around_formulas
from paperbridge.translation_quality import prose_warnings,trim_figure_box

class TestEngineRepairs(unittest.TestCase):
    def test_author_names_between_title_and_abstract_are_native(self):
        from paperbridge.professional_layout import author_byline_boxes
        with fitz.open() as pdf:
            p=pdf.new_page()
            p.insert_text((40,70),'Friction Modeling for Robots',fontsize=16)
            p.insert_text((40,100),'Jia Shen, Brendan Browne, Junhyoung Ha and Yue Chen',fontsize=10)
            p.insert_text((340,100),', Member, IEEE',fontsize=10)
            p.insert_text((40,140),'Abstract: The paper explains the model.',fontsize=10)
            boxes=author_byline_boxes(p)
            self.assertEqual(len(boxes),2)
            self.assertTrue(any('Member, IEEE' in p.get_textbox(box) for box in boxes))
            self.assertIn('Jia Shen',p.get_textbox(boxes[0]))
            self.assertNotIn('Abstract',p.get_textbox(boxes[0]))

    def test_hyphenated_dropcap_word_is_rejoined_before_translation(self):
        from paperbridge.professional_layout import normalize_dropcaps
        with fitz.open() as pdf:
            p=pdf.new_page(width=500,height=300)
            p.insert_text((30,115),'T',fontname='tiro',fontsize=24)
            p.insert_text((46,105),'ENDON-DRIVEN robots provide flexible motion.',fontname='tiro',fontsize=10)
            p.insert_text((30,118),'The model accounts for contact friction.',fontname='tiro',fontsize=10)
            self.assertEqual(normalize_dropcaps(p,[]),1)
            self.assertIn('Tendon-driven',p.get_text())
            self.assertNotIn('ENDON-DRIVEN',p.get_text())

    def test_whole_sentence_keeps_formula_tokens_and_context(self):
        calls=[]
        def provider(text):
            calls.append(text)
            return '肌腱的张力T{v1},{v2}作用在两个滑轮之间。'
        source='The tension in this tendon is T{v1},{v2} between these two pulleys.'
        output=translate_around_formulas(source,provider)
        self.assertEqual(output,'肌腱的张力T{v1},{v2}作用在两个滑轮之间。')
        self.assertEqual(calls,[source])

    def test_duplicate_keeps_visible_geometry_and_distinct_neighbor(self):
        with fitz.open() as pdf:
            page=pdf.new_page(width=400,height=600)
            text='We adopt a stiffness damping model to describe the tendons and the driving pulleys. '
            page.insert_text((30,100),text,fontsize=8)
            raw=[c for b in page.get_text('rawdict')['blocks'] for l in b.get('lines',[]) for s in l['spans'] for c in s['chars']]
            def paragraph(offset,text=text):
                chars=[]
                for c in raw:
                    r=fitz.Rect(c['bbox']);chars.append(N(char_unicode=c['c'],box=N(x=r.x0+offset,y=600-r.y1,x2=r.x1+offset,y2=600-r.y0)))
                comp=N(pdf_line=N(pdf_character=chars),pdf_formula=None,pdf_character=None)
                return N(unicode=text,box=N(x=30+offset,y=490,x2=350+offset,y2=510),pdf_paragraph_composition=[comp])
            hidden=paragraph(3);visible=paragraph(0);neighbor=paragraph(0,'A different neighboring paragraph describing another part of this mechanism. '*2)
            doc=N(page=[N(page_number=0,pdf_paragraph=[hidden,visible,neighbor])])
            self.assertEqual(remove_duplicate_paragraphs(doc,pdf),1)
            self.assertEqual(doc.page[0].pdf_paragraph,[visible,neighbor])

    def test_body_warning_excludes_preserved_figure_and_references(self):
        with fitz.open() as pdf:
            page=pdf.new_page(width=500,height=700)
            text='This is an untranslated paragraph containing English scientific prose and a description of the tendon mechanism and its behavior during this experiment.'
            page.insert_textbox(fitz.Rect(30,80,450,200),text,fontsize=10)
            self.assertEqual(len(prose_warnings(pdf,[])),1)
            self.assertEqual(prose_warnings(pdf,[(0,(20,70,460,220))]),[])

    def test_caption_is_not_in_restored_figure_box(self):
        with fitz.open() as pdf:
            page=pdf.new_page(width=400,height=600)
            page.insert_text((30,310),'Figure 17. Friction and wrap angle.',fontsize=10)
            box=trim_figure_box(page,fitz.Rect(30,100,350,315))
            self.assertLess(box.y1,300)
            self.assertIsNone(trim_figure_box(page,fitz.Rect(30,100,350,105)))
