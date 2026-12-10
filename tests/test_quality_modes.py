import sys,json,tempfile,unittest,shutil
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'.deps'),str(ROOT/'tools')]
import pymupdf as fitz
from paperbridge.quality_modes import run_with_quality
from paperbridge.llm import Cancelled
from paperbridge.config import DEFAULTS
from paperbridge.zotero_config import ZoteroConfigStore

class QualityModesTests(unittest.TestCase):
    def test_fresh_default_old_settings_and_switch_preserve_key_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp,patch('paperbridge.config.protect',side_effect=lambda value,decrypt=False:value[4:] if decrypt else 'enc:'+value):
            store=ZoteroConfigStore(Path(tmp)/'settings.json')
            self.assertEqual(store.public()['quality_mode'],'lenient')
            store.path.write_text(json.dumps({'allow_incomplete':False,'encrypted_key':'enc:existing-secret'}),encoding='utf-8')
            self.assertEqual(store.load()['quality_mode'],'strict');self.assertTrue(store.load()['allow_incomplete'])
            old_cache=store.load()['cache_dir']
            for mode in ('lenient','strict'):
                store.save({'quality_mode':mode});self.assertEqual(store.load()['quality_mode'],mode)
                self.assertEqual(store.load()['api_key'],'existing-secret');self.assertEqual(store.load()['cache_dir'],old_cache)
            self.assertNotIn('existing-secret',store.path.read_text(encoding='utf-8').replace('enc:existing-secret',''))
            with self.assertRaises(ValueError):store.save({'quality_mode':'stop-export'})
            with self.assertRaises(ValueError):store.save({'allow_incomplete':'false'})

    def fixture(self,folder,warnings=True):
        source=folder/'paper.pdf'
        with fitz.open() as doc:
            page=doc.new_page(width=400,height=600);page.insert_text((30,100),'The source paragraph discusses the robot control method.');doc.save(source)
        conf={**DEFAULTS,'quality_mode':'strict','output_dir':str(folder/'final'),'mode':'both','api_key':'never-log-me'}
        def run(path,settings,translator,progress,cancel):
            out=Path(settings['output_dir']);out.mkdir(parents=True)
            mono=out/'draft.pdf'
            with fitz.open() as doc:
                page=doc.new_page(width=400,height=600);page.insert_text((30,100),'这里是已经完成的中文译文。',fontname='china-s');doc.save(mono)
            unit={'id':'a','page':1,'bbox':[30,80,360,120],'source_text':'The source paragraph discusses the robot control method.','input':'The source paragraph discusses the robot control method.','translated':None}
            return {'source':str(path),'output':str(mono),'outputs':{'chinese':str(mono)},'mode':'chinese','warnings':[{'kind':'translation','page':1,'issue_id':'a','message':'漏译'}] if warnings else [],'repair':{'units':[unit],'protected':[]},'translation_performance':{'requests':3}}
        return source,conf,run

    def test_lenient_does_not_schedule_additional_repairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            source,conf,base=self.fixture(Path(tmp));conf['quality_mode']='lenient'
            with patch('paperbridge.local_repair.repair_report') as repair:
                result=run_with_quality(source,conf,N(),run=base);repair.assert_not_called()
            self.assertEqual(result['quality_mode'],'lenient')

    def test_strict_automatically_repairs_selected_issue_without_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            source,conf,base=self.fixture(Path(tmp));calls=[]
            def repair(report_path,source,settings,action,ids,*_):
                draft=json.loads(Path(report_path).read_text(encoding='utf-8'));calls.append((action,ids,draft['mode']))
                out=Path(settings['output_dir']);out.mkdir();target=out/'repaired.pdf';shutil.copy2(draft['output'],target)
                return {**draft,'outputs':{'chinese':str(target)},'output':str(target),'issues':[],'warnings':[],'translation_performance':{'requests':1}}
            with patch('paperbridge.local_repair.repair_report',side_effect=repair):result=run_with_quality(source,conf,N(),run=base)
            self.assertEqual(calls,[('auto',['a'],'both')]);self.assertEqual(result['auto_repair']['status'],'repaired')
            self.assertEqual(result['translation_performance']['requests'],4);self.assertTrue(result['temporary_cleanup']['completed'])
            self.assertNotIn('draft',result['output'])

    def test_failed_repair_masks_error_but_exports_both_and_keeps_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            source,conf,base=self.fixture(Path(tmp));before=source.read_bytes()
            with patch('paperbridge.local_repair.repair_report',side_effect=ValueError('provider rejected never-log-me')):
                result=run_with_quality(source,conf,N(),run=base)
            self.assertEqual(result['auto_repair']['status'],'failed');self.assertNotIn('never-log-me',result['auto_repair']['error'])
            self.assertEqual(len(result['outputs']),2);self.assertTrue(all(Path(p).is_file() for p in result['outputs'].values()))
            self.assertEqual(source.read_bytes(),before);self.assertEqual(result['review_pages'],[1]);self.assertTrue(result['allow_incomplete'])
            self.assertTrue(result['temporary_cleanup']['completed']);self.assertEqual(result['status'],'completed_with_warnings')

    def test_strict_no_issues_exports_without_repair_and_cancel_is_respected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source,conf,base=self.fixture(Path(tmp),warnings=False)
            with patch('paperbridge.local_repair.repair_report') as repair:
                result=run_with_quality(source,conf,N(),run=base);repair.assert_not_called()
            self.assertEqual(result['auto_repair']['status'],'not_needed');self.assertEqual(len(result['outputs']),2)
        with tempfile.TemporaryDirectory() as tmp:
            source,conf,base=self.fixture(Path(tmp))
            with patch('paperbridge.local_repair.repair_report',side_effect=Cancelled('cancel')):
                with self.assertRaises(Cancelled):run_with_quality(source,conf,N(),run=base)
            self.assertFalse(Path(conf['output_dir']).exists())

    def test_legacy_single_output_without_index_still_exports_after_repair_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            source,conf,base=self.fixture(Path(tmp))
            def legacy(*args):
                report=base(*args);report.pop('outputs');report.pop('repair');report['warnings'][0]['kind']='text'
                return report
            result=run_with_quality(source,conf,N(),run=legacy)
            self.assertEqual(result['auto_repair']['status'],'failed')
            self.assertIn('索引',result['auto_repair']['error'])
            self.assertEqual(len(result['outputs']),2)
            self.assertTrue(all(Path(p).is_file() for p in result['outputs'].values()))

    def test_engine_payload_excludes_desktop_and_tk_in_fresh_and_existing_stage(self):
        import build_engine_bundle as bundle
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'source';stage=Path(tmp)/'stage';package=root/'paperbridge';package.mkdir(parents=True)
            for name in (*bundle.DESKTOP_MODULES,'server.py','quality_modes.py'):(package/name).write_text('source',encoding='utf-8')
            with patch.object(bundle,'ROOT',root):bundle.copy_public('paperbridge',stage/'paperbridge')
            self.assertFalse((stage/'paperbridge/desktop.py').exists());self.assertTrue((stage/'paperbridge/quality_modes.py').exists())
            (stage/'paperbridge/desktop.py').write_text('old')
            base=stage/'.runtime/python/cpython-3.12.15-windows-x86_64-none'
            for name in bundle.TK_COMPONENTS:
                target=base/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('old')
            bundle.strip_desktop(stage)
            self.assertFalse((stage/'paperbridge/desktop.py').exists());self.assertTrue((stage/'paperbridge/server.py').exists())
            self.assertTrue(all(not (base/name).exists() for name in bundle.TK_COMPONENTS))

if __name__=='__main__':unittest.main()
