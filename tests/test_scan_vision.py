import copy,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pymupdf as fitz
from paperbridge.scan_vision import validate_ocr,replace_lines,refine_scan_ocr,select_model,candidate_regions,normalized_text,ocr_disagreement


def transcription():
 return {'lines':[{'text':'ρ is the mass and k is the stiffness.', 'box':[0,0,1000,300],
   'tokens':[{'text':'ρ','kind':'math','box':[0,0,40,300]},
             {'text':' is the mass and ','kind':'text','box':[40,0,500,300]},
             {'text':'k','kind':'math','box':[500,0,540,300]},
             {'text':' is the stiffness.','kind':'text','box':[540,0,1000,300]}]}]}


class ScanVisionTests(unittest.TestCase):
 def test_math_variants_are_not_folded_into_another_variable(self):
  self.assertEqual(normalized_text('ϕφϱρϑθ𝛒𝑥'),'ϕφϱρϑθ𝛒𝑥')
  self.assertEqual(normalized_text('ᵀ₁'),'T1')
 def test_math_alphabet_roundtrips_beyond_the_reproducing_paper(self):
  with fitz.open() as doc:
   p=doc.new_page()
   for index,text in enumerate(['α','β','λ','θ','φ','ψ','Ω','ρ','r','n','x','Δ','ϕ','ϱ','ϑ','ϵ','ϖ']):
    data={'lines':[{'text':text,'box':[0,0,1000,500],'tokens':[{'text':text,'kind':'math','box':[0,0,1000,500]}]}]}
    replace_lines(p,fitz.Rect(40+(index%12)*35,100+(index//12)*50,65+(index%12)*35,125+(index//12)*50),data['lines'])
   extracted=p.get_text()
   for text in ['α','β','λ','θ','φ','ψ','Ω','ρ','r','n','x','Δ','ϕ','ϱ','ϑ','ϵ','ϖ']:self.assertIn(text,extracted)

 def test_rejected_region_does_not_damage_an_already_verified_region_or_original(self):
  with tempfile.TemporaryDirectory() as directory,fitz.open() as visible:
   root=Path(directory);source=root/'source.pdf';destination=root/'refined.pdf'
   p=visible.new_page(width=600,height=800);p.insert_text((50,110),'original scan pixels',fontsize=14);png=p.get_pixmap().tobytes('png')
   with fitz.open() as doc:
    p=doc.new_page(width=600,height=800);p.insert_image(p.rect,stream=png)
    p.insert_text((50,110),'is the mass and is the stiffness.',fontsize=10,render_mode=3)
    p.insert_text((50,210),'keep this second original paragraph intact.',fontsize=10,render_mode=3);doc.save(source)
   before=source.read_bytes();bad=transcription();bad['lines'][0]['tokens'][0]['text']='\U0010ffff';bad['lines'][0]['text']='\U0010ffff is the mass and k is the stiffness.'
   outputs=iter([json.dumps(transcription()),json.dumps(bad)])
   client=SimpleNamespace(_one=lambda *args:next(outputs),_cache_path=lambda *args:root/'invalid.json',metrics={'requests':2,'cache_hits':0},close=lambda:None)
   regions=[{'box':fitz.Rect(50,100,350,140),'text':'is the mass and is the stiffness.'},{'box':fitz.Rect(50,200,350,240),'text':'is the mass and is the stiffness.'}]
   recovered=[{'page':1,'bbox':[50,100,350,112],'text':'is the mass and is the stiffness.'}]
   with patch('paperbridge.scan_vision.Translator',return_value=client),patch('paperbridge.scanned_pdf.windows_ocr',return_value={}),patch('paperbridge.scan_vision.candidate_regions',return_value=regions):
    output,info=refine_scan_ocr(source,destination,{'scan_ocr_model':'custom'},recovered,[[]])
   self.assertEqual(output,destination);self.assertEqual(info['verified'],1);self.assertEqual(len(info['warnings']),1)
   self.assertTrue(recovered[0]['vision_verified']);self.assertEqual(source.read_bytes(),before)
   with fitz.open(destination) as doc:
    text=doc[0].get_text();self.assertIn('ρ',text);self.assertIn('keep this second original paragraph intact.',text)

 def test_math_transcription_preserves_greek_and_latin_without_changing_scan_pixels(self):
  with fitz.open() as image,fitz.open() as doc:
   p=image.new_page(width=600,height=800);p.insert_text((50,120),'visible scan remains unchanged',fontsize=15)
   png=p.get_pixmap().tobytes('png');p=doc.new_page(width=600,height=800);p.insert_image(p.rect,stream=png)
   p.insert_text((50,110),'is the mass and is the stiffness.',fontsize=10,render_mode=3)
   before=p.get_pixmap().samples;lines=validate_ocr(json.dumps(transcription()),'is the mass and is the stiffness.')
   replace_lines(p,fitz.Rect(50,100,350,140),lines)
   text=p.get_text();self.assertEqual(text.count('ρ'),1);self.assertIn('k',text)
   fonts=[s['font'] for s in p.get_texttrace()]
   self.assertTrue(any('Italic' in name for name in fonts));self.assertEqual(p.get_pixmap().samples,before)

 def test_subscript_and_transpose_geometry_and_text_are_retained(self):
  data={'lines':[{'text':'The vector xᵢᵀ is defined here.', 'box':[0,0,1000,400], 'tokens':[
   {'text':'The vector ','kind':'text','box':[0,0,350,400]},
   {'text':'x','kind':'math','box':[350,80,390,400]},
   {'text':'i','kind':'math','box':[390,250,415,400]},
   {'text':'T','kind':'math','box':[390,0,420,150]},
   {'text':' is defined here.','kind':'text','box':[420,0,1000,400]}]}]}
  lines=validate_ocr(json.dumps(data),'The vector is defined here.')
  with fitz.open() as doc:
   p=doc.new_page();replace_lines(p,fitz.Rect(50,100,350,130),lines)
   chars=[(s,c) for s in p.get_texttrace() for c in s['chars']]
   x=next(c for s,c in chars if c[0]==ord('x'));i=next(c for s,c in chars if c[0]==ord('i'));t=next(c for s,c in chars if c[0]==ord('T') and 'Italic' in s['font'])
   self.assertGreater(i[3][1],t[3][1]);self.assertLess(t[3][3]-t[3][1],x[3][3]-x[3][1])

 def test_rewrite_and_invalid_math_or_geometry_are_rejected(self):
  for mutate in [lambda d:d['lines'][0].update(text='A completely invented statement.'),
                 lambda d:d['lines'][0]['tokens'][0].update(box=[-2,0,40,300]),
                 lambda d:d['lines'][0]['tokens'][0].update(text='stiffness'),
                 lambda d:d['lines'][0].update(text='� is unreadable')]:
   data=transcription();mutate(data)
   with self.assertRaises((ValueError,KeyError)):validate_ocr(json.dumps(data),'is the mass and is the stiffness.')
  with self.assertRaisesRegex(ValueError,'正文不一致'):validate_ocr(json.dumps(transcription()),'The robot was built using a completely different motor transmission system.')

 def test_auto_model_and_explicit_selection_use_only_configured_endpoint(self):
  calls=[]
  def request(*args,**kw):
   calls.append(args);return SimpleNamespace(status=200,data=json.dumps({'data':[{'id':'text-only'},{'id':'Qwen/Qwen3-VL-32B-Instruct'}]}).encode())
  client=SimpleNamespace(conf={'model':'text-only','timeout':120},url='https://api.example.com/v1/chat/completions',http_pool=SimpleNamespace(request=request))
  self.assertEqual(select_model(client,'auto'),'Qwen/Qwen3-VL-32B-Instruct');self.assertEqual(calls[0][1],'https://api.example.com/v1/models')
  self.assertIsNone(select_model(client,'off'));self.assertEqual(select_model(client,'custom-vision'),'custom-vision');self.assertEqual(len(calls),1)

 def test_disabled_review_never_opens_pdf_or_calls_provider(self):
  with patch('paperbridge.scan_vision.Translator') as client:
   path,info=refine_scan_ocr('unchanged.pdf','other.pdf',{'scan_ocr_model':'off'},[],[])
   self.assertEqual(path,'unchanged.pdf');self.assertEqual(info['regions'],0);client.assert_not_called()

 def test_definition_confusables_trigger_review_but_reference_regions_are_excluded(self):
  with fitz.open() as doc:
   p=doc.new_page(width=600,height=800);p.insert_text((50,110),'r is the mass of the tendon.',fontsize=14)
   pix=p.get_pixmap();words=[{'text':'p is the mass of the tendon.','box':[50,95,200,20],'line':0}]
   result={'width':600,'height':800,'words':words}
   self.assertEqual(len(candidate_regions(p,result,pix,[],[])),1)
   self.assertEqual(candidate_regions(p,result,pix,[],[(40,80,300,140)]),[])

 def test_correct_variables_do_not_trigger_visual_review(self):
  for text in ['ρ is the mass and k is the stiffness.','The vector x is defined here.','The coefficient α is measured.']:
   self.assertFalse(ocr_disagreement(text,text))
  self.assertTrue(ocr_disagreement('p is the mass.','ρ is the mass.'))
  self.assertTrue(ocr_disagreement('kshould be measured.','kshould be measured.'))
  with fitz.open() as doc:
   p=doc.new_page(width=600,height=800);p.insert_text((50,110),'p is the mass of the tendon.',fontsize=14)
   pix=p.get_pixmap();result={'width':600,'height':800,'words':[{'text':'p is the mass of the tendon.','box':[50,95,200,20],'line':0}]}
   with patch('paperbridge.scan_vision.missing_ink',return_value=False):
    self.assertEqual(candidate_regions(p,result,pix,[],[]),[])
    self.assertEqual(len(candidate_regions(p,result,pix,[{'page':1,'bbox':[50,95,250,115]}],[])),1)
   with patch('paperbridge.scan_vision.missing_ink',return_value=True):
    self.assertEqual(len(candidate_regions(p,result,pix,[],[])),1)

if __name__=='__main__':unittest.main()
