import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as N

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / '.deps')]
import pymupdf as fitz
from paperbridge.background_order import repair_background_order, source_backgrounds


class TestBackgroundOrder(unittest.TestCase):
    def test_reflowed_text_is_after_all_overlapping_source_backgrounds(self):
        box = N(x=30, y=80, x2=180, y2=95)
        mask = N(curve=N(box=box), render_order=20, xobj_id=None)
        char = N(char=N(box=box), render_order=10, xobj_id=None)
        self.assertEqual(repair_background_order([char, mask], 200, [(30,105,180,120)]), 1)
        self.assertGreater(char.render_order, mask.render_order)
        self.assertEqual(mask.render_order, 20)

    def test_unrelated_graphics_and_form_streams_are_unchanged(self):
        box = N(x=30, y=80, x2=180, y2=95)
        mask = N(curve=N(box=box), render_order=20, xobj_id=1)
        char = N(char=N(box=box), render_order=10, xobj_id=2)
        self.assertEqual(repair_background_order([char, mask], 200, [(30,105,180,120)]), 0)
        char.xobj_id = 1
        self.assertEqual(repair_background_order([char, mask], 200, []), 0)
        char.render_order = 30
        self.assertEqual(repair_background_order([char, mask], 200, [(30,105,180,120)]), 0)

    def test_whiteout_without_later_text_is_not_selected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'source.pdf'
            with fitz.open() as pdf:
                page = pdf.new_page(width=300, height=300)
                page.draw_rect((20,20,200,50), color=None, fill=(1,1,1))
                page.insert_text((30,40), 'Text above its background')
                page.insert_text((30,100), 'Text intentionally hidden')
                page.draw_rect((20,80,200,110), color=None, fill=(1,1,1))
                pdf.save(path)
            self.assertEqual(source_backgrounds(path)[0][1], [(20,20,200,50)])


if __name__ == '__main__':
    unittest.main()
