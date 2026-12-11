"""Rejoin native glyph fragments only when they match a complete source line."""
import copy
import re
import unicodedata
import pymupdf as fitz
from .prose_detection import has_english_prose


def key(text):
    text=re.sub(r'\(cid:\d+\)','',text or '')
    return re.sub(r'\W+','',unicodedata.normalize('NFKC',text)).lower()


def chars_in(paragraph):
    for comp in paragraph.pdf_paragraph_composition:
        if comp.pdf_line:yield from comp.pdf_line.pdf_character
        elif comp.pdf_character:yield comp.pdf_character


def protect_url_line(paragraph,styler):
    """A standalone resource URL is native text, never translatable prose."""
    from babeldoc.format.pdf.document_il import il_version_1 as il
    from .native_vectors import native_chars
    if not re.fullmatch(r'\s*(?:[•●*\-]\s*)?(?:https?://|www\.)\S+\s*',paragraph.unicode or '',re.I):return 0
    if any(c.pdf_formula and (c.pdf_formula.pdf_curve or c.pdf_formula.pdf_form) for c in paragraph.pdf_paragraph_composition):return 0
    chars=[char for comp in paragraph.pdf_paragraph_composition for char in native_chars(comp)]
    if not chars:return 0
    formula=il.PdfFormula(pdf_character=chars,x_offset=0,y_offset=0,x_advance=0)
    styler.update_formula_data(formula)
    paragraph.pdf_paragraph_composition=[il.PdfParagraphComposition(pdf_formula=formula)]
    paragraph.first_line_indent=False
    return 1


def rejoin_fragmented_lines(page,original,finder):
    from babeldoc.format.pdf.document_il import il_version_1 as il
    from babeldoc.format.pdf.document_il.utils.layout_helper import get_char_unicode_string
    height=original.rect.height;changed=0
    for block in original.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines',[]):
            source=''.join(s['text'] for s in line['spans'])
            if not has_english_prose(source) and not re.search(r'https?://\S+|www\.\S+',source):continue
            area=fitz.Rect(line['bbox'])+(-.5,-.5,.5,.5)
            def inside(char):
                b=char.box
                return b is not None and fitz.Point((b.x+b.x2)/2,height-(b.y+b.y2)/2) in area
            fragments=[];continuing=[]
            for paragraph in page.pdf_paragraph:
                chars=list(chars_in(paragraph))
                hits=[c for c in chars if inside(c)]
                if hits:
                    (continuing if len(hits)!=len(chars) else fragments).append((paragraph,hits))
            # A leading fragment can belong to one longer paragraph whose
            # first line was split by the layout model. Never join two bodies.
            if len(continuing)>1:continue
            loose=[c for c in page.pdf_character if inside(c)]
            if len(fragments)+len(continuing)<2 and not (continuing and loose):continue
            groups=fragments+continuing
            chars=[c for _,group in groups for c in group]+loose
            # The parser invents spacing glyphs with xobj_id=None. They do not
            # represent a second PDF object and must not block line recovery.
            if len({c.xobj_id for c in chars if (c.char_unicode or '').strip()})!=1:continue
            unique={}
            for char in chars:
                b=char.box
                unique.setdefault((char.char_unicode,round(b.x,2),round(b.y,2)),char)
            chars=sorted(unique.values(),key=lambda c:c.box.x)
            if key(get_char_unicode_string(chars))!=key(source):continue
            template=continuing[0][0] if continuing else max(fragments,key=lambda row:len(row[1]))[0]
            paragraph=copy.copy(template)
            native_line=il.PdfLine(pdf_character=chars)
            finder.update_line_data(native_line)
            replacement=il.PdfParagraphComposition(pdf_line=native_line)
            if continuing:
                compositions=[];inserted=False;blocked=False
                for comp in template.pdf_paragraph_composition:
                    owned=comp.pdf_line.pdf_character if comp.pdf_line else ([comp.pdf_character] if comp.pdf_character else [])
                    if any(inside(c) for c in owned):
                        if not all(inside(c) for c in owned):blocked=True;break
                        if not inserted:compositions.append(replacement);inserted=True
                    else:compositions.append(comp)
                if blocked or not inserted:continue
                paragraph.pdf_paragraph_composition=compositions
            else:paragraph.pdf_paragraph_composition=[replacement]
            paragraph.layout_label='plain text'
            paragraph.debug_id=(template.debug_id or '')+'-rejoined'
            finder.update_paragraph_data(paragraph,update_unicode=True)
            consumed={id(p) for p,_ in groups};first=next(i for i,p in enumerate(page.pdf_paragraph) if id(p) in consumed)
            page.pdf_paragraph=[p for p in page.pdf_paragraph if id(p) not in consumed]
            page.pdf_paragraph.insert(first,paragraph)
            loose_ids={id(c) for c in loose}
            page.pdf_character=[c for c in page.pdf_character if id(c) not in loose_ids]
            changed+=1
    return changed


def rejoin_scanned_paragraphs(page,original,finder,areas):
    """Recover OCR words left outside paragraphs, using native layout regions."""
    from babeldoc.format.pdf.document_il import il_version_1 as il
    from babeldoc.format.pdf.document_il.utils.layout_helper import get_char_unicode_string
    height=original.rect.height;changed=0
    for area in areas:
        area=fitz.Rect(area)+(-2,-2,2,2)
        def inside(char):
            b=char.box
            return b is not None and fitz.Point((b.x+b.x2)/2,height-(b.y+b.y2)/2) in area
        groups=[];blocked=False
        for paragraph in page.pdf_paragraph:
            chars=list(chars_in(paragraph));hits=[c for c in chars if inside(c)]
            if not hits:continue
            if any(not inside(c) and (c.char_unicode or '').strip() for c in chars):blocked=True;break
            groups.append((paragraph,hits))
        if blocked:continue
        loose=[c for c in page.pdf_character if inside(c)]
        if not loose and len(groups)<2:continue
        chars=[c for _,group in groups for c in group]+loose
        unique={}
        for char in chars:
            b=char.box;unique.setdefault((char.char_unicode,round(b.x,2),round(b.y,2)),char)
        lines=[]
        for char in sorted(unique.values(),key=lambda c:-((c.box.y+c.box.y2)/2)):
            middle=(char.box.y+char.box.y2)/2
            row=next((row for row in lines if abs(row[0]-middle)<max(2,(char.box.y2-char.box.y)*.4)),None)
            if row is None:row=[middle,[]];lines.append(row)
            row[1].append(char)
        text=' '.join(get_char_unicode_string(sorted(row[1],key=lambda c:c.box.x)) for row in lines)
        if not has_english_prose(text):continue
        template=groups[0][0] if groups else next(iter(page.pdf_paragraph),None)
        if template is None:continue
        paragraph=copy.copy(template);compositions=[]
        for _,line_chars in lines:
            line=il.PdfLine(pdf_character=sorted(line_chars,key=lambda c:c.box.x));finder.update_line_data(line)
            compositions.append(il.PdfParagraphComposition(pdf_line=line))
        paragraph.pdf_paragraph_composition=compositions;paragraph.layout_label='plain text';paragraph.first_line_indent=True
        paragraph.debug_id=(template.debug_id or '')+'-scan-rejoined'
        finder.update_paragraph_data(paragraph,update_unicode=True)
        consumed={id(p) for p,_ in groups};position=next((i for i,p in enumerate(page.pdf_paragraph) if id(p) in consumed),len(page.pdf_paragraph))
        page.pdf_paragraph=[p for p in page.pdf_paragraph if id(p) not in consumed];page.pdf_paragraph.insert(position,paragraph)
        ids={id(c) for c in loose};page.pdf_character=[c for c in page.pdf_character if id(c) not in ids];changed+=1
    return changed
