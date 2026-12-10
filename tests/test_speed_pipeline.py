import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.config import DEFAULTS

class TestSpeedPipeline(unittest.TestCase):
    def test_shared_layout_preparation_does_not_rasterize_native_regions(self):
        from types import SimpleNamespace
        from paperbridge.professional import protect_input
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'source.pdf';prepared=Path(temp)/'prepared.pdf'
            with fitz.open() as pdf:
                page=pdf.new_page();page.insert_text((40,100),'Scientific body remains translatable.')
                page.insert_text((40,250),'Original protected reference.');pdf.save(source)
            with fitz.open(source) as pdf,patch.object(fitz.Page,'get_pixmap',side_effect=AssertionError('Duplicate rasterization')):
                protected=protect_input(pdf,[[SimpleNamespace(kind='reference',bbox=(30,230,300,270))]],prepared,raster_placeholders=False)
            with fitz.open(prepared) as pdf:
                self.assertIn('Scientific body',pdf[0].get_text());self.assertNotIn('protected reference',pdf[0].get_text())
            self.assertEqual(len(protected),1)

    def test_reference_scan_does_not_decode_images_or_scan_vectors(self):
        from paperbridge.pdf import extract_references
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'source.pdf'
            with fitz.open() as pdf:
                p=pdf.new_page();p.insert_text((40,100),'Scientific body remains translatable.')
                p.insert_text((40,200),'References');p.insert_text((40,230),'[1] Original English citation. 2020.')
                pdf.save(source)
            with patch('paperbridge.pdf_text.fast_drawings',side_effect=AssertionError('Vector scan')),patch.object(fitz.Page,'get_image_info',side_effect=AssertionError('Image scan')):
                rows,report=extract_references(source,DEFAULTS)
            self.assertEqual(report['reference_start_page'],1)
            self.assertEqual([r.text for r in rows[0] if r.kind=='reference'],['References','[1] Original English citation. 2020.'])
            self.assertEqual(report['regions']['image'],0)

    def test_manual_reference_range_ends_before_later_body(self):
        from paperbridge.pdf import extract_references
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'source.pdf'
            with fitz.open() as pdf:
                for i in range(3):pdf.new_page().insert_text((40,100),'Page body '+str(i))
                pdf.save(source)
            rows,_=extract_references(source,{**DEFAULTS,'reference_page':2,'reference_end_page':2})
            self.assertEqual([any(r.kind=='reference' for r in page) for page in rows],[False,True,False])
