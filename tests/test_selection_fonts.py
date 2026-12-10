import struct,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.selection_fonts import normalize_cjk_font_metrics


class TestSelectionFonts(unittest.TestCase):
    def test_cjk_typographic_metrics_preserve_glyphs_and_paint(self):
        path=ROOT/'.runtime/babeldoc-home/.cache/babeldoc/fonts/SourceHanSerifCN-Regular.ttf'
        self.assertTrue(path.exists())
        with fitz.open() as pdf:
            page=pdf.new_page();page.insert_font(fontname='cjk',fontfile=str(path))
            page.insert_text((40,100),'静摩擦发生在 v = 0 时。',fontname='cjk',fontsize=12)
            page.insert_text((40,140),'Latin formula X = 2',fontsize=12)
            pdf.subset_fonts(fallback=False)
            xref=next(x[0] for x in page.get_fonts() if 'Source' in x[3])
            original=pdf.extract_font(xref)[3]
            before=page.get_pixmap().samples
            self.assertEqual(normalize_cjk_font_metrics(pdf),1)
            self.assertEqual(before,page.get_pixmap().samples)
            self.assertEqual(normalize_cjk_font_metrics(pdf),0)
            xref=next(x[0] for x in page.get_fonts() if 'Source' in x[3])
            _,_,_,program=pdf.extract_font(xref)
            padded=program+b'\0'*((-len(program))%4)
            self.assertEqual(sum(v[0] for v in struct.iter_unpack('>I',padded))&0xffffffff,0xb1b0afba)
            tables={}
            for i in range(struct.unpack_from('>H',program,4)[0]):
                tag,_,offset,length=struct.unpack_from('>4sIII',program,12+16*i)
                tables[tag]=(offset,length)
                if tag not in (b'head',b'hhea'):self.assertEqual(original[offset:offset+length],program[offset:offset+length])
            hhea=tables[b'hhea'][0];os2=tables[b'OS/2'][0]
            self.assertEqual(struct.unpack_from('>hh',program,hhea+4),struct.unpack_from('>hh',program,os2+68))
            self.assertIn('Latin formula X = 2',page.get_text())

    def test_native_latin_fonts_are_unchanged(self):
        with fitz.open() as pdf:
            page=pdf.new_page();page.insert_text((40,100),'Original names and formulas')
            before=[(pdf.xref_object(i),pdf.xref_stream(i)) for i in range(1,pdf.xref_length())]
            self.assertEqual(normalize_cjk_font_metrics(pdf),0)
            self.assertEqual(before,[(pdf.xref_object(i),pdf.xref_stream(i)) for i in range(1,pdf.xref_length())])


if __name__=='__main__':unittest.main()
