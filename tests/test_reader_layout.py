import sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.reader_layout import glossary_terms,link_paragraphs,export_reader,draw_items
from paperbridge.pdf import Region
from paperbridge.config import DEFAULTS

class TestReaderLayout(unittest.TestCase):
    def test_numbered_sentence_is_not_heading_and_long_heading_exports_both(self):
        from paperbridge.original import plan_headings
        with tempfile.TemporaryDirectory() as temp,fitz.open() as source:
            page=source.new_page(width=600,height=800)
            title='5.2.1 Contact Jacobian'
            sentence='5.2.2 As shown in Fig. 4(b), the contact point position is expressed by the following equation:'
            body='This paragraph describes force estimation and contact geometry for stable robotic grasping. '*3
            page.insert_textbox(fitz.Rect(40,150,280,185),title,fontsize=11)
            page.insert_textbox(fitz.Rect(40,200,280,315),body,fontsize=10)
            page.insert_textbox(fitz.Rect(40,350,280,410),sentence,fontsize=10)
            heading='接触雅可比矩阵在复杂水下抓握任务中的完整几何关系与稳定性分析'
            translated='接触雅可比矩阵。如图4(b)所示，接触点的位置由以下公式给出：'
            rows=[Region(0,(40,150,280,185),title,translation=heading),
                  Region(0,(40,200,280,315),body,translation='这一段讨论抓握力估计及接触几何关系。'),
                  Region(0,(40,350,280,410),sentence,translation=translated)]
            plans,_,_=plan_headings(page,rows,0)
            self.assertIn(id(rows[0]),plans);self.assertNotIn(id(rows[2]),plans)
            source_path=Path(temp)/'source.pdf';source.save(source_path)
            with fitz.open(source_path) as original:
                report=export_reader(original,[rows],{**DEFAULTS,'mode':'both'},Path(temp)/'source_dual.pdf',{},lambda *_:None,None)
            self.assertTrue(Path(report['outputs']['chinese']).name.endswith('_mono.pdf'))
            for kind,path in report['outputs'].items():
                with fitz.open(path) as doc:
                    content=''.join(p.get_text() for p in doc).replace(' ','').replace('\n','')
                    from paperbridge.paragraph_layout import normalize_prose
                    self.assertIn(heading,content);self.assertIn(normalize_prose(translated),content)

    def test_tight_frame_does_not_draw_beyond_its_bottom(self):
        doc=fitz.open();page=doc.new_page()
        items=[{'text':'这一行不能越过图片边界。'}]
        self.assertEqual(draw_items(page,fitz.Rect(30,30,250,34),items,None),items)
        self.assertEqual(page.get_text(),'');doc.close()

    def test_prose_continues_into_next_source_page(self):
        with tempfile.TemporaryDirectory() as temp:
            source=fitz.open()
            a='This paragraph describes friction measurement in robotic manipulation and its experimental evaluation.'
            b='The next paragraph explains how these measurements support stable grasping.'
            source.new_page(width=600,height=800).insert_textbox(fitz.Rect(40,650,280,740),a,fontsize=10)
            source.new_page(width=600,height=800).insert_textbox(fitz.Rect(40,60,280,125),b,fontsize=10)
            text='连续排版应当保存完整段落。'*40
            rows=[[Region(0,(40,650,280,740),a,translation=text)],
                  [Region(1,(40,60,280,125),b,translation='后面的段落也要保留。')]]
            path=Path(temp)/'flow.pdf'
            report=export_reader(source,rows,{**DEFAULTS,'mode':'chinese','caption_glossary':False},path,{},lambda *a:None,None)
            with fitz.open(path) as result:
                self.assertEqual(len(result),2)
                content=''.join(p.get_text().replace('\n','').replace(' ','') for p in result)
                self.assertEqual(content,text+'后面的段落也要保留。')
            self.assertEqual(report['source_page_mapping'],[0,1]);source.close()

    def test_glossary_keeps_rotated_terms_and_deduplicates(self):
        labels=[{'text':s,'angle':37,'score':1} for s in ['Friction force','friction force','map00123','123','Load']]
        self.assertEqual([r['text'] for r in glossary_terms(labels)],['Friction force','Load'])

    def test_cross_page_paragraph_is_one_translation_unit(self):
        doc=fitz.open();doc.new_page(width=600,height=800);doc.new_page(width=600,height=800)
        a=Region(0,(40,650,280,740),'This paragraph continues with the measurement of')
        b=Region(1,(40,55,280,100),'friction and load during robotic manipulation.')
        links=link_paragraphs([[a],[b]],doc)
        self.assertEqual(len(links),1);self.assertEqual(b.kind,'continuation')
        self.assertIn('of friction',a.text);self.assertEqual(len(a.source_fragments),2)
        doc.close()

    def test_overflow_preserves_every_character(self):
        doc=fitz.open();text='段落的完整句子不能丢失。'*100
        items=[{'text':text}];alltext=''
        while items:
            page=doc.new_page(width=400,height=300)
            items=draw_items(page,fitz.Rect(30,30,370,265),items,None)
            alltext+=page.get_text().replace('\n','').replace(' ','')
            self.assertLess(len(doc),20)
        self.assertEqual(alltext,text);self.assertGreater(len(doc),1);doc.close()

    def test_caption_note_does_not_cover_the_next_heading(self):
        with tempfile.TemporaryDirectory() as temp:
            source=fitz.open();page=source.new_page(width=600,height=800)
            page.draw_rect(fitz.Rect(40,100,280,240),color=(1,0,0))
            page.insert_text((60,170),'Load',fontsize=12)
            page.insert_text((40,262),'Fig. 1. Load.',fontsize=9)
            page.insert_text((40,290),'SUMMARY',fontsize=12)
            image=Region(0,(40,100,280,240),kind='image');image.image_labels=[{'text':'Load','translation':'载荷'}]
            cap=Region(0,(40,251,280,265),'Fig. 1. Load.',translation='图1 载荷。')
            heading=Region(0,(40,277,200,294),'SUMMARY',translation='摘要')
            source_path=Path(temp)/'source.pdf';source.save(source_path);source.close();source=fitz.open(source_path)
            path=Path(temp)/'note.pdf'
            report=export_reader(source,[[image,cap,heading]],{**DEFAULTS,'mode':'both','caption_glossary':True},path,{},lambda *a:None,None)
            with fitz.open(report['outputs']['chinese']) as result:
                self.assertEqual(len(result),2)
                self.assertIn('摘要',result[0].get_text())
                self.assertIn('Load',result[1].get_text());self.assertIn('载荷',result[1].get_text())
            with fitz.open(path) as bilingual:self.assertEqual(bilingual[0].rect.width,1200)
            source.close()

    def test_figure_unchanged_and_glossary_below_caption(self):
        with tempfile.TemporaryDirectory() as temp:
            source=fitz.open();page=source.new_page(width=600,height=800)
            page.draw_rect(fitz.Rect(40,100,280,240),color=(1,0,0),fill=(.9,.9,.9))
            page.insert_text((65,170),'Friction force',fontsize=12)
            page.insert_text((40,260),'Fig. 1. Friction force.',fontsize=9)
            page.insert_textbox(fitz.Rect(40,290,280,350),'This paragraph explains the measured friction force during manipulation.',fontsize=10)
            image=Region(0,(40,100,280,240),kind='image');image.image_labels=[{'text':'Friction force','translation':'摩擦力'}]
            cap=Region(0,(40,250,280,264),'Fig. 1. Friction force.',translation='图1 摩擦力。')
            body=Region(0,(40,290,280,350),'This paragraph explains the measured friction force during manipulation.',translation='这个段落解释机器人操作过程中测量到的摩擦力。'*8)
            path=Path(temp)/'test.pdf'
            report=export_reader(source,[[image,cap,body]],{**DEFAULTS,'mode':'chinese','caption_glossary':True},path,{},lambda *a:None,None)
            with fitz.open(path) as result:
                clip=fitz.Rect(40,100,280,240)
                self.assertEqual(source[0].get_pixmap(clip=clip).samples,result[0].get_pixmap(clip=clip).samples)
                terms=result[0].search_for('Friction force')
                self.assertTrue(any(t.y0>264 for t in terms))
                self.assertEqual(report['translated_images'],0)
                self.assertEqual(report['source_page_mapping'],[0])
                self.assertIn('这个段落',result[0].get_text())
            source.close()
