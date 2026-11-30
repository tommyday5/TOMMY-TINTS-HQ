"""Shared artwork and typography for Tommy Tints customer PDFs."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Table, TableStyle


INK = colors.HexColor("#181b20")
MUTED = colors.HexColor("#515963")
RED = colors.HexColor("#bf1c33")
GOLD = colors.HexColor("#ecae36")
LINE = colors.HexColor("#dce0e4")
PAPER = colors.HexColor("#f3f5f6")
MARGIN = 16 * mm
BODY_WIDTH = A4[0] - 2 * MARGIN
LOGO = Path(__file__).parent / "static" / "company-logo-approved.webp"

# These fonts ship with the pinned ReportLab package. Embedding them keeps the
# PDF's spacing and glyphs consistent between the iOS viewer and desktop print.
FONT = "TommyTintsSans"
BOLD = "TommyTintsSansBold"
_font_dir = Path(reportlab.__file__).parent / "fonts"
pdfmetrics.registerFont(TTFont(FONT, str(_font_dir / "Vera.ttf")))
pdfmetrics.registerFont(TTFont(BOLD, str(_font_dir / "VeraBd.ttf")))

_body = ParagraphStyle("TT body", fontName=FONT, fontSize=9.5, leading=14, textColor=INK)
_STYLES = {
    "body": _body,
    "muted": ParagraphStyle("TT note", parent=_body, fontSize=8.1, leading=12, textColor=MUTED),
    "label": ParagraphStyle("TT label", parent=_body, fontName=BOLD, fontSize=8, leading=11,
                            textColor=MUTED, spaceAfter=3),
    "heading": ParagraphStyle("TT heading", parent=_body, fontName=BOLD, fontSize=16, leading=20,
                              spaceAfter=3, keepWithNext=True),
    "subheading": ParagraphStyle("TT subheading", parent=_body, fontName=BOLD, fontSize=10, leading=14,
                                 spaceAfter=3, keepWithNext=True),
    "value": ParagraphStyle("TT value", parent=_body, fontName=BOLD, fontSize=11, leading=15),
    "right": ParagraphStyle("TT right", parent=_body, fontName=BOLD, alignment=TA_RIGHT),
    "total": ParagraphStyle("TT total", parent=_body, fontName=BOLD, fontSize=11.5, leading=16,
                            textColor=RED, alignment=TA_RIGHT),
}


def p(text, style="body"):
    """Escape customer data before it enters ReportLab's markup parser."""
    return Paragraph(escape(str(text)).replace("\n", "<br/>"), _STYLES[style])


def metadata(fields):
    """A compact set of labelled fields at the top of a document."""
    cells = [[p(label.upper(), "label"), p(value, "value")] for label, value in fields]
    block = Table([cells], colWidths=[BODY_WIDTH / len(cells)] * len(cells), hAlign="LEFT")
    block.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
        ("LINEBELOW", (0, 0), (-1, 0), 0.7, LINE),
    ]))
    return block


def amounts(rows, *, highlight_last=False):
    """Two-column values with a distinct final amount when requested."""
    cells = []
    for i, (label, value) in enumerate(rows):
        total = highlight_last and i == len(rows) - 1
        cells.append([p(label, "value" if total else "body"), p(value, "total" if total else "right")])
    table = Table(cells, colWidths=[BODY_WIDTH * .61, BODY_WIDTH * .39], hAlign="LEFT")
    rules = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, -1), .4, LINE),
    ]
    if highlight_last:
        rules += [("BACKGROUND", (0, -1), (-1, -1), PAPER),
                  ("LINEBEFORE", (0, -1), (0, -1), 2.4, RED)]
    table.setStyle(TableStyle(rules))
    return table


@lru_cache(maxsize=1)
def _masthead_art():
    # The shield is printed at 39 mm. At 960 px it still exceeds 600 dpi, while
    # a single JPEG on the true banner colour avoids a large PDF alpha mask.
    with Image.open(LOGO) as artwork:
        artwork = artwork.convert("RGBA")
        artwork.thumbnail((960, 640), Image.Resampling.LANCZOS)
        background = Image.new("RGB", artwork.size, "#181b20")
        background.paste(artwork, mask=artwork.getchannel("A"))
        encoded = BytesIO()
        background.save(encoded, format="JPEG", quality=94, subsampling=0, optimize=True)
        return encoded.getvalue()


def build_pdf(title, story):
    """Build an A4 customer document with its approved logo on every page."""
    out = BytesIO()
    width, height = A4
    banner = 33 * mm
    frame_bottom = 19 * mm
    frame_height = height - banner - 9 * mm - frame_bottom
    logo = ImageReader(BytesIO(_masthead_art()))

    def page_art(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(INK)
        canvas.rect(0, height - banner, width, banner, stroke=0, fill=1)
        # Paired cut stripes echo the red and gold in the owner's shield.
        for left, bar, colour in ((width-10*mm, 5*mm, RED), (width-3*mm, 1.5*mm, GOLD)):
            stripe = canvas.beginPath()
            stripe.moveTo(left, height)
            stripe.lineTo(left + bar, height)
            stripe.lineTo(left + bar - 9*mm, height - banner)
            stripe.lineTo(left - 9*mm, height - banner)
            stripe.close()
            canvas.setFillColor(colour)
            canvas.drawPath(stripe, fill=1, stroke=0)
        canvas.drawImage(logo, MARGIN, height - 29.5*mm, width=39*mm, height=26*mm,
                         preserveAspectRatio=True)
        x = MARGIN + 45 * mm
        canvas.setFillColor(GOLD)
        canvas.setFont(BOLD, 9)
        canvas.drawString(x, height - 13.6*mm, "TOMMY TINTS LTD")
        canvas.setFillColor(colors.white)
        canvas.setFont(BOLD, 21)
        canvas.drawString(x, height - 23.2*mm, title)
        canvas.setFillColor(RED)
        canvas.rect(0, height - banner, width, 1.5, stroke=0, fill=1)
        canvas.setStrokeColor(LINE)
        canvas.line(MARGIN, 14.5*mm, width-MARGIN, 14.5*mm)
        canvas.setFont(FONT, 7.7)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, 9*mm, "Tommy Tints Ltd  /  " + title)
        canvas.drawRightString(width-MARGIN, 9*mm, f"Page {doc.page}")
        canvas.restoreState()

    frame = Frame(MARGIN, frame_bottom, BODY_WIDTH, frame_height, id="work",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc = BaseDocTemplate(out, pagesize=A4, invariant=True, title=f"Tommy Tints - {title}", author="Tommy Tints Ltd")
    doc.addPageTemplates(PageTemplate(id="customer", frames=[frame], onPage=page_art))
    doc.build(story)
    out.seek(0)
    return out
