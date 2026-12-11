import copy,hashlib,json,shutil,tempfile,unittest
import secrets,urllib.request,threading
from urllib.error import HTTPError
from pathlib import Path
from unittest.mock import patch
import pymupdf as fitz
from paperbridge.import_cleanup import finalize_imports


class ImportCleanupTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.source=self.root/'source.pdf'
  with fitz.open() as doc:doc.new_page().insert_text((50,70),'original');doc.save(self.source)
  self.original=self.source.read_bytes();self.exported=self.root/'Author-1994-mono.pdf'
  shutil.copyfile(self.source,self.exported);self.target=self.root/'storage/ABCD/Author-1994-mono.pdf';self.target.parent.mkdir(parents=True);shutil.copyfile(self.exported,self.target)
  self.cache=self.root/'cache/value.json';self.cache.parent.mkdir();self.cache.write_text('cached translation')
  self.report={'source':str(self.source),'outputs':{'chinese':str(self.exported)},'output':str(self.exported),'repair':{'source_sha256':hashlib.sha256(self.original).hexdigest(),'units':[{'translated':'译文'}]}}
  self.exported.with_suffix('.report.json').write_text(json.dumps(self.report));self.result=copy.deepcopy(self.report)
 def finish(self):return finalize_imports(self.result,[{'exported':str(self.exported),'imported':str(self.target)}])
 def test_verified_import_removes_only_generated_copies(self):
  result=self.finish();self.assertEqual(result['import_cleanup']['status'],'completed')
  self.assertFalse(self.exported.exists());self.assertFalse(self.exported.with_suffix('.report.json').exists())
  self.assertEqual(self.source.read_bytes(),self.original);self.assertTrue(self.cache.exists());self.assertTrue(self.target.exists())
  report=json.loads(self.target.with_suffix('.report.json').read_text());self.assertEqual(report['outputs']['chinese'],str(self.target));self.assertTrue(report['repair']['units'])
 def test_bad_import_retains_every_export(self):
  self.target.write_bytes(b'broken')
  with self.assertRaisesRegex(ValueError,'校验失败'):self.finish()
  self.assertTrue(self.exported.exists());self.assertTrue(self.exported.with_suffix('.report.json').exists());self.assertEqual(self.source.read_bytes(),self.original)
 def test_report_write_failure_retains_exports(self):
  with patch('paperbridge.import_cleanup.write_report',side_effect=PermissionError('blocked')):
   with self.assertRaises(PermissionError):self.finish()
  self.assertTrue(self.exported.exists());self.assertTrue(self.cache.exists())
 def test_original_or_unowned_path_never_deleted(self):
  with self.assertRaises(ValueError):finalize_imports(self.result,[{'exported':str(self.source),'imported':str(self.target)}])
  self.assertTrue(self.source.exists());self.assertTrue(self.exported.exists())

 def test_paired_outputs_require_both_verified_and_reports_keep_both_paths(self):
  dual=self.root/'Author-1994-dual.pdf';target=self.root/'storage/EFGH/Author-1994-dual.pdf';target.parent.mkdir()
  shutil.copyfile(self.exported,dual);shutil.copyfile(dual,target)
  self.result['outputs']['bilingual']=str(dual);self.report['outputs']['bilingual']=str(dual)
  for path in (self.exported,dual):path.with_suffix('.report.json').write_text(json.dumps(self.report))
  with self.assertRaises(ValueError):self.finish()
  self.assertTrue(self.exported.exists());self.assertTrue(dual.exists())
  finalize_imports(self.result,[{'exported':str(self.exported),'imported':str(self.target)},{'exported':str(dual),'imported':str(target)}])
  for path in (self.target,target):
   report=json.loads(path.with_suffix('.report.json').read_text());self.assertEqual(set(report['outputs'].values()),{str(self.target),str(target)})
  self.assertFalse(dual.exists());self.assertEqual(self.source.read_bytes(),self.original);self.assertTrue(self.cache.exists())

 def test_finalize_http_requires_auth_and_completed_job(self):
  from paperbridge.server import Bridge
  from paperbridge.config import DEFAULTS
  bridge=Bridge(lambda:DEFAULTS,port=0,token=secrets.token_urlsafe(32));bridge.start()
  self.addCleanup(bridge.close)
  bridge.jobs['test']={'state':'running','result':self.result,'cancel':threading.Event()}
  payload=json.dumps({'imports':[{'exported':str(self.exported),'imported':str(self.target)}]}).encode()
  def request(token):
   req=urllib.request.Request(f'http://127.0.0.1:{bridge.http.server_port}/jobs/test/finalize-import',payload,{'Authorization':'Bearer '+token},method='POST')
   with urllib.request.urlopen(req,timeout=5) as response:return json.load(response)
  with self.assertRaises(HTTPError) as missing:request('wrong-token')
  self.assertEqual(missing.exception.code,401);missing.exception.close()
  with self.assertRaises(HTTPError) as unfinished:request(bridge.token)
  self.assertEqual(unfinished.exception.code,400);unfinished.exception.close();self.assertTrue(self.exported.exists())
  bridge.jobs['test']['state']='done'
  result=request(bridge.token);self.assertEqual(result['import_cleanup']['status'],'completed')
  self.assertEqual(bridge.jobs['test']['result']['output'],str(self.target));self.assertTrue(self.source.exists())


if __name__=='__main__':unittest.main()
