import hashlib,json,sqlite3,tempfile,unittest,os
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from tools import cleanup_zotero as clean


class HistoricalCleanupTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.library=self.root/'data';self.source=self.library/'storage/ORIGINAL/paper.pdf';self.target=self.library/'storage/MANAGED1/Author-1994-mono.pdf'
  self.source.parent.mkdir(parents=True);self.target.parent.mkdir(parents=True)
  self.source.write_bytes(b'%PDF-1.7\noriginal paper\n%%EOF');self.target.write_bytes(b'%PDF-1.7\ntranslated paper\n%%EOF')
  self.generated=self.source.parent/self.target.name;self.generated.write_bytes(self.target.read_bytes());self.sidecar=self.generated.with_suffix('.report.json')
  self.report={'source':str(self.source),'engine':'babeldoc','mode':'chinese','outputs':{'chinese':str(self.generated)},'output':str(self.generated),
   'repair':{'version':1,'source_sha256':clean.digest(self.source),'units':[{'id':'one','translated':'译文'}]}}
  self.sidecar.write_text(json.dumps(self.report),encoding='utf-8')
  with closing(sqlite3.connect(self.library/'zotero.sqlite')) as db,db:
   db.executescript('CREATE TABLE items(itemID INTEGER PRIMARY KEY,key TEXT,libraryID INTEGER);CREATE TABLE itemAttachments(itemID INTEGER,parentItemID INTEGER,linkMode INTEGER,path TEXT);CREATE TABLE deletedItems(itemID INTEGER);')
   db.executemany('INSERT INTO items VALUES(?,?,?)',[(1,'ORIGINAL',1),(2,'MANAGED1',1)])
   db.executemany('INSERT INTO itemAttachments VALUES(?,?,?,?)',[(1,10,0,'storage:paper.pdf'),(2,10,0,'storage:Author-1994-mono.pdf')])
  self.profile=self.root/'profile';self.cache=self.profile/'paperbridge/cache';(self.cache/'scan-ocr').mkdir(parents=True)
  self.profile.joinpath('prefs.js').write_text('user_pref("extensions.zotero.dataDir", '+json.dumps(str(self.library))+');\nuser_pref("extensions.zotero.useDataDir", true);',encoding='utf-8')
  self.translation=self.cache/('a'*64+'.json');self.translation.write_text(json.dumps({'translation':'cached'}))
  self.ocr=self.cache/'scan-ocr'/('b'*64+'.json');self.ocr.write_text(json.dumps({'words':[],'width':100,'height':100}))
  self.settings=self.profile/'paperbridge/settings.json';self.settings.write_text(json.dumps({'encrypted_key':'keep'}))
  self.unknown=self.cache/('c'*64+'.json');self.unknown.write_text(json.dumps({'model':'keep'}))
  self.original=self.source.read_bytes();self.database=(self.library/'zotero.sqlite').read_bytes()
  self.addCleanup(patch.stopall);patch.object(clean,'zotero_running',return_value=False).start();patch.object(clean,'live_service',return_value=False).start()
 def plan(self):return clean.make_plan(self.library,self.profile)

 def test_preview_does_not_delete_and_apply_keeps_managed_report_original_and_database(self):
  plan=self.plan();self.assertEqual(len(plan['duplicates']),1);self.assertEqual(len(plan['caches']),2)
  self.assertTrue(self.generated.exists());self.assertFalse(self.target.with_suffix('.report.json').exists())
  result=clean.apply_plan(plan);self.assertEqual(len(result['removed']),4);self.assertFalse(result['failed'])
  self.assertFalse(self.generated.exists());self.assertFalse(self.sidecar.exists());self.assertTrue(self.target.exists())
  report=clean.read_json(self.target.with_suffix('.report.json'));self.assertEqual(report['outputs']['chinese'],str(self.target))
  self.assertEqual(report['repair'],self.report['repair']);self.assertEqual(self.source.read_bytes(),self.original)
  self.assertEqual((self.library/'zotero.sqlite').read_bytes(),self.database);self.assertTrue(self.settings.exists());self.assertTrue(self.unknown.exists())

 def test_missing_or_changed_managed_pdf_keeps_generation(self):
  self.target.write_bytes(b'%PDF-1.7 different')
  plan=self.plan();self.assertFalse(plan['duplicates']);self.assertTrue(self.generated.exists())
  self.target.unlink();self.assertFalse(self.plan()['duplicates'])

 def test_changed_files_after_preview_stop_before_any_deletion(self):
  plan=self.plan();self.generated.write_bytes(b'%PDF-1.7 changed')
  with self.assertRaises(ValueError):clean.apply_plan(plan)
  self.assertTrue(self.sidecar.exists());self.assertTrue(self.translation.exists());self.assertTrue(self.target.exists())

 def test_report_write_failure_keeps_every_generated_file_and_cache(self):
  plan=self.plan()
  with patch.object(clean,'atomic_json',side_effect=PermissionError('locked')):
   with self.assertRaises(PermissionError):clean.apply_plan(plan)
  self.assertTrue(self.generated.exists());self.assertTrue(self.sidecar.exists());self.assertTrue(self.translation.exists())

 def test_deleted_managed_attachment_cannot_be_the_only_kept_copy(self):
  with closing(sqlite3.connect(self.library/'zotero.sqlite')) as db,db:db.execute('INSERT INTO deletedItems VALUES(2)')
  self.assertFalse(self.plan()['duplicates'])

 def test_source_fingerprint_mismatch_and_conflicting_report_are_preserved(self):
  bad={**self.report,'repair':{'source_sha256':'bad'}};self.sidecar.write_text(json.dumps(bad));self.assertFalse(self.plan()['duplicates'])
  self.sidecar.write_text(json.dumps(self.report));bad={**self.report,'repair':{**self.report['repair'],'units':[{'id':'different'}]}}
  self.target.with_suffix('.report.json').write_text(json.dumps(bad));self.assertFalse(self.plan()['duplicates'])

 def test_existing_managed_files_are_never_deleted_even_with_a_generation_report(self):
  self.source.with_suffix('.report.json').write_text(json.dumps({**self.report,'outputs':{'chinese':str(self.source)}}))
  self.target.with_suffix('.report.json').write_text(json.dumps(self.report));plan=self.plan()
  self.assertEqual(len(plan['duplicates']),1);clean.apply_plan(plan)
  self.assertTrue(self.source.exists());self.assertTrue(self.source.with_suffix('.report.json').exists());self.assertTrue(self.target.exists())

 def test_keep_cache_and_running_application(self):
  self.assertFalse(clean.make_plan(self.library,self.profile,False)['caches'])
  plan=self.plan()
  with patch.object(clean,'zotero_running',return_value=True):
   with self.assertRaises(ValueError):clean.apply_plan(plan)
  self.assertTrue(self.generated.exists());self.assertTrue(self.translation.exists())

 def test_database_change_after_preview_refuses_deletion(self):
  plan=self.plan()
  with closing(sqlite3.connect(self.library/'zotero.sqlite')) as db,db:db.execute('INSERT INTO deletedItems VALUES(999)')
  with self.assertRaises(ValueError):clean.apply_plan(plan)
  self.assertTrue(self.generated.exists());self.assertTrue(self.translation.exists())

 def test_preview_lists_each_path_and_retained_copy(self):
  import io,contextlib
  output=io.StringIO()
  with contextlib.redirect_stdout(output):clean.preview(self.plan())
  for path in (self.generated,self.sidecar,self.target,self.source,self.translation,self.ocr):self.assertIn(str(path),output.getvalue())
  self.assertTrue(self.generated.exists())

 def test_wal_changes_are_read_from_copy_without_modifying_user_database(self):
  db=sqlite3.connect(self.library/'zotero.sqlite');self.addCleanup(db.close)
  db.execute('PRAGMA journal_mode=WAL');db.execute('INSERT INTO deletedItems VALUES(2)');db.commit()
  before={p.name:p.read_bytes() for p in (self.library/'zotero.sqlite',self.library/'zotero.sqlite-wal')}
  self.assertFalse(self.plan()['duplicates'])
  for name,data in before.items():self.assertEqual((self.library/name).read_bytes(),data)

 def test_linked_files_and_paths_outside_root_are_not_cleanup_targets(self):
  with self.assertRaises(ValueError):clean.safe(self.source,self.cache)
  original=clean.linked
  with patch.object(clean,'linked',side_effect=lambda p:Path(p)==self.generated or original(p)):
   self.assertFalse(self.plan()['duplicates'])
  self.assertTrue(self.generated.exists())

 def test_layout_cache_is_cleared_but_models_fonts_and_configuration_are_kept(self):
  engine=self.root/'engine';(engine/'paperbridge').mkdir(parents=True);(engine/'paperbridge/server.py').touch();(engine/'launch_service.py').touch()
  layout=engine/'.runtime/layout-cache-v062'/('e'*64+'.json');layout.parent.mkdir(parents=True);layout.write_text(json.dumps({'names':{'0':'plain text'},'boxes':[]}))
  model=engine/'.runtime/babeldoc-home/.cache/babeldoc/models/model.onnx';model.parent.mkdir(parents=True);model.write_bytes(b'keep model')
  with self.profile.joinpath('prefs.js').open('a',encoding='utf-8') as prefs:prefs.write('\nuser_pref("extensions.paperbridge.engineRoot", '+json.dumps(str(engine))+');')
  plan=self.plan();self.assertIn(str(layout),[r['path'] for r in plan['caches']]);clean.apply_plan(plan)
  self.assertFalse(layout.exists());self.assertTrue(model.exists());self.assertTrue(self.settings.exists())

 @unittest.skipUnless(os.name=='nt','Windows BAT only')
 def test_real_bat_lists_before_confirmation_and_cancel_keeps_everything(self):
  import subprocess
  command=['cmd.exe','/d','/c',str(clean.ROOT/'Clean-Zotero-PaperBridge.bat'),'--data-dir',str(self.library),'--profile',str(self.profile)]
  result=subprocess.run(command,cwd=clean.ROOT,input='\n\n',encoding='utf-8',errors='replace',stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=30)
  self.assertEqual(result.returncode,0,result.stdout)
  self.assertLess(result.stdout.index(str(self.generated)),result.stdout.index('确认清理以上文件'))
  self.assertIn('已取消',result.stdout);self.assertTrue(self.generated.exists());self.assertTrue(self.translation.exists())

if __name__=='__main__':unittest.main()
