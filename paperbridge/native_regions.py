"""Graft native areas without selectable text outside their visible crop."""
import pymupdf as fitz


def insert_native_region(target,source,index,box):
    box=fitz.Rect(box)&source[index].rect
    if box.is_empty:return
    # A Form /BBox clips paint, but some readers still extract all text in
    # its underlying full-page Form. Remove that text before making the Form.
    with fitz.open() as clipped:
        # Form XObjects carry appearance only. Copying annotations here is
        # unnecessary and can leave native link handles tied to a closed clip.
        clipped.insert_pdf(source,from_page=index,to_page=index,links=False,annots=False)
        page=clipped[0];r=page.rect
        outside=(fitz.Rect(r.x0,r.y0,r.x1,box.y0),
                 fitz.Rect(r.x0,box.y1,r.x1,r.y1),
                 fitz.Rect(r.x0,box.y0,box.x0,box.y1),
                 fitz.Rect(box.x1,box.y0,r.x1,box.y1))
        for area in outside:
            if not area.is_empty:page.add_redact_annot(area,fill=False)
        # Retain original vector and image programs and original font glyphs.
        page.apply_redactions(images=0,graphics=0,text=0)
        target.show_pdf_page(box,clipped,0,clip=box,keep_proportion=False)
