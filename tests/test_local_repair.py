import json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.paragraph_memory import ParagraphMemory,enrich_issues,fingerprint
from paperbridge.local_repair import load_review,repair_report
from paperbridge.occlusion_repair import repair_white_masks
from paperbridge.translation_quality import occluded_chinese

class RepairTests(unittest.TestCase):
    def test_plain_memory_renumbers_rich_formulas_without_replacement_collision(self):
        formula1=N();formula2=N();memory=ParagraphMemory.__new__(ParagraphMemory);paragraph=N()
        plain=N(unicode='The input is {v1} and {v2}.',placeholders=[N(formula=formula1,placeholder='{v1}'),N(formula=formula2,placeholder='{v2}')])
        memory.by_object={id(paragraph):{'translated':None}};memory.inputs={id(paragraph):plain}
        rich=N(placeholders=[N(left_placeholder='<b1>',right_placeholder='</b1>'),N(formula=formula1,placeholder='{v2}'),N(formula=formula2,placeholder='{v3}')])
        memory.remember(paragraph,rich,'输入为 <b1>{v2}</b1> 和 {v3}。')
        self.assertEqual(memory.by_object[id(paragraph)]['translated'],'输入为 {v1} 和 {v2}。')
        memory.remember(paragraph,rich,'输入为 {v2}。')
        self.assertEqual(memory.by_object[id(paragraph)]['translated'],'输入为 {v1} 和 {v2}。')

    def test_issue_exposes_complete_paragraph_and_rejects_ambiguous_prefix(self):
        units=[{'id':'a','page':2,'bbox':[0,0,20,20],'source_text':'The source paragraph is complete with several other words.','translated':'完整的段落。'}]
        issues=enrich_issues([{'kind':'translation','page':2,'excerpt':'The source paragraph','message':'漏译'}],units)
        self.assertEqual(issues[0]['unit_ids'],['a']);self.assertEqual(issues[0]['source_text'],units[0]['source_text'])
        self.assertEqual(issues[0]['current_text'],'完整的段落。')
        self.assertEqual(enrich_issues([{'kind':'translation','page':2,'excerpt':'The source paragraph'}],units+[{**units[0],'id':'b'}])[0]['unit_ids'],[])

    def test_slot_fallback_keeps_formula_and_style_tokens_out_of_model_control(self):
        from paperbridge.slot_translation import translate_slots
        from paperbridge.rich_contract import placeholders
        source='The position is {v1}, with <b2>the force</b2> applied to the surface.'
        payloads=[]
        def one(payload,system):
            payloads.append(json.loads(payload))
            return json.dumps([{'id':r['id'],'text':'完整中文译文'} for r in json.loads(payload)],ensure_ascii=False)
        client=N(_one=one,conf={'model':'test'})
        result=translate_slots(source,client)
        self.assertEqual(placeholders(source),placeholders(result))
        self.assertNotIn('{v1}',json.dumps(payloads));self.assertNotIn('<b2>',json.dumps(payloads))
        self.assertEqual(len(payloads),1)

    def test_fingerprint_mismatch_and_invalid_selection_do_not_start_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);source=folder/'original.pdf';report=folder/'x.report.json'
            with fitz.open() as doc:doc.new_page();doc.save(source)
            data={'source':str(source),'warnings':[],'repair':{'source_sha256':'wrong','units':[]}}
            report.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'指纹'):load_review(report)
            data['repair']['source_sha256']=fingerprint(source);report.write_text(json.dumps(data),encoding='utf-8')
            with patch('paperbridge.professional.worker') as worker:
                with self.assertRaises(ValueError):repair_report(report,None,{},'translate',['unknown'])
                worker.assert_not_called()

    def test_authenticated_review_and_repair_queue_uses_server_settings(self):
        import secrets,threading,time,urllib.request
        from paperbridge.config import DEFAULTS
        from paperbridge.server import Bridge
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);source=folder/'source.pdf';report=folder/'source.report.json'
            with fitz.open() as pdf:pdf.new_page();pdf.save(source)
            unit={'id':'a','page':1,'bbox':[10,10,20,20],'input':'The complete source paragraph.','source_text':'The complete source paragraph.','translated':None}
            report.write_text(json.dumps({'source':str(source),'repair':{'units':[unit],'source_sha256':fingerprint(source)},'warnings':[{'kind':'translation','page':1,'issue_id':'a','message':'漏译'}]}),encoding='utf-8')
            conf={**DEFAULTS,'api_key':'server-owned-key','output_dir':str(folder),'allow_incomplete':False};received=[]
            def fake(source,settings,*_):
                received.append(settings)
                return {'output':source,'outputs':{'chinese':source},'warnings':[]}
            with patch('paperbridge.server.run',side_effect=fake):
                bridge=Bridge(lambda:conf,port=0,token=secrets.token_urlsafe(32));bridge.start()
                def request(path,body):
                    req=urllib.request.Request(f'http://127.0.0.1:{bridge.http.server_port}'+path,json.dumps(body).encode(),{'Authorization':'Bearer '+bridge.token})
                    with urllib.request.urlopen(req,timeout=3) as response:return json.load(response)
                try:
                    review=request('/repairs/open',{'report_path':str(report)})
                    self.assertEqual(review['issues'][0]['source_text'],unit['source_text'])
                    job=request('/jobs',{'path':str(source),'repair':{'report_path':str(report),'action':'translate','issue_ids':['a'],'api_key':'untrusted'}})
                    deadline=time.monotonic()+3
                    while bridge.jobs[job['id']]['state'] in ('running','queued') and time.monotonic()<deadline:time.sleep(.02)
                    self.assertEqual(bridge.jobs[job['id']]['state'],'done')
                    self.assertEqual(received[0]['api_key'],'server-owned-key')
                    self.assertEqual(received[0]['_repair_request']['issue_ids'],['a'])
                    self.assertTrue(received[0]['allow_incomplete'])
                finally:bridge.close()

    def test_white_mask_repair_keeps_one_selectable_copy_and_protects_regions(self):
        font=Path('C:/Windows/Fonts/simsun.ttc')
        if not font.exists():self.skipTest('Chinese test font unavailable')
        with fitz.open() as doc:
            page=doc.new_page(width=300,height=220);page.insert_font(fontname='Chinese',fontfile=str(font))
            page.insert_text((30,80),'中文测试',fontname='Chinese',fontsize=14)
            page.insert_text((30,140),'公式保护',fontname='Chinese',fontsize=14)
            page.draw_rect(fitz.Rect(25,60,110,83),color=None,fill=(1,1,1),overlay=True)
            page.draw_rect(fitz.Rect(25,120,110,143),color=None,fill=(1,1,1),overlay=True)
            doc.subset_fonts(fallback=False)
            self.assertEqual(occluded_chinese(page,[]),8)
            self.assertEqual(repair_white_masks(doc,[(0,(20,115,115,150))]),4)
            self.assertEqual(occluded_chinese(page,[fitz.Rect(20,115,115,150)]),0)
            text=page.get_text();self.assertEqual(text.count('中'),1);self.assertEqual(text.count('式'),1)
            self.assertEqual(repair_white_masks(doc,[(0,(20,115,115,150))]),0)
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'lifted.pdf';doc.save(path,garbage=4,deflate=True)
                with fitz.open(path) as checked:
                    self.assertEqual(checked[0].get_text().count('中'),1)
                    self.assertNotIn('\0',checked[0].get_text())
                    checked[0].draw_rect(fitz.Rect(25,60,110,83),color=None,fill=(1,1,1),overlay=True)
                    self.assertEqual(repair_white_masks(checked,[(0,(20,115,115,150))]),4)
                    self.assertEqual(checked[0].get_text().count('中'),1)
                    self.assertEqual(occluded_chinese(checked[0],[fitz.Rect(20,115,115,150)]),0)


if __name__=='__main__':unittest.main()
