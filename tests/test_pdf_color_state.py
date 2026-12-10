import unittest
from paperbridge.pdf_color_state import clean_stream,dead_color_setters


class TestColorState(unittest.TestCase):
    def test_only_overwritten_generic_setters_are_removed(self):
        self.assertEqual(dead_color_setters(['CS','SCN','gs','SCN','w','S']),[1])
        self.assertEqual(dead_color_setters(['SCN','scn','RG','rg','f']),[0,1])
        self.assertEqual(dead_color_setters(['G','SCN','S']),[])
        for barrier in ('q','Q','Do','sh','Tj','TJ','S','f','INLINE_IMAGE','extension'):
            self.assertEqual(dead_color_setters(['SCN',barrier,'SCN']),[])

    def test_strings_and_inline_image_bytes_are_untouched(self):
        text=b'/Cs6 CS 0 SCN /GS2 gs .8 .8 .8 SCN 1 w S (0 SCN 1 SCN) Tj'
        clean,count=clean_stream(text)
        self.assertEqual(count,1)
        self.assertIn(b'(0 SCN 1 SCN) Tj',clean)
        self.assertIn(b'.8 .8 .8 SCN',clean)
        self.assertEqual(clean_stream(clean),(clean,0))
        image=b'BI /W 1 /H 1 /CS /RGB /BPC 8 ID \x00\x01\x02 EI'
        self.assertEqual(clean_stream(image),(image,0))

    def test_actual_spot_and_pattern_paints_are_retained(self):
        data=b'/Spot CS .5 SCN S /Pattern cs /P1 scn f'
        self.assertEqual(clean_stream(data),(data,0))
