import copy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as N

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paperbridge.inline_formulas import compact_inline_formulas,clone_geometry,normalize_chinese_spacing


def char(text, x, y, size=10, width=5):
    box = N(x=x,y=y,x2=x+width,y2=y+size)
    return N(char_unicode=text,box=box,visual_bbox=N(box=copy.copy(box)),
             pdf_style=N(font_size=size,font_id='native'),pdf_character_id=ord(text),advance=width)


class TestInlineFormulas(unittest.TestCase):
    def test_chinese_spacing_is_normalized_across_style_spans_but_not_math(self):
        first=N(unicode='因此 在 ');second=N(unicode='连杆 中， ');last=N(unicode=' 角度 可 求得。')
        para=N(pdf_paragraph_composition=[N(pdf_same_style_unicode_characters=first),
                                         N(pdf_same_style_unicode_characters=second),N(pdf_formula=N()),
                                         N(pdf_same_style_unicode_characters=last)])
        self.assertGreater(normalize_chinese_spacing(para),0)
        self.assertEqual(first.unicode,'因此在')
        self.assertEqual(second.unicode,'连杆中， ')
        self.assertEqual(last.unicode,' 角度可求得。')
        self.assertEqual(normalize_chinese_spacing(para),0)

    def test_original_english_space_glyph_between_chinese_spans_is_removed(self):
        left=N(unicode='随后');right=N(unicode='在连杆中')
        space=N(pdf_same_style_characters=N(pdf_character=[N(char_unicode=' ')]))
        para=N(pdf_paragraph_composition=[N(pdf_same_style_unicode_characters=left),space,N(pdf_same_style_unicode_characters=right)])
        self.assertEqual(normalize_chinese_spacing(para),1)
        self.assertEqual(len(para.pdf_paragraph_composition),2)

    def fixture(self):
        chars=[char('F',278,227),char('N',283,225,7),char('=',292,227),
               char('1',54,215),char('2',59,215),char('5',66.5,215)]
        formula=N(pdf_character=chars,pdf_curve=[],pdf_form=[],
                  box=N(x=54,y=215,x2=297,y2=237),x_offset=0,y_offset=-12,x_advance=0)
        para=N(unicode='正文中的数学表达式（{v1} N）应随正文排版。',
               pdf_paragraph_composition=[N(pdf_formula=formula)])
        return para,formula

    def test_cross_line_inline_formula_is_compact_and_decimal_retained(self):
        para,formula=self.fixture()
        original_digit=formula.pdf_character[-1]
        period=char('.',64,215,width=2.5)
        self.assertEqual(compact_inline_formulas(para,[period]),1)
        self.assertEqual(''.join(c.char_unicode for c in formula.pdf_character),'FN=12.5')
        self.assertLess(formula.box.x2-formula.box.x,60)
        self.assertLess(formula.box.y2-formula.box.y,14)
        self.assertAlmostEqual(formula.pdf_character[1].box.y-formula.pdf_character[0].box.y,-2)
        self.assertEqual(formula.pdf_character[-2].pdf_character_id,ord('.'))
        self.assertEqual(compact_inline_formulas(para,[period]),0)
        self.assertEqual(original_digit.box.x,66.5)

    def test_geometry_clone_does_not_copy_graphics_state_parents(self):
        item=char('.',10,20,width=2)
        parent=N()
        item.pdf_style.graphic_state=parent
        for _ in range(2000):
            parent.parent=N();parent=parent.parent
        cloned=clone_geometry(item)
        self.assertIs(cloned.pdf_style,item.pdf_style)
        cloned.box.x=0
        self.assertEqual(item.box.x,10)

    def test_wrapped_formula_uses_first_line_baseline_not_stale_offset(self):
        para,formula=self.fixture()
        formula.y_offset=0  # Upstream anchored the expression to the second line.
        self.assertEqual(compact_inline_formulas(para),1)
        self.assertAlmostEqual(formula.y_offset,formula.box.y-227)

    def test_display_equation_and_vector_formula_unchanged(self):
        para,formula=self.fixture();para.unicode='F_N=12.5'
        original=copy.deepcopy(formula.box)
        self.assertEqual(compact_inline_formulas(para),0)
        self.assertEqual(vars(original),vars(formula.box))
        para.unicode='这是一段包含公式的完整中文正文。';formula.pdf_curve=[N()]
        self.assertEqual(compact_inline_formulas(para),0)

    def test_missing_decimal_is_not_guessed(self):
        para,formula=self.fixture()
        self.assertEqual(compact_inline_formulas(para),1)
        self.assertEqual(''.join(c.char_unicode for c in formula.pdf_character),'FN=125')


if __name__=='__main__':unittest.main()
