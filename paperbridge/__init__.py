"""PaperBridge: local academic PDF translation."""
import os
import sys
from pathlib import Path

# BabelDOC pins an older binding. Keep its subprocess isolated while the
# bridge/export process uses the PDF library validated for edited documents.
_export_libs=Path(__file__).resolve().parents[1]/'.runtime/export-libs'
if not os.environ.get('PAPERBRIDGE_LAYOUT_WORKER') and (_export_libs/'pymupdf').is_dir():
    sys.path.insert(0,str(_export_libs))
