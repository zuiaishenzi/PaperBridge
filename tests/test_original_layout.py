import sys
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps'),str(ROOT/'tests')]
import test_translation as fixtures
import pymupdf as fitz
from paperbridge.pdf import run
from paperbridge.llm import Translator

class TestOriginal(unittest.TestCase):
    setUp=fixtures.TestCore.setUp
    tearDown=fixtures.TestCore.tearDown

    def synthetic(self):
        path=self.dir/'original.pdf'
        d=fitz.open();p=d.new_page(width=612,height=792)
        p.insert_textbox(fitz.Rect(40,60,270,160),'English paragraph about friction and tactile sensing.',fontsize=11)
        p.draw_rect(fitz.Rect(320,100,560,240),color=(0,0,0))
        p.insert_text((350,145),'Friction',fontsize=15)
        p.insert_text((40,600),'REFERENCES')
        p.insert_text((40,640),'[1] Original reference remains in English.')
        d.save(path);d.close();return path

    def test_page_geometry_text_boxes_reference_and_image_positions(self):
        path=self.synthetic()
        conf={**self.conf,'layout':'original','mode':'chinese','images':'translate'}
        found={'regions':[{'text':'Friction','score':.99,'bbox':[87,99,261,153]}]}
        translator=Translator(conf)
        with patch('paperbridge.ocr.recognize_layout',return_value=found),patch.object(translator,'translate',return_value='触觉传感器可估计摩擦。'):
            report=run(path,conf,translator)
        self.assertEqual(report['output_pages'],1)
        self.assertEqual(report['layout'],'original')
        self.assertEqual(report['translated_images'],1)
        with fitz.open(report['output']) as doc:
            p=doc[0]
            self.assertEqual(tuple(p.rect),(0,0,612,792))
            self.assertIn('Original reference remains',p.get_text())
            chinese_fonts=[font for font in p.get_fonts() if 'Droid Sans' in font[3]]
            self.assertTrue(chinese_fonts)
            for font in chinese_fonts:self.assertGreater(len(doc.extract_font(font[0])[3]),1000)
            self.assertNotIn('English paragraph',p.get_text())
            self.assertNotIn('Friction',p.get_text())
            body=p.search_for('触觉传感器')
            self.assertEqual(len(body),1)
            self.assertLess(body[0].x0,270)
            labels=p.search_for('摩擦')
            self.assertTrue(any(320<b.x0<560 and 100<b.y0<240 for b in labels))
            self.assertFalse('图内文字' in p.get_text())

    def test_bilingual_has_same_height_and_exact_double_width(self):
        path=self.synthetic()
        conf={**self.conf,'layout':'original','mode':'bilingual','images':'keep'}
        t=Translator(conf)
        with patch.object(t,'translate',return_value='这是中文译文。'):
            report=run(path,conf,t)
        with fitz.open(report['output']) as doc:
            self.assertEqual(len(doc),1)
            self.assertEqual(tuple(doc[0].rect),(0,0,1224,792))

    def test_failed_picture_stays_at_original_position(self):
        path=self.synthetic()
        conf={**self.conf,'layout':'original','mode':'chinese','images':'translate'}
        t=Translator(conf)
        with patch('paperbridge.figure_layout.native_labels',return_value=[]),patch('paperbridge.ocr.recognize_layout',side_effect=RuntimeError('OCR error')),patch.object(t,'translate',return_value='中文。'):
            report=run(path,conf,t)
        self.assertTrue(any(w['kind']=='image' for w in report['warnings']))
        with fitz.open(report['output']) as doc:self.assertIn('Friction',doc[0].get_text())

    def test_save_both_reuses_translation_and_preserves_geometry(self):
        path=self.synthetic()
        conf={**self.conf,'layout':'original','mode':'both','images':'keep'}
        t=Translator(conf)
        with patch.object(t,'translate',return_value='这是中文译文。') as translate:
            report=run(path,conf,t)
        self.assertEqual(translate.call_count,1)
        self.assertEqual(set(report['outputs']),{'chinese','bilingual'})
        self.assertEqual(report['output'],report['outputs']['bilingual'])
        for mode,width in [('chinese',612),('bilingual',1224)]:
            output=Path(report['outputs'][mode])
            self.assertTrue(output.with_suffix('.report.json').exists())
            with fitz.open(output) as doc:
                self.assertEqual(len(doc),1)
                self.assertEqual(tuple(doc[0].rect),(0,0,width,792))
                self.assertIn('这是中文译文',doc[0].get_text())
                self.assertIn('Original reference remains',doc[0].get_text())

    def test_multiline_title_translated_as_one_region(self):
        from paperbridge.pdf import extract
        path=self.dir/'title.pdf';d=fitz.open();p=d.new_page(width=612,height=792)
        for text,y in [('Tactile sensors for',80),('friction estimation',118)]:
            p.insert_text((306-fitz.get_text_length(text,fontsize=22)/2,y),text,fontsize=22)
        d.save(path);d.close()
        rows,_=extract(path,{**self.conf,'layout':'original'})
        titles=[r for r in rows[0] if 'Tactile' in r.text]
        self.assertEqual(len(titles),1)
        self.assertIn('friction estimation',titles[0].text)
        self.assertEqual(titles[0].align,1)

    def test_export_title_is_single_line_larger_than_body(self):
        path=self.dir/'typography.pdf';d=fitz.open();p=d.new_page(width=612,height=792)
        for text,y in [('Tactile sensors for',80),('friction estimation',118)]:
            p.insert_text((306-fitz.get_text_length(text,fontsize=22)/2,y),text,fontsize=22)
        p.insert_textbox(fitz.Rect(40,180,280,360),'Academic body paragraph about sensing and friction. '*6,fontsize=10)
        d.save(path);d.close()
        t=Translator(self.conf)
        def translated(text,**kwargs):
            return '用于摩擦估计的触觉传感器综述' if 'Tactile' in text else '触觉传感器用于摩擦估计。'*8
        with patch.object(t,'translate',side_effect=translated):
            report=run(path,{**self.conf,'layout':'original','mode':'chinese','images':'keep'},t)
        with fitz.open(report['output']) as doc:
            lines=[line for block in doc[0].get_text('dict')['blocks'] if block['type']==0 for line in block['lines']]
            title=[line for line in lines if '用于摩擦估计的触觉传感器综述' in ''.join(span['text'] for span in line['spans'])]
            self.assertEqual(len(title),1)
            self.assertIn('传感器综述',''.join(span['text'] for span in title[0]['spans']))
            self.assertGreater(title[0]['spans'][0]['size'],10)
            self.assertLess(title[0]['bbox'][2],612)

    def test_recover_split_word_before_translation_without_merging_sentences(self):
        from paperbridge.pdf import Region
        from paperbridge.paragraph_layout import merge_fragments
        d=fitz.open();p=d.new_page(width=400,height=600)
        fragments=[Region(0,(40,60,280,70),'English fragment mentions the contact inter-'),
                   Region(0,(40,72,280,82),'face sliding and detecting incipient slips.'),
                   Region(0,(40,84,280,94),'Another complete paragraph keeps its boundaries.')]
        recovered=merge_fragments(p,fragments)
        self.assertEqual(len(recovered),2)
        self.assertIn('contact interface sliding',recovered[0].text)
        self.assertNotIn('Another complete',recovered[0].text);d.close()
        from paperbridge.paragraph_layout import wrap_lines
        text='（i）整体滑移检测（当接触界面的所有部分相互滑动时）；'
        lines=wrap_lines(text,fitz.Font('cjk'),9.5,251,0)
        self.assertEqual(''.join(lines),text)
        self.assertTrue(all(line[0] not in '，。；：！？、）' for line in lines))
        self.assertGreaterEqual(len(lines[-1]),5)

    def test_body_paragraphs_share_size_and_continuous_line_spacing(self):
        path=self.dir/'paragraph-flow.pdf';d=fitz.open();p=d.new_page(width=612,height=792)
        p.insert_textbox(fitz.Rect(40,230,280,295),'First complete English paragraph about tactile sensors and friction. '*3,fontsize=10)
        p.insert_textbox(fitz.Rect(40,295,280,360),'Second complete English paragraph about sensing and gripping. '*3,fontsize=10)
        d.save(path);d.close();t=Translator(self.conf)
        with patch.object(t,'translate',return_value='触觉传感器测量接触力，并检测物体滑移。'*5):
            report=run(path,{**self.conf,'layout':'original','mode':'chinese','images':'keep'},t)
        self.assertEqual(len(report['prose_styles']),1)
        self.assertEqual(report['prose_styles'][0]['paragraphs'],2)
        with fitz.open(report['output']) as doc:
            lines=[line for block in doc[0].get_text('dict')['blocks'] if block['type']==0 for line in block['lines']]
            sizes={round(s['size'],2) for line in lines for s in line['spans']}
            self.assertEqual(len(sizes),1)
            first=[line for line in lines if line['bbox'][0]>55]
            self.assertEqual(len(first),2)
            baselines=[line['spans'][0]['origin'][1] for line in lines]
            self.assertTrue(all(b-a<20 for a,b in zip(baselines,baselines[1:])))
            self.assertEqual(doc[0].get_text().replace('\n','').count('触觉传感器'),10)

    def test_translated_biography_wraps_around_portrait_without_losing_text(self):
        import hashlib
        from paperbridge.paragraph_layout import draw_prose
        from paperbridge.original import chinese_font_buffer
        d=fitz.open();p=d.new_page(width=400,height=300)
        photo=fitz.Rect(40,50,110,130);p.draw_rect(photo,color=None,fill=(.6,.6,.6))
        before=p.get_pixmap(clip=photo,matrix=fitz.Matrix(2,2)).samples
        text='研究员获得博士学位，主要研究触觉传感与机器人操作。'*9
        plan={'box':fitz.Rect(40,50,280,250),'paragraphs':[text],
              'items':[{'text':text}],'regions':1,'size':8,'obstacles':[tuple(photo)]}
        draw_prose(p,plan,[],0,chinese_font_buffer())
        self.assertEqual(p.get_text().replace('\n',''),text)
        for block in p.get_text('dict')['blocks']:
            if block['type']:continue
            for line in block['lines']:self.assertFalse(fitz.Rect(line['bbox']).intersects(photo))
        after=p.get_pixmap(clip=photo,matrix=fitz.Matrix(2,2)).samples
        self.assertEqual(hashlib.sha256(before).digest(),hashlib.sha256(after).digest());d.close()

    def test_table_cell_reflow_preserves_numeric_tokens_and_padding(self):
        import cv2,numpy as np
        from paperbridge.table_layout import cell_paragraphs,draw_cell_paragraphs
        from paperbridge.original import put_text
        from paperbridge.pdf import Region
        raster=np.full((450,700,3),255,dtype=np.uint8)
        for x in (10,180,350,520,690):cv2.line(raster,(x,10),(x,440),(0,0,0),1)
        for y in (10,150,290,440):cv2.line(raster,(10,y),(690,y),(0,0,0),1)
        png=cv2.imencode('.png',raster)[1].tobytes()
        labels=[{'text':'Training','bbox':[25,30,150,55]},
                {'text':'network','bbox':[25,60,150,85]},
                {'text':'97%','bbox':[25,90,100,115]}]
        translated=[{**labels[0],'translation':'训练'}, {**labels[1],'translation':'神经网络'}]
        paragraphs,unmatched=cell_paragraphs(png,labels,translated)
        self.assertEqual(len(paragraphs),1);self.assertFalse(unmatched)
        self.assertIn('训练 神经网络 97%',paragraphs[0]['text'])
        region=Region(0,(0,0,350,225),'','image')
        region.image_png=png;region.image_scale=2;region.image_ocr_regions=labels;region.image_labels=translated
        d=fitz.open();p=d.new_page(width=350,height=225)
        p.insert_image(p.rect,stream=png)
        _,count,_=draw_cell_paragraphs(p,region,[],0,put_text)
        self.assertEqual(count,1)
        bounds=fitz.Rect(paragraphs[0]['bbox'])/2
        for match in p.search_for('神经网络')+p.search_for('97%'):
            self.assertGreater(match.x0,bounds.x0)
            self.assertLess(match.x1,bounds.x1)
            self.assertGreater(match.y0,bounds.y0)
            self.assertLess(match.y1,bounds.y1)
        self.assertIn('97%',p.get_text());d.close()

    def test_image_label_overflow_preserves_picture_and_exports_body(self):
        path=self.synthetic();conf={**self.conf,'layout':'original','mode':'chinese','images':'translate'}
        found={'regions':[{'text':'Friction','score':.99,'bbox':[87,99,261,153]}]}
        t=Translator(conf)
        with patch('paperbridge.ocr.recognize_layout',return_value=found),patch.object(t,'translate',return_value='触觉传感器。'),patch.object(t,'translate_labels',return_value=['中文'*500]):
            report=run(path,conf,t)
        self.assertEqual(report['translated_images'],0)
        self.assertTrue(any(w['kind']=='figure' for w in report['warnings']))
        with fitz.open(report['output']) as doc:
            self.assertIn('触觉传感器',doc[0].get_text())
            self.assertIn('Friction',doc[0].get_text())

    def test_siliconflow_translation_disables_optional_thinking(self):
        import json
        conf={**self.conf,'base_url':'https://api.siliconflow.cn/v1','model':'deepseek-ai/DeepSeek-V3.2','api_key':'fake-local-test'}
        t=Translator(conf);captured=[]
        def response(body,headers,deadline):
            captured.append(json.loads(body));return {'choices':[{'message':{'content':'中文测试。'}}]}
        with patch.object(t,'_request',side_effect=response):t.translate('Unique test for non-thinking translation request.')
        self.assertFalse(captured[0]['enable_thinking'])

    def test_label_batch_repair_and_shared_request_limit(self):
        import json,threading,time
        from concurrent.futures import ThreadPoolExecutor
        t=Translator({**self.conf,'concurrency':2})
        lock=threading.Lock();state={'active':0,'max':0,'calls':0}
        def response(body,headers,deadline):
            with lock:
                state['active']+=1;state['calls']+=1
                state['max']=max(state['max'],state['active']);omit=state['calls']==1
            asked=json.loads(json.loads(body)['messages'][1]['content'])
            try:
                time.sleep(.03);got={k:'中文' for k in asked}
                if omit:got.pop(next(iter(got)))
                return {'choices':[{'message':{'content':json.dumps(got)}}]}
            finally:
                with lock:state['active']-=1
        with patch.object(t,'_request_io',side_effect=response),ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(t.translate_labels,['Label A '+str(i)+' x'*650 for i in range(3)])
            b=pool.submit(t.translate_labels,['Label B '+str(i)+' y'*650 for i in range(3)])
            self.assertEqual(a.result(),['中文']*3);self.assertEqual(b.result(),['中文']*3)
        self.assertEqual(state['max'],2)
        self.assertEqual(state['calls'],7)
