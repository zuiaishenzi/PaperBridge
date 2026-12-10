import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.pdf import Region,mark_references
from paperbridge.references import bibliographic
from paperbridge.prose_detection import is_author_list,has_english_prose
from paperbridge.professional_layout import author_byline_boxes

class ReferenceAuthorTests(unittest.TestCase):
 def test_springer_compact_author_initials_merged_next_column(self):
  merged='3. Bridgwater LB, Ihrke CA, Diftler MA (2012) Robonaut design. 4. Melchiorri C, Palli G (2013) Robot hands. 5. Kim WJ, Kim SN (2014) Experiments.'
  self.assertTrue(bibliographic(merged))
  rows=[Region(0,(40,60,280,450),'This is the conclusion of the paper.'),Region(0,(40,600,130,620),'References'),Region(0,(40,640,280,720),'1. Wang Y, Chen A (2024) A journal paper.'),Region(0,(310,60,560,710),merged)]
  mark_references(rows,600,0,{},(False,None,False))
  self.assertEqual(rows[0].kind,'text');self.assertTrue(all(r.kind=='reference' for r in rows[1:]))
 def test_year_and_numbered_method_are_not_a_bibliography(self):
  text='1. Method selection in 2019. 2. Experimental results. 3. Discussion and analysis.'
  self.assertFalse(bibliographic(text))
 def test_middle_dot_author_footnotes_are_not_missing_prose(self):
  names='Won Suk You1 · Young Hun Lee2 · Hyun Seok Oh2 · Gitae Kang2 · Hyouk Ryeol Choi2'
  self.assertTrue(is_author_list(names));self.assertFalse(has_english_prose(names))
  self.assertTrue(has_english_prose('The robot hand can be controlled by three motors and it is tested in this study.'))
  with fitz.open() as pdf:
   p=pdf.new_page();p.insert_text((40,70),'Design of Robotic Hands',fontsize=16)
   p.insert_text((40,100),names,fontsize=8,fontname='tiro');p.insert_text((40,145),'Abstract: The robotic hand is designed.',fontsize=10)
   boxes=author_byline_boxes(p);self.assertTrue(boxes);self.assertTrue(any('Won Suk You' in p.get_textbox(b) for b in boxes))
if __name__=='__main__':unittest.main()
