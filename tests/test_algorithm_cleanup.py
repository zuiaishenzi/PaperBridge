import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.algorithm_regions import algorithm_boxes
from paperbridge.professional import protect_input,finish_outputs
from paperbridge.task_workspace import TaskWorkspace,cleanup_abandoned,MARKER,LOCK,OWNER
from paperbridge.translation_quality import clear_failure_reports


class AlgorithmTests(unittest.TestCase):
    def make_page(self,pdf):
        p=pdf.new_page(width=400,height=600)
        p.insert_text((40,65),'Algorithm 2 Contact Point Optimization',fontsize=10)
        p.insert_text((40,90),'Require: Contact domains',fontsize=10)
        for y,text in [(110,'1: for i = 1, 2 do'),(130,'2: p = Project(x)'),(150,'3: end for'),(170,'4: return p')]:
            p.insert_text((45,y),text,fontsize=10)
        for y in (50,72,180):p.draw_line((40,y),(360,y))
        p.insert_text((40,230),'Scientific body outside the algorithm.',fontsize=10)
        return p

    def test_ruled_algorithm_requires_numbered_code(self):
        with fitz.open() as d:
            p=self.make_page(d);boxes=algorithm_boxes(p)
            self.assertEqual(len(boxes),1)
            self.assertTrue(fitz.Point(70,160) in boxes[0]);self.assertFalse(fitz.Point(70,225) in boxes[0])
        with fitz.open() as d:
            p=d.new_page();p.insert_text((40,65),'Algorithm 2 is described in the next section.')
            for y in (50,120):p.draw_line((40,y),(500,y))
            self.assertEqual(algorithm_boxes(p),[])

    def test_code_is_excluded_from_model_and_restored_natively(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);source=folder/'source.pdf';masked=folder/'masked.pdf'
            with fitz.open() as d:self.make_page(d);d.save(source)
            with fitz.open(source) as original:
                box=algorithm_boxes(original[0])[0]
                protected=protect_input(original,[[SimpleNamespace(kind='code',bbox=tuple(box))]],masked,False)
            with fitz.open(masked) as d:
                self.assertNotIn('Project',d[0].get_text());self.assertIn('Scientific body',d[0].get_text())
                d[0].add_redact_annot(fitz.Rect(35,210,365,240));d[0].apply_redactions()
                d.save(folder/'translated.pdf')
            result=finish_outputs(source,folder/'translated.pdf',protected,{'mode':'chinese','output_dir':str(folder/'out')},lambda *_:None,None)
            with fitz.open(source) as a,fitz.open(result['chinese']) as b:
                self.assertIn('Project',b[0].get_text())
                self.assertEqual(a[0].get_pixmap(clip=box).samples,b[0].get_pixmap(clip=box).samples)


class WorkspaceTests(unittest.TestCase):
    def test_success_clears_only_matching_source_failure_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'paper.pdf'
            for name in ('Yin-2025-failed.report.json','Yin-2025-failed (2).report.json'):
                (root/name).write_text(json.dumps({'status':'failed','source':str(source)}))
            other=root/'Other-failed.report.json';other.write_text(json.dumps({'status':'failed','source':str(root/'other.pdf')}))
            successful=root/'Yin-2025-mono.report.json';successful.write_text(json.dumps({'status':'completed','source':str(source)}))
            clear_failure_reports(source,{'output_dir':str(root)})
            self.assertTrue(other.exists());self.assertTrue(successful.exists())
            self.assertEqual(len(list(root.glob('*failed*.json'))),1)

    def test_success_removes_scratch_and_leaves_outputs_and_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'cache').mkdir();(root/'cache/keep.json').write_text('cache')
            (root/'mono.pdf').write_bytes(b'final')
            with TaskWorkspace(root) as work:
                (work.path/'working').mkdir();(work.path/'working/temp.pdf').write_bytes(b'temp')
                self.assertEqual(cleanup_abandoned(root),0)
            self.assertFalse(work.pending);self.assertFalse(work.path.exists())
            self.assertEqual((root/'mono.pdf').read_bytes(),b'final');self.assertEqual((root/'cache/keep.json').read_text(),'cache')

    def test_failure_also_cleans_and_unknown_directories_are_retained(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);unknown=root/'paperbridge-engine-manual';unknown.mkdir();(unknown/'keep.pdf').write_bytes(b'user')
            with self.assertRaisesRegex(ValueError,'failed'):
                with TaskWorkspace(root) as work:raise ValueError('failed')
            self.assertFalse(work.path.exists());self.assertTrue(unknown.exists())

    def test_completed_task_cleans_abandoned_owned_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);old=root/'paperbridge-engine-abandoned';old.mkdir()
            (old/MARKER).write_text(json.dumps({'owner':OWNER}));(old/LOCK).write_bytes(b'0')
            (old/'large-temp.pdf').write_bytes(b'scratch')
            with TaskWorkspace(root) as work:pass
            self.assertEqual(work.abandoned_removed,1);self.assertFalse(old.exists())


if __name__=='__main__':unittest.main()
