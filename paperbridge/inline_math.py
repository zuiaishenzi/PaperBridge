"""Keep native glyphs for inline definitions split between text and math runs."""
import re
import statistics
import copy
from .prose_detection import has_english_prose,CONNECTORS

MATH_WORDS={'sin','cos','tan','cot','arcsin','arccos','arctan','log','ln','exp','max','min','lim','det'}


def protect_inline_definitions(paragraph,styler):
    from babeldoc.format.pdf.document_il import il_version_1 as il
    from babeldoc.format.pdf.document_il.utils.layout_helper import get_char_unicode_string
    if not has_english_prose(paragraph.unicode):return 0
    comps=paragraph.pdf_paragraph_composition
    def native(comp):
        if comp.pdf_formula:
            if comp.pdf_formula.pdf_curve or comp.pdf_formula.pdf_form:return None
            return comp.pdf_formula.pdf_character
        if comp.pdf_line:return comp.pdf_line.pdf_character
        if comp.pdf_same_style_characters:return comp.pdf_same_style_characters.pdf_character
        if comp.pdf_character:return [comp.pdf_character]
        return None
    groups=[native(c) for c in comps]
    texts=[get_char_unicode_string(chars).strip() if chars is not None else '' for chars in groups]
    all_chars=[c for group in groups if group is not None for c in group]
    if not all_chars:return 0
    body_size=getattr(paragraph.pdf_style,'font_size',None) or statistics.median(c.pdf_style.font_size for c in all_chars)
    def mathematical(index):
        chars=groups[index];text=texts[index]
        if chars is None:return False
        if comps[index].pdf_formula:return True
        if text=='.':
            return (index>0 and index+1<len(texts) and texts[index-1][-1:].isdigit() and texts[index+1][:1].isdigit())
        if text.lower() in MATH_WORDS:return True
        if re.fullmatch('[A-Za-z]',text):return True
        if re.fullmatch('[A-Z]{2,4}',text):return True
        # Subscript clusters such as ji/ni/sij were previously sent to the
        # language model as prose, splitting the surrounding native formula.
        letters=[c for c in chars if re.fullmatch('[A-Za-z]',c.char_unicode or '')]
        if (letters and not re.search('[\u4e00-\u9fff]',text) and
                not any(w.lower() in CONNECTORS for w in re.findall('[A-Za-z]+',text)) and
                all(c.char_unicode.isupper() or c.pdf_style.font_size<=body_size*.85 for c in letters)):
            return True
        return not re.search('[A-Za-z\u4e00-\u9fff]',text)
    result=[];pending=[];changed=0
    def flush():
        nonlocal changed
        chars=[char for index in pending for char in groups[index]]
        text=get_char_unicode_string(chars)
        # A complete definition needs an actual relation; units, labels, and
        # ordinary isolated symbols retain their existing representation.
        if len(pending)>1 and re.search('[=≤≥≈<>≠]',text) and any(c.char_unicode and c.char_unicode.isalnum() for c in chars):
            while chars and not (chars[0].char_unicode or '').strip():chars.pop(0)
            while chars and not (chars[-1].char_unicode or '').strip():chars.pop()
            formula=il.PdfFormula(pdf_character=chars,x_offset=0,y_offset=0,x_advance=0)
            styler.update_formula_data(formula)
            # Tall delimiter fonts can have shifted logical baselines. Anchor
            # the complete expression to its ordinary body-size glyphs.
            baselines=[c.box.y for c in chars if body_size*.9<=c.pdf_style.font_size<=body_size*1.1]
            baseline=statistics.median(baselines) if baselines else chars[0].box.y
            formula.y_offset=formula.box.y-baseline
            result.append(il.PdfParagraphComposition(pdf_formula=formula));changed+=1
        else:result.extend(comps[index] for index in pending)
        pending.clear()
    for index,comp in enumerate(comps):
        if mathematical(index):pending.append(index)
        else:flush();result.append(comp)
    flush()
    paragraph.pdf_paragraph_composition=result
    if changed and paragraph.box is not None:
        # Logical boxes of extensible delimiters can extend a full line above
        # their visible ink, placing the next translated paragraph on an equation.
        ink=[c.visual_bbox.box.y2 for c in all_chars if c.pdf_character_id is not None and (c.char_unicode or '').strip()]
        visible_top=max(ink) if ink else paragraph.box.y2
        if paragraph.box.y2-visible_top>body_size*.5:
            paragraph.box=copy.copy(paragraph.box)
            paragraph.box.y2=visible_top
    return changed
