import sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
from paperbridge.output_names import output_path

class TestOutputNames(unittest.TestCase):
    def test_collision_and_source_protection(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);conf={'output_dir':temp,'short_output_names':True}
            source=p/'Leddy-2020-mono.pdf';source.write_bytes(b'original')
            (p/'Leddy-2020-mono (2).pdf').write_bytes(b'existing translation')
            self.assertEqual(output_path(conf,source,'mono').name,'Leddy-2020-mono (3).pdf')
            self.assertEqual(source.read_bytes(),b'original')
            self.assertEqual(output_path(conf,p/'paper.pdf','dual').name,'paper-dual.pdf')
            self.assertEqual(output_path({'output_dir':temp},p/'paper.pdf','dual').name,'paper_dual.pdf')

    def test_zotero_metadata_preferred_and_date_reduced_to_year(self):
        conf={'output_dir':'.','short_output_names':True,'output_metadata':{'author':'王强','year':'2025-03-12'}}
        self.assertEqual(output_path(conf,'Leddy - 2020 - Title.pdf','dual').name,'王强-2025-dual.pdf')
        conf['output_metadata']={'author':'A/B:Smith','year':''}
        self.assertEqual(output_path(conf,'Leddy - 2020 - Title.pdf','mono').name,'A-B-Smith-2020-mono.pdf')

    def test_original_filename_fallback(self):
        conf={'output_dir':'.','short_output_names':True}
        for source,expected in [('Leddy和Dollar - 2020 - Title.pdf','Leddy-2020-dual.pdf'),
                                ('Chen 等 - 2027 - Title.pdf','Chen-2027-dual.pdf'),
                                ('Smith et al. - 2023 - Title.pdf','Smith-2023-dual.pdf')]:
            self.assertEqual(output_path(conf,source,'dual').name,expected)
