"""Restore indexed vector lists before overlapping formula boxes can mix terms."""
import copy
import re
from .prose_detection import has_english_prose


def native_chars(comp):
    if comp.pdf_formula:return comp.pdf_formula.pdf_character
    native=comp.pdf_line or comp.pdf_same_style_characters
    if native:return native.pdf_character
    return [comp.pdf_character] if comp.pdf_character else []


def capture_vectors(paragraph):
    if not has_english_prose(paragraph.unicode):return None
    chars=[c for comp in paragraph.pdf_paragraph_composition for c in native_chars(comp)]
    flat=[];owners=[]
    for i,c in enumerate(chars):
        text=c.char_unicode or ''
        flat.extend(text);owners.extend([i]*len(text))
    text=''.join(flat);spans=[];consumed_until=0
    for match in re.finditer(r'[A-Z]\s*=\s*\[',text):
        if owners[match.start()]<consumed_until:continue
        depth=1;end=match.end()
        while end<len(text) and depth:
            if text[end]=='[':depth+=1
            elif text[end]==']':depth-=1
            end+=1
        if depth or not re.search(r'\.(?:\s*\.){2}|[…⋯]',text[match.end():end]):continue
        # This repair is for row-vector entries, not true multi-row matrices.
        body_size=chars[owners[match.start()]].pdf_style.font_size
        entries=chars[owners[match.end()]:owners[end-1]]
        baselines=[c.box.y for c in entries if (c.char_unicode or '').isalnum() and c.pdf_style.font_size>=body_size*.9]
        if ';' in text[match.end():end] or not baselines or max(baselines)-min(baselines)>body_size*.3:continue
        last=owners[end-1]+1
        # Include the outer transpose, but never the T in the following prose.
        next_char=last
        while next_char<len(chars) and not (chars[next_char].char_unicode or '').strip():next_char+=1
        if next_char<len(chars) and chars[next_char].char_unicode=='T':
            transpose=chars[next_char];bracket=chars[last-1]
            if (transpose.pdf_style.font_size<bracket.pdf_style.font_size*.9 or
                    transpose.box.y>bracket.box.y+bracket.pdf_style.font_size*.1):last=next_char+1
        spans.append(chars[owners[match.start()]:last])
        consumed_until=last
    return {'spans':spans,'order':{id(c):i for i,c in enumerate(chars)}} if spans else None


def restore_vectors(paragraph,captured,styler):
    if not captured:return 0
    spans=captured['spans'];source_order=captured['order']
    from babeldoc.format.pdf.document_il import il_version_1 as il
    selected={id(c) for chars in spans for c in chars}
    for comp in paragraph.pdf_paragraph_composition:
        if comp.pdf_formula and (comp.pdf_formula.pdf_curve or comp.pdf_formula.pdf_form):
            if any(id(c) in selected for c in native_chars(comp)):return 0
    # Source positions, rather than merged formula boxes, own each native glyph.
    items=[]
    for comp in paragraph.pdf_paragraph_composition:
        groups=[];pending=[]
        for c in native_chars(comp):
            if id(c) in selected:
                if pending:groups.append(pending);pending=[]
            else:
                if pending and source_order.get(id(c),0)>source_order.get(id(pending[-1]),0)+1:
                    groups.append(pending);pending=[]
                pending.append(c)
        if pending:groups.append(pending)
        for chars in groups:
            new=copy.copy(comp)
            if comp.pdf_formula:
                new.pdf_formula=copy.copy(comp.pdf_formula);new.pdf_formula.pdf_character=chars
                styler.update_formula_data(new.pdf_formula)
            elif comp.pdf_line:
                new.pdf_line=copy.copy(comp.pdf_line);new.pdf_line.pdf_character=chars
            elif comp.pdf_same_style_characters:
                new.pdf_same_style_characters=copy.copy(comp.pdf_same_style_characters);new.pdf_same_style_characters.pdf_character=chars
            items.append((min((source_order[id(c)] for c in chars if id(c) in source_order),default=len(source_order)),new))
    for chars in spans:
        formula=il.PdfFormula(pdf_character=list(chars),x_offset=0,y_offset=0,x_advance=0)
        styler.update_formula_data(formula)
        # For wrapped definitions the first base glyph anchors the first line.
        size=chars[0].pdf_style.font_size
        baseline=next(c.box.y for c in chars if c.pdf_style.font_size>=size*.9)
        formula.y_offset=formula.box.y-baseline
        items.append((source_order[id(chars[0])],il.PdfParagraphComposition(pdf_formula=formula)))
    paragraph.pdf_paragraph_composition=[c for _,c in sorted(items,key=lambda row:row[0])]
    return len(spans)
