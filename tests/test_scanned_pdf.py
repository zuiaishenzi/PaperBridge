import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
import pymupdf as fitz
from paperbridge.scanned_pdf import is_scanned,remove_scan_background,native_formula_boxes,ensure_ocr,ocr_review_warnings,word_lines
from unittest.mock import patch
from paperbridge.professional import protect_input
from paperbridge.pdf import Region,mark_references


class ScannedPdfTests(unittest.TestCase):
 def test_local_repair_ocr_only_visits_selected_pages(self):
  with tempfile.TemporaryDirectory() as directory,fitz.open() as visible:
   p=visible.new_page(width=600,height=800);p.insert_text((40,100),'Scanned page content.')
   png=p.get_pixmap().tobytes('png');root=Path(directory);source=root/'source.pdf';target=root/'ocr.pdf'
   with fitz.open() as doc:
    for _ in range(3):
     p=doc.new_page(width=600,height=800);p.insert_image(p.rect,stream=png)
    doc.save(source)
   recovered=[]
   with patch('paperbridge.scanned_pdf.windows_ocr',return_value={'width':600,'height':800,'words':[{'text':'Recovered','box':[40,80,70,20]}]}) as ocr:
    ensure_ocr(source,target,root/'cache',recovered=recovered,pages={2})
    self.assertEqual(ocr.call_count,1)
   self.assertEqual([r['page'] for r in recovered],[2])
   with fitz.open(target) as doc:
    self.assertEqual(doc[0].get_text(),'');self.assertIn('Recovered',doc[1].get_text());self.assertEqual(doc[2].get_text(),'')

 def test_native_document_never_runs_scan_ocr(self):
  with tempfile.TemporaryDirectory() as directory,fitz.open() as doc:
   root=Path(directory);source=root/'source.pdf';target=root/'ocr.pdf'
   p=doc.new_page();p.insert_text((40,100),'A normal native English paragraph about robotic fingers.');doc.save(source)
   with patch('paperbridge.scanned_pdf.windows_ocr') as ocr:
    self.assertEqual(ensure_ocr(source,target,root/'cache'),source);ocr.assert_not_called()
   self.assertFalse(target.exists())

 def test_same_ocr_line_id_does_not_merge_distinct_columns(self):
  words=[{'text':'left','line':1,'box':[20,80,40,20]},{'text':'column','line':1,'box':[65,80,50,20]},
         {'text':'right','line':1,'box':[320,80,40,20]},{'text':'column','line':1,'box':[365,80,50,20]}]
  self.assertEqual([[w['text'] for w in row] for row in word_lines(words)],[['left','column'],['right','column']])
 def test_recovered_prose_is_flagged_except_inside_native_regions(self):
  rows=[{'page':3,'bbox':[40,200,260,220],'text':'is the mass of tendon per length and stiffness'},
        {'page':7,'bbox':[310,80,550,100],'text':'The static load estimation in a tendon driven robot hand'}]
  warnings=ocr_review_warnings(rows,[(6,(300,70,560,300))]);self.assertEqual(len(warnings),1)
  self.assertEqual(warnings[0]['page'],3);self.assertEqual(warnings[0]['cause'],'scan_ocr_review')
 def test_scan_pixels_removed_but_hidden_ocr_retained_and_native_formula_reserved(self):
  with tempfile.TemporaryDirectory() as directory,fitz.open() as visible:
   p=visible.new_page(width=600,height=800);p.insert_text((50,150),'The tendon transmission system.',fontsize=14);p.insert_text((100,220),'x = y + z (1)',fontsize=14)
   png=p.get_pixmap().tobytes('png')
   with fitz.open() as scan:
    p=scan.new_page(width=600,height=800);p.insert_image(p.rect,stream=png)
    p.insert_text((50,150),'The tendon transmission system.',fontsize=14,render_mode=3)
    p.insert_text((100,220),'x = y + z (1)',fontsize=14,render_mode=3)
    self.assertTrue(is_scanned(p))
    source=Path(directory)/'source.pdf';scan.save(source)
   with fitz.open(source) as original:
    result=Path(directory)/'prepared.pdf'
    protect_input(original,[[Region(0,(95,202,260,225),kind='formula')]],result,False,[0])
   with fitz.open(result) as prepared:
    p=prepared[0];self.assertIn('tendon',p.get_text());self.assertNotIn('x =',p.get_text())
    self.assertFalse(p.get_images());self.assertGreater(min(p.get_pixmap().samples),250)
 def test_native_page_is_not_scanned(self):
  with fitz.open() as doc:
   p=doc.new_page();p.insert_text((50,100),'A normal native English paragraph about robotic fingers.')
   self.assertFalse(is_scanned(p))
 def test_formula_number_extends_native_region(self):
  with fitz.open() as doc:
   p=doc.new_page(width=600,height=800)
   layout=SimpleNamespace(names={0:'isolate_formula',1:'formula_caption'},boxes=[SimpleNamespace(cls=0,conf=.9,xyxy=(80,200,250,235)),SimpleNamespace(cls=1,conf=.8,xyxy=(280,210,300,224))])
   boxes=native_formula_boxes(layout,p);self.assertEqual(len(boxes),1);self.assertGreater(boxes[0].x1,300)
 def test_merged_right_reference_column_with_ocr_number_errors(self):
  rows=[Region(0,(40,500,150,520),'References'),Region(0,(40,530,280,650),'[1] Smith, A., Jones, B., 1994. A paper.'),
        Region(0,(310,80,550,290),'system of robot hands, 1991. [9] Lafontaine, S., Cai, K., Hunter, I.W., 1985. [lo] Paynter, H.M., 1961. [l I] Rockenbeck, W.H., 1989.')]
  mark_references(rows,600,0,{},(False,None,False));self.assertEqual(rows[-1].kind,'reference')


 def test_fragmented_author_and_year_lines_continue_reference_column(self):
  rows=[Region(0,(40,500,180,520),'References'),Region(0,(310,70,550,85),'[9] Lafontaine, S., Cai, K., and Hunter, I.W., Temperature'),Region(0,(320,86,550,125),'a conference, 1985.'),Region(0,(310,130,550,145),'[lo] Paynter, H.M., Fluid transients'),Region(0,(320,146,550,180),'Handbook, 1961.')]
  mark_references(rows,600,0,{},(False,None,False));self.assertTrue(all(r.kind=='reference' for r in rows))
 def test_image_only_scan_gets_hidden_local_ocr_and_keeps_source(self):
  with tempfile.TemporaryDirectory() as directory,fitz.open() as source:
   page=source.new_page(width=600,height=800);page.insert_text((30,100),'The tendon tension is measured with a calibrated sensor.',fontsize=15)
   png=page.get_pixmap().tobytes('png');root=Path(directory);path=root/'source.pdf';target=root/'ocr.pdf'
   with fitz.open() as scan:
    p=scan.new_page(width=600,height=800);p.insert_image(p.rect,stream=png);scan.save(path)
   before=path.read_bytes();words=[{'text':word,'box':[30+i*45,80,40,20]} for i,word in enumerate(['The','tendon','tension','is','measured','with','a','calibrated','sensor'])]
   words.append({'text':'ρ，','box':[30,120,30,20]})
   with patch('paperbridge.scanned_pdf.windows_ocr',return_value={'width':600,'height':800,'words':words}):self.assertEqual(ensure_ocr(path,target,root/'cache'),target)
   self.assertEqual(path.read_bytes(),before)
   with fitz.open(target) as doc:
    text=doc[0].get_text();self.assertIn('tendon',text);self.assertIn('ρ,',text);self.assertTrue(is_scanned(doc[0]))

 def test_incomplete_ocr_layer_is_supplemented_without_duplicate_words(self):
  with tempfile.TemporaryDirectory() as directory,fitz.open() as visible:
   p=visible.new_page(width=600,height=800)
   p.insert_text((30,100),'The tendon tension is measured with a calibrated sensor.',fontsize=15)
   p.insert_text((30,140),'The stiffness depends on length.',fontsize=15)
   png=p.get_pixmap().tobytes('png');root=Path(directory);source=root/'source.pdf';target=root/'ocr.pdf'
   with fitz.open() as scan:
    p=scan.new_page(width=600,height=800);p.insert_image(p.rect,stream=png)
    p.insert_text((30,100),'The tendon tension is measured with a calibrated sensor.',fontsize=15,render_mode=3)
    scan.save(source)
   words=[{'text':'tendon','box':[60,87,43,15]},{'text':'stiffness','box':[58,127,55,15]}]
   with patch('paperbridge.scanned_pdf.windows_ocr',return_value={'width':600,'height':800,'words':words}):ensure_ocr(source,target,root/'cache')
   with fitz.open(target) as doc:
    text=doc[0].get_text();self.assertEqual(text.count('tendon'),1);self.assertEqual(text.count('stiffness'),1)

if __name__=='__main__':unittest.main()
