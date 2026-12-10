import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps'),str(ROOT/'tests')]
import pymupdf as fitz
from paperbridge.pdf import extract,run,Region
from paperbridge.figure_layout import translatable,plan_labels
from paperbridge.paragraph_layout import compose
from paperbridge.original import chinese_font_buffer
import test_translation as fixtures

class TestSafety(unittest.TestCase):
    setUp=fixtures.TestCore.setUp
    tearDown=fixtures.TestCore.tearDown

    def test_reference_continues_above_left_heading_in_right_column(self):
        path=self.dir/'column-refs.pdf';d=fitz.open();p=d.new_page()
        p.insert_text((40,80),'Acknowledgements')
        p.insert_text((40,115),'The authors acknowledge support for this research.')
        p.insert_text((40,400),'References')
        p.insert_text((40,435),'Smith, A., Wang, B., 2023. First reference.')
        p.insert_text((320,70),'Pei, H., Yu, Z., 2023. Algal studies.')
        p.insert_text((320,100),'Peng, H., Fu, J., 2024. Another study.')
        p.insert_text((320,130),'Journal continuation without an author or year.')
        d.save(path);d.close()
        rows,report=extract(path,{**self.conf,'layout':'original'})
        right=[r for r in rows[0] if r.bbox[0]>300]
        self.assertTrue(right);self.assertTrue(all(r.kind=='reference' for r in right))
        self.assertTrue(any(r.kind=='text' and r.text.startswith('The authors') for r in rows[0]))

    def test_all_prose_paragraphs_indent_two_characters(self):
        font=fitz.Font('cjk');size=9.5
        for text in ['正文段落。','摘要：实验结果。','（i）编号段落。','1）列表段落。']:
            lines,_=compose([text],fitz.Rect(40,50,280,300),size,font)
            self.assertAlmostEqual(lines[0][0],40+size*2)

    def test_identifiers_and_oblique_labels_are_not_translated(self):
        for text in ['map0041','map 0041','GO:001234','PDH','CK','97%','EC','BC','DO','CD','(EC)','EC)','(pH)']:
            self.assertFalse(translatable({'text':text}))
        self.assertFalse(translatable({'text':'Pathway','angle':42}))
        self.assertFalse(translatable({'text':'Pathway','score':.6}))
        self.assertFalse(translatable({'text':'Pathway','bbox':[0,0,40,40]}))
        self.assertTrue(translatable({'text':'Expression level','angle':90}))

    def test_figure_labels_share_font_and_unsafe_boxes_stay_intact(self):
        labels=[{'text':'Force','translation':'力','bbox':[10,10,80,34]},
                {'text':'Time','translation':'时间','bbox':[100,10,180,40]},
                {'text':'Rate','translation':'速率','bbox':[10,80,40,100]},
                {'text':'map0041','translation':'错误编号','bbox':[10,80,40,100]}]
        plans,kept=plan_labels(labels,1,chinese_font_buffer(),fitz.Rect(0,0,200,150),labels)
        self.assertEqual(len(plans),2);self.assertEqual(len(kept),2)
        self.assertEqual(len({p['draw_size'] for p in plans}),1)
        self.assertTrue(all(fitz.Rect(p['draw_box']).contains(fitz.Rect(p['bbox'])) for p in plans))

    def test_scientific_codes_outside_figure_keep_source_text(self):
        from unittest.mock import patch
        from paperbridge.llm import Translator
        path=self.dir/'codes.pdf';d=fitz.open();p=d.new_page()
        p.insert_text((40,100),'map00410');p.insert_text((40,130),'English body paragraph about the experiment.')
        d.save(path);d.close();t=Translator(self.conf)
        with patch.object(t,'translate',return_value='实验正文段落。') as call:
            report=run(path,{**self.conf,'layout':'original','mode':'chinese'},t)
        self.assertEqual(call.call_count,1)
        with fitz.open(report['output']) as doc:self.assertIn('map00410',doc[0].get_text())

    def test_overlapping_source_blocks_flow_as_one_column(self):
        from paperbridge.paragraph_layout import plan_prose
        d=fitz.open();p=d.new_page(width=600,height=800)
        rows=[Region(0,(40,220,280,260),'An English body paragraph long enough to be recognized.','text','第一段正文。'*8),
              Region(0,(40,257,280,330),'Another English body paragraph long enough to be recognized.','text','第二段正文。'*8)]
        p.insert_text((40,235),rows[0].text,fontsize=8)
        p.insert_text((40,272),rows[1].text,fontsize=8)
        plans,_=plan_prose(p,rows,{},set())
        self.assertEqual(len(plans),1)
        self.assertEqual(next(iter(plans.values()))['regions'],2);d.close()

    def test_vertical_ocr_axis_is_rotated_and_kept_on_one_line(self):
        label={'text':'Force (N)','translation':'力（N）','bbox':[10,20,20,120],'rotation':0}
        plans,_=plan_labels([label],1,chinese_font_buffer(),fitz.Rect(0,0,180,160))
        self.assertEqual(len(plans),1);self.assertEqual(plans[0]['rotation'],90)
