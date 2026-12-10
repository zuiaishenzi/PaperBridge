"""Retain existing PDF notices and identify the AGPL PDF producer."""
def set_pdf_metadata(document,changes=None):
    fields={'title','author','subject','keywords','creator','producer','creationDate','modDate','trapped'}
    metadata={k:v for k,v in (document.metadata or {}).items() if k in fields and v is not None}
    metadata.update(changes or {})
    producer=metadata.get('producer','')
    if 'mupdf' not in producer.lower():metadata['producer']=(producer+'; ' if producer else '')+'PyMuPDF / MuPDF (AGPL-3.0)'
    document.set_metadata(metadata)
