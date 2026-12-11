"""Compact a short inline expression that wrapped across source prose lines."""
import copy
import re
import statistics
import unicodedata


def normalize_scanned_body_sizes(paragraph,body_size):
    """OCR word-box heights are not meaningful Chinese typographic emphasis."""
    if paragraph.layout_label not in ('plain text','text','paragraph') or not 4<=body_size<=24:return 0
    runs=[c.pdf_same_style_unicode_characters for c in paragraph.pdf_paragraph_composition
          if getattr(c,'pdf_same_style_unicode_characters',None) is not None]
    runs=[r for r in runs if r.pdf_style and re.search('[\u4e00-\u9fff，。；：！？、（）【】《》]',r.unicode or '')]
    if sum(len(re.findall('[\u4e00-\u9fff]',r.unicode or '')) for r in runs)<12:return 0
    sizes=[r.pdf_style.font_size for r in runs if r.pdf_style.font_size and r.pdf_style.font_size>0]
    # Leave deliberate uniform small print and normal emphasis alone. Only
    # repair the large within-paragraph spread characteristic of OCR boxes.
    if not sizes or max(sizes)/min(sizes)<1.4:return 0
    for run in runs:
        run.pdf_style=copy.copy(run.pdf_style);run.pdf_style.font_size=body_size
    return len(runs)


def normalize_chinese_spacing(paragraph):
    """Remove English word spacing between translated Chinese style spans."""
    fields=[];native_spaces=[];parts=[];position=0
    for comp in paragraph.pdf_paragraph_composition:
        text=getattr(comp,'pdf_same_style_unicode_characters',None)
        if text is not None:
            value=text.unicode or ''
            fields.append((text,value,position));parts.append(value);position+=len(value)
        else:
            native=getattr(comp,'pdf_same_style_characters',None) or getattr(comp,'pdf_line',None)
            char=getattr(comp,'pdf_character',None)
            chars=native.pdf_character if native is not None else ([char] if char is not None else [])
            if chars and all((c.char_unicode or '').isspace() for c in chars):
                value=''.join(c.char_unicode for c in chars)
                native_spaces.append((comp,value,position));parts.append(value);position+=len(value)
            else:
                parts.append('\ufffc');position+=1  # Native math is a visible barrier.
    flat=''.join(parts)
    punctuation='\u4e00-\u9fff，。；：！？、（）【】《》'
    removed={i for match in re.finditer(r'(?<=['+punctuation+r'])\s+(?=['+punctuation+r'])',flat)
             for i in range(match.start(),match.end())}
    for field,value,start in fields:
        field.unicode=''.join(c for i,c in enumerate(value,start) if i not in removed)
    dropped={id(comp) for comp,value,start in native_spaces if all(i in removed for i in range(start,start+len(value)))}
    if dropped:paragraph.pdf_paragraph_composition=[c for c in paragraph.pdf_paragraph_composition if id(c) not in dropped]
    return len(removed)


def clone_geometry(char):
    # Parser characters may retain deeply nested graphics-state parents. Only
    # geometry is edited here; retain the native font and glyph metadata.
    result = copy.copy(char)
    result.box = copy.copy(char.box)
    result.visual_bbox = copy.copy(char.visual_bbox)
    result.visual_bbox.box = copy.copy(char.visual_bbox.box)
    return result


def is_digit(char):
    return unicodedata.normalize('NFKC', char.char_unicode or '').isdigit()


def restore_decimal_points(chars, periods):
    restored = []
    for char in chars:
        if restored and is_digit(restored[-1]) and is_digit(char):
            left = restored[-1]
            size = max(left.pdf_style.font_size, char.pdf_style.font_size)
            for period in periods:
                if (period.char_unicode == '.' and
                        period.pdf_style.font_id == char.pdf_style.font_id == left.pdf_style.font_id and
                        abs(period.box.y - char.box.y) < size * .15 and
                        abs(left.box.y - char.box.y) < size * .15 and
                        left.box.x2 - .2 <= period.box.x < period.box.x2 <= char.box.x + .2):
                    restored.append(clone_geometry(period))
                    break
        restored.append(char)
    return restored


def compact_inline_formulas(paragraph, periods=()):
    # Display equations and matrices must keep their two-dimensional layout.
    prose = paragraph.unicode or ''
    if len(re.findall('[\u4e00-\u9fff]', prose)) < 8:
        return 0
    changed = 0
    for composition in paragraph.pdf_paragraph_composition:
        formula = composition.pdf_formula
        if formula is None or formula.pdf_curve or formula.pdf_form:
            continue
        chars = formula.pdf_character
        if not 3 <= len(chars) <= 80:
            continue
        size = max(c.pdf_style.font_size for c in chars)
        breaks = [i for i in range(1, len(chars))
                  if chars[i].box.x < chars[i-1].box.x - size * 3 and
                  size * .75 < chars[i-1].box.y - chars[i].box.y < size * 1.8]
        if len(breaks) != 1 or formula.box.x2 - formula.box.x < size * 10:
            continue
        # Use native source characters, including any decimal point lost when
        # upstream split and remerged the formula. No numeric value is inferred.
        chars = restore_decimal_points([clone_geometry(c) for c in chars], periods)
        split = next(i for i in range(1, len(chars))
                     if chars[i].box.x < chars[i-1].box.x - size * 3)
        before, after = chars[:split], chars[split:]
        before_size = max(c.pdf_style.font_size for c in before)
        after_size = max(c.pdf_style.font_size for c in after)
        baseline_before = statistics.median(c.box.y for c in before if c.pdf_style.font_size >= before_size * .9)
        baseline_after = statistics.median(c.box.y for c in after if c.pdf_style.font_size >= after_size * .9)
        dx = max(c.box.x2 for c in before) - after[0].box.x
        dy = baseline_before - baseline_after
        for char in after:
            for box in (char.box, char.visual_bbox.box):
                box.x += dx; box.x2 += dx
                box.y += dy; box.y2 += dy
        formula.pdf_character = chars
        formula.box = copy.copy(formula.box)
        boxes = [c.visual_bbox.box for c in chars if not (c.char_unicode or '').isspace()]
        formula.box.x = min(b.x for b in boxes)
        formula.box.y = min(b.y for b in boxes)
        formula.box.x2 = max(b.x2 for b in boxes)
        formula.box.y2 = max(b.y2 for b in boxes)
        # A wrapped expression may have been anchored to prose on its second
        # source line. Re-anchor to its first base glyph after joining the lines.
        formula.y_offset = formula.box.y - baseline_before
        changed += 1
    return changed
