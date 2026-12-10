#!/usr/bin/env python3
"""Replace one exact text label in a one-page PDF without rasterizing plots."""
import io, sys
import pdfplumber
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject
from reportlab.pdfgen import canvas

if len(sys.argv) != 5:
    raise SystemExit("usage: relabel_pdf.py INPUT.pdf OUTPUT.pdf OLD NEW")
source, target, old, new = sys.argv[1:]
with pdfplumber.open(source) as doc:
    if len(doc.pages) != 1: raise SystemExit("only one-page plot PDFs are supported")
    page = doc.pages[0]; matches=[w for w in page.extract_words() if w["text"] == old]
    if len(matches) != 1: raise SystemExit(f"expected one {old!r} word, found {len(matches)}")
    word=matches[0]; width,height=page.width,page.height

packet=io.BytesIO(); c=canvas.Canvas(packet,pagesize=(width,height))
pad=1.5
# Matplotlib's extracted word box includes an 8-pt text-state offset relative
# to the page user space used by a merged ReportLab overlay.
vertical_adjust=8.0
x=word["x0"]-pad; y=height-word["bottom"]+vertical_adjust-pad
w=word["x1"]-word["x0"]+2*pad; h=word["bottom"]-word["top"]+2*pad
c.setFillColorRGB(1,1,1); c.rect(x,y,w,h,stroke=0,fill=1)
font_size=(word["bottom"]-word["top"])*0.95
c.setFillColorRGB(0,0,0); c.setFont("Helvetica",font_size)
c.drawString(word["x0"],height-word["bottom"]+vertical_adjust+0.04*font_size,new)
c.save(); packet.seek(0)

base=PdfReader(source); overlay=PdfReader(packet); writer=PdfWriter(clone_from=base)
# Remove the old searchable label as well as painting over it. Matplotlib emits
# the legend as a literal string in these assets; fail rather than silently
# retaining an obsolete acronym in the PDF text layer.
content=writer.pages[0].get_contents().get_data()
old_bytes=old.encode("ascii")
if content.count(old_bytes) != 1: raise SystemExit(f"expected one content-stream {old!r}")
stream=DecodedStreamObject(); stream.set_data(content.replace(old_bytes,b" "*len(old_bytes)))
writer.pages[0].replace_contents(stream)
writer.pages[0].merge_page(overlay.pages[0])
with open(target,"wb") as f: writer.write(f)
