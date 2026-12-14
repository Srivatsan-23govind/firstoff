"""Opens a finished PDF again to see what is really in it. PDFium does the reading: the same engine that shows PDFs in Chrome."""
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as raw


@dataclass
class Page:
    w: float            # mm
    h: float
    text: str
    embedded: bool      # every font the page uses is inside the file


def read(path):
    doc = pdfium.PdfDocument(str(path))
    try:
        out = []
        for page in doc:
            words = page.get_textpage()
            own = True
            for o in page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT]):
                font = raw.FPDFTextObj_GetFont(o.raw)
                own = own and raw.FPDFFont_GetIsEmbedded(font) == 1
            out.append(Page(page.get_width() * 25.4 / 72, page.get_height() * 25.4 / 72, words.get_text_range(), own))
            words.close()
            page.close()
        return out
    finally:
        doc.close()


def flat(text):
    """Text with every space and line break taken out, so wrapping does not matter."""
    return "".join(str(text).split())
