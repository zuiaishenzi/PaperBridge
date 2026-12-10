import sys,unittest,unicodedata
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.professional_layout import fit_title_date


class TestTitleDate(unittest.TestCase):
    def pages(self,day=3):
        source=fitz.open();target=fitz.open()
        a=source.new_page(width=600,height=800);b=target.new_page(width=600,height=800)
        text=f'July {day}, 2017';width=fitz.get_text_length(text,fontsize=14)
        a.insert_text((300-width/2,240),text,fontsize=14)
        b.insert_text((290,232),'2017年7月',fontname='china-s',fontsize=9)
        b.insert_text((270,247),f'{day}日',fontname='china-s',fontsize=9)
        b.insert_text((270,285),'摘要',fontname='china-s',fontsize=11)
        return source,target

    def test_split_date_is_one_centered_line_at_original_size(self):
        a,b=self.pages()
        with a,b:
            self.assertEqual(fit_title_date(a[0],b[0]),1)
            lines=[l for block in b[0].get_text('dict')['blocks'] for l in block.get('lines',[]) if '2017' in ''.join(s['text'] for s in l['spans'])]
            self.assertEqual(len(lines),1)
            line=lines[0];self.assertEqual(unicodedata.normalize('NFKC',''.join(s['text'] for s in line['spans'])),'2017年7月3日')
            self.assertAlmostEqual((line['bbox'][0]+line['bbox'][2])/2,300,delta=.2)
            self.assertAlmostEqual(line['spans'][0]['size'],14,delta=.01)
            self.assertEqual(b[0].get_text().count('摘要'),1)

    def test_invalid_date_and_conflicting_neighbor_are_not_rewritten(self):
        a,b=self.pages(day=32)
        with a,b:self.assertEqual(fit_title_date(a[0],b[0]),0)
        a,b=self.pages()
        with a,b:
            b[0].insert_text((260,240),'Neighbor',fontsize=12)
            self.assertEqual(fit_title_date(a[0],b[0]),0)

    def test_different_calendar_value_is_not_silently_replaced(self):
        a,b=self.pages()
        with a,b:
            a[0].add_redact_annot(a[0].rect);a[0].apply_redactions()
            a[0].insert_text((270,240),'July 4, 2017',fontsize=14)
            self.assertEqual(fit_title_date(a[0],b[0]),0)


if __name__=='__main__':unittest.main()
