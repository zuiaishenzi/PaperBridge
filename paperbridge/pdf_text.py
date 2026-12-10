"""Reuse text geometry without repeatedly decoding embedded page images."""
import pymupdf as fitz

def fast_drawings(page):
    cached=getattr(page,'_paperbridge_drawings',None)
    if cached is None:
        cached=page.get_cdrawings()
        for path in cached:path['rect']=fitz.Rect(path['rect'])
        page._paperbridge_drawings=cached
    return cached

def text_blocks(page):
    cached=getattr(page,'_paperbridge_text_blocks',None)
    if cached is None:
        cached=page.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']
        page._paperbridge_text_blocks=cached
    return cached

def spans_in(page,box):
    rect=fitz.Rect(box)
    for block in text_blocks(page):
        if block['type']!=0 or not fitz.Rect(block['bbox']).intersects(rect):continue
        for line in block['lines']:
            for span in line['spans']:
                area=fitz.Rect(span['bbox'])
                if (area & rect).get_area()/max(area.get_area(),.001)>.5:yield span
