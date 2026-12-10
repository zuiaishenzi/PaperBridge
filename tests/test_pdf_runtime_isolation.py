import json
import os
import subprocess
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PYTHON=ROOT/'.runtime/pdf2zh/Scripts/python.exe'


@unittest.skipUnless(PYTHON.is_file() and (ROOT/'.runtime/export-libs/pymupdf').is_dir(),'Portable PDF runtimes not staged')
class PdfRuntimeIsolationTests(unittest.TestCase):
    def test_export_binding_and_layout_binding_stay_isolated(self):
        env=dict(os.environ)
        env.pop('PAPERBRIDGE_LAYOUT_WORKER',None);env.pop('PYTHONPATH',None)
        code='import json,paperbridge,pymupdf;print(json.dumps({"version":pymupdf.VersionBind,"file":pymupdf.__file__}))'
        exported=json.loads(subprocess.check_output([str(PYTHON),'-c',code],cwd=ROOT,env=env,text=True))
        self.assertEqual(exported['version'],'1.28.2')
        self.assertTrue(Path(exported['file']).resolve().is_relative_to(ROOT/'.runtime/export-libs'))
        output=subprocess.check_output([str(PYTHON),str(ROOT/'engine_worker.py'),'--version'],cwd=ROOT,env=env,text=True)
        layout=json.loads(next(line[len('PAPERBRIDGE:'):] for line in output.splitlines() if line.startswith('PAPERBRIDGE:')))
        self.assertEqual(layout['versions']['pymupdf'],'1.25.2')


if __name__=='__main__':unittest.main()
