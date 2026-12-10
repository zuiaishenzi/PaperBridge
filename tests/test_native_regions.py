import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.native_regions import insert_native_region


class TestNativeRegions(unittest.TestCase):
    def test_grafted_crop_contains_no_hidden_original_prose(self):
        with fitz.open() as source,fitz.open() as translated:
            a=source.new_page(width=400,height=600);b=translated.new_page(width=400,height=600)
            a.insert_text((25,80),'Original English body outside preserved table')
            a.insert_text((230,180),'Native table label')
            a.draw_rect(fitz.Rect(220,150,390,220),color=(0,0,0))
            zone=fitz.Rect(215,140,395,230)
            b.insert_text((25,80),'Translated body')
            insert_native_region(b,source,0,zone)
            # texttrace and no-clip text boxes include text in clipped Forms.
            all_text=''.join(chr(c[0]) for span in b.get_texttrace() for c in span['chars'])
            self.assertNotIn('Original English body',all_text)
            self.assertIn('Native table label',all_text)
            self.assertIn('Translated body',all_text)
            self.assertEqual(a.get_pixmap(clip=zone,matrix=fitz.Matrix(2,2)).samples,b.get_pixmap(clip=zone,matrix=fitz.Matrix(2,2)).samples)

    def test_separate_native_regions_do_not_reintroduce_each_others_text(self):
        with fitz.open() as source,fitz.open() as translated:
            a=source.new_page();b=translated.new_page()
            a.insert_text((25,60),'Header');a.insert_text((25,140),'Body');a.insert_text((25,220),'Footnote')
            for box in (fitz.Rect(20,40,100,70),fitz.Rect(20,200,100,230)):
                insert_native_region(b,source,0,box)
            text=''.join(chr(c[0]) for span in b.get_texttrace() for c in span['chars'])
            self.assertEqual(text.count('Header'),1);self.assertEqual(text.count('Footnote'),1)
            self.assertNotIn('Body',text)


if __name__=='__main__':unittest.main()
