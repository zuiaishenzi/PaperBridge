import sys,json,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.prose_detection import has_english_prose,is_formula_annotation
from paperbridge.translation_quality import prose_warnings,IncompleteTranslationError
from paperbridge.professional import finish_outputs
from paperbridge.rich_contract import validate_text
from unittest.mock import patch


class TestCompleteness(unittest.TestCase):
    def test_repeated_indexed_variables_in_equation_are_not_english_prose(self):
        equation='cos θi,j =\nPi+1,j −Pi,j\n∥Pi+1,j −Pi,j∥·\nPi−1,j −Pi,j\n∥Pi−1,j −Pi,j∥,\n(14)'
        self.assertFalse(has_english_prose(equation))
        for text in [equation+'\nwhere Pi is the contact point of the tendon.',
                     '其中变量如下：'+equation+'\nwhere Pi is the contact point.',
                     'where Pi = Pj + Pk is the position vector.',
                     'With A = B + C and D = E - F, the matrix is defined.']:
            self.assertTrue(has_english_prose(text),text)
        with fitz.open() as pdf:
            p=pdf.new_page()
            p.insert_text((30,100),'cos x = Pi + Pi + Pi + Pi - Pi - Pi - Pi - Pi',fontsize=10)
            self.assertEqual(prose_warnings(pdf,[]),[])
            p.insert_text((30,130),'where Pi is the contact point of the tendon.',fontsize=10)
            self.assertEqual(len(prose_warnings(pdf,[])),1)

    def test_native_piecewise_formula_labels_are_not_prose_failures(self):
        labels=['[ J 21 J 41 J 51 ] ,\nfor thumb (i = 1)',
                '[ J 2 i J 3 i J 4 i ] ,\nfor index and middle ﬁnger (i = 2 , 3)',
                '[ J 1 i J 3 i J 4 i J 5 i ] ,\nfor ring and little ﬁnger (i = 4 , 5)',
                ', with ∥ J ∥ F =',
                '0 . 01 × 3 . 33 × N r (N) ,\nfor N r ⩽ 90\n0 . 01 × ( 1 . 84 × N r + 135 . 2 ) (N) ,\nfor N r > 90\n(24)']
        for text in labels:self.assertTrue(is_formula_annotation(text),text)
        for text in ['for the finger angle (i = 1)','where X is the initial angle of Y = 0',
                     'for thumb','with J we obtain the matrix = X','with it = X','说明 with J = X']:
            self.assertFalse(is_formula_annotation(text),text)
        with fitz.open() as pdf:
            p=pdf.new_page()
            p.insert_text((30,100),'[ J21 J41 J51 ], for thumb (i = 1)',fontsize=10)
            self.assertEqual(prose_warnings(pdf,[]),[])
            p.insert_text((30,130),'where X is the initial angle of Y = 0',fontsize=10)
            self.assertEqual(len(prose_warnings(pdf,[])),1)

    def test_short_formula_explanation_and_mixed_output_are_not_complete(self):
        for text in ['where {v1} is the initial angle of {v2}.','be obtained as:','be 可得：','be\x03可得：',
                     'and thus from Fig. 6(b), joint angle of the DIP joint can be deduced as',
                     'Thus th输入角度 {v1} 中 link 能够 be deduced from 图6(b) as']:
            self.assertTrue(has_english_prose(text),text)
        self.assertTrue(has_english_prose('说明：precision contact geometry stiffness measurement mechanical fingertip design optimization，后接中文。'))
        for text in ['θPIP = θ30 − f1(θ1)', 'DIP/PIP MCR-hand III', '采用 PID 和 DeepSeek-V3.2 分析。',
                     'Haosen Yang a , Guowu Wei b , ∗, Lei Ren a , ∗, Zhihui Qian c , Kunyang Wang c , Haohua Xiu c , Wei Liang c',
                     '其中 F fi= (cid:10)Fxi , F yi , F zi , M xi , M yi , M zi (cid:11)，J i 为雅可比矩阵；τi = (τMCP2, τMCP1, τPIP)。',
                     '如前所述，PIP关节的 f 2 ni 4 与MCP-1关节的 f 2 ni 3 相等，有 f 2 ni3 = f 2 ni 4。利用 f 2 ni 3 求MCRA。',
                     '伺服角度θsij与角度θij之间满足f nij=0，比较θsij和θij，无接触时f nij=0，由θsij与θij求得。',
                     '邮箱 michael.leddy@yale.edu 与 aaron.dollar@yale.edu。',
                     '详情 https://www.example.org/research/robotics/original-paper.html']:
            self.assertFalse(has_english_prose(text),text)
        source='where {v1} is the initial angle of {v2}.'
        validate_text(source,'其中{v1}为{v2}的初始角度。')
        with self.assertRaises(ValueError):validate_text(source,'其中{v1} is the initial angle of {v2}。')

    def test_incomplete_export_is_blocked_without_publishing_pdf(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);source=folder/'paper.pdf';out=folder/'result'
            with fitz.open() as pdf:
                p=pdf.new_page(width=400,height=300)
                p.insert_text((30,100),'where X is the initial angle of Y.',fontsize=10)
                pdf.save(source)
            with self.assertRaises(IncompleteTranslationError):
                finish_outputs(source,source,[],{'output_dir':str(out),'mode':'both'},lambda *_:None,None)
            self.assertFalse(list(out.glob('*.pdf')))
            report=json.loads(next(out.glob('*failed.report.json')).read_text(encoding='utf-8'))
            self.assertEqual(report['status'],'failed');self.assertEqual(report['pages'],[1])
            self.assertTrue(source.exists())

    def test_engine_repair_failure_stops_before_export(self):
        from paperbridge.professional import run
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);source=folder/'paper.pdf';out=folder/'result'
            with fitz.open() as pdf:
                p=pdf.new_page();p.insert_text((30,100),'The input angle can be obtained from this equation.')
                pdf.save(source)
            result={'protected':[],'figures':0,'warnings':[{'kind':'translation','page':1,'excerpt':'untranslated sentence'}]}
            with patch('paperbridge.professional.available',return_value=True),patch('paperbridge.professional.worker',return_value=result),patch('paperbridge.professional.finish_outputs') as export:
                with self.assertRaises(IncompleteTranslationError):run(source,{'output_dir':str(out),'mode':'both'})
                export.assert_not_called()
            self.assertFalse(list(out.glob('*.pdf')))

    def test_white_mask_and_native_clipping_are_distinguished(self):
        with fitz.open() as pdf:
            p=pdf.new_page(width=400,height=300)
            p.insert_text((30,100),'这里是一段被遮挡的中文正文。',fontname='china-s',fontsize=12)
            p.draw_rect((25,80,350,110),fill=(1,1,1),color=None)
            warnings=prose_warnings(pdf,[])
            self.assertTrue(any(w.get('cause')=='occluded_text' for w in warnings))
            self.assertEqual(prose_warnings(pdf,[(0,(25,80,350,110))]),[])
            with fitz.open() as clipped:
                page=clipped.new_page(width=400,height=300)
                page.show_pdf_page(fitz.Rect(20,150,350,180),pdf,0,clip=fitz.Rect(20,150,350,180))
                self.assertEqual(prose_warnings(clipped,[]),[])


if __name__=='__main__':unittest.main()
