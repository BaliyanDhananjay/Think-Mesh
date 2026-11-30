from io import BytesIO
from textwrap import wrap

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas


def render_pdf(markdown: str) -> bytes:
    output = BytesIO()
    canvas = Canvas(output, pagesize=A4)
    canvas.setTitle("ThinkMesh research report")
    canvas.setAuthor("ThinkMesh")
    margin, line_height = 48, 14
    top = A4[1] - margin
    position = top
    for source_line in markdown.splitlines():
        heading = source_line.startswith("#") and " " in source_line
        text = source_line.lstrip("# ") if heading else source_line
        font = "Helvetica-Bold" if heading else "Helvetica"
        size = 14 if heading else 10
        width = 60 if heading else 79
        for line in wrap(text, width=width) or [""]:
            if position < margin:
                canvas.showPage()
                position = top
            while canvas.stringWidth(line, font, size) > A4[0] - 2 * margin and size > 7:
                size -= 1
            canvas.setFont(font, size)
            canvas.drawString(margin, position, line)
            position -= line_height + (3 if heading else 0)
    canvas.save()
    return output.getvalue()
