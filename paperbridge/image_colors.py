"""Normalize only partially redacted image resources in a disposable PDF copy."""
import pymupdf as fitz


def prepare_image_redactions(page,zones):
    """MuPDF 1.25 pixel redaction rejects Separation/DeviceN/Lab colorspaces."""
    areas=[fitz.Rect(box) for box in zones];converted=0;seen=set()
    for image in page.get_images(full=True):
        xref=image[0]
        if not xref or xref in seen or image[5] in ('DeviceGray','DeviceRGB','DeviceCMYK'):continue
        seen.add(xref)
        placements=page.get_image_rects(xref)
        partial=any(any(box.intersects(area) for area in areas) and not any(area.contains(box) for area in areas) for box in placements)
        if not partial:continue
        pix=fitz.Pixmap(page.parent,xref)
        # Stencil masks have no color samples; keep their original mask semantics.
        if pix.colorspace is None or pix.colorspace.name in ('DeviceGray','DeviceRGB','DeviceCMYK'):continue
        rgb=fitz.Pixmap(fitz.csRGB,pix)
        if image[1] and not rgb.alpha:
            rgb=fitz.Pixmap(rgb,fitz.Pixmap(page.parent,image[1]))
        page.replace_image(xref,stream=rgb.tobytes('png'))
        converted+=1
    return converted
