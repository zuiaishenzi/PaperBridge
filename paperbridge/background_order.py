"""Keep translated characters above their source PDF text backgrounds."""
import pymupdf as fitz


def source_backgrounds(source):
    result = {}
    with fitz.open(source) as pdf:
        for index, page in enumerate(pdf):
            text = page.get_texttrace()
            boxes = []
            for drawing in page.get_drawings():
                if (drawing.get('fill') != (1., 1., 1.) or
                        drawing.get('fill_opacity', 1) != 1 or drawing.get('color') is not None):
                    continue
                items = drawing['items']
                if len(items) != 1 or items[0][0] != 're':
                    continue
                box = drawing['rect']
                # A foreground whiteout without later text is not a background.
                if any(span['seqno'] > drawing['seqno'] and
                       fitz.Rect(span['bbox']).intersects(box) for span in text):
                    boxes.append(tuple(box))
            result[index] = (page.rect.height, boxes)
    return result


def repair_background_order(units, height, backgrounds):
    def rectangle(box):
        return fitz.Rect(box.x, height - box.y2, box.x2, height - box.y)

    masks = []
    for unit in units:
        curve = getattr(unit, 'curve', None)
        if curve is None or curve.box is None:
            continue
        box = rectangle(curve.box)
        if any(max(abs(a-b) for a, b in zip(box, source)) < .35 for source in backgrounds):
            masks.append((unit, box))
    changed = 0
    for unit in units:
        char = getattr(unit, 'char', None)
        if char is None or char.box is None:
            continue
        box = rectangle(char.box)
        order = unit.render_order
        for mask, area in masks:
            if unit.xobj_id == mask.xobj_id and box.intersects(area):
                order = max(order, mask.render_order + 1)
        if order != unit.render_order:
            unit.render_order = order
            changed += 1
    return changed


def install_background_repair(source, state):
    from babeldoc.format.pdf.document_il.backend.pdf_creater import PDFCreater
    backgrounds = source_backgrounds(source)
    original = PDFCreater.create_render_units_for_page

    def create(self, page, translation_config):
        units = original(self, page, translation_config)
        height, boxes = backgrounds.get(page.page_number, (0, []))
        state['background_characters_reordered'] += repair_background_order(units, height, boxes)
        return units

    PDFCreater.create_render_units_for_page = create
