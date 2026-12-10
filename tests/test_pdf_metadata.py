import unittest
import pymupdf as fitz
from paperbridge.pdf_metadata import set_pdf_metadata

class ProducerNoticeTests(unittest.TestCase):
    def test_producer_and_existing_authorship_survive_without_rendering_changes(self):
        with fitz.open() as pdf:
            page=pdf.new_page();page.insert_text((40,80),'Preserve source notices.')
            pdf.set_metadata({'author':'Original Author','producer':'Original PDF Producer'})
            pixels=page.get_pixmap().samples
            set_pdf_metadata(pdf,{'title':'Translation'})
            self.assertEqual(pdf.metadata['author'],'Original Author')
            self.assertIn('Original PDF Producer',pdf.metadata['producer']);self.assertIn('MuPDF',pdf.metadata['producer'])
            self.assertEqual(page.get_pixmap().samples,pixels)
            producer=pdf.metadata['producer'];set_pdf_metadata(pdf);self.assertEqual(pdf.metadata['producer'],producer)
    def test_existing_mupdf_notice_is_not_removed_or_duplicated(self):
        with fitz.open() as pdf:
            pdf.new_page();pdf.set_metadata({'producer':'MuPDF 1.25.2; BabelDOC'})
            set_pdf_metadata(pdf,{'creator':'PaperBridge'})
            self.assertEqual(pdf.metadata['producer'],'MuPDF 1.25.2; BabelDOC')
