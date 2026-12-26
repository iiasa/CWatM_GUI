"""
What the plugins that write a **Word report** from CWatM's csv tables share (*Report export*,
*Low flow analysis*): the csv reader, the look of the Plotly figures and their drawing, and
the ``.docx`` writer. It is part of the GUI - not of one of those plugins - so each of them can
be uninstalled without breaking the other. A plugin inside the GUI imports it with
``from src.gui.plugin_api import report_tools``.

**Standard library only, no Qt**: a .docx is a zip of XML parts (no python-docx); the figures
are plain dicts, drawn by the GUI's own plotly.js (``api.render_figure`` - no kaleido).
"""

import datetime
import fnmatch
import io
import os
import re
import struct
import zipfile
from xml.sax.saxutils import escape

from .api import PluginError

PAGE = 1000                  # lines per read_output call
DPI = 220                    # of the figures' PNGs
FIG_WIDTH_CM = 16.5


# --------------------------------------------------------------------------- the csv tables

def read_lines(api, name):
    lines, start = [], 0
    while True:
        part = api.read_output(name, max_rows=PAGE, start=start)
        lines += part["lines"]
        start += len(part["lines"])
        if not part["lines"] or start >= part["lines_total"]:
            return lines


def pick_discharge_table(names):
    """A discharge*.csv - daily first."""
    hits = [n for n in names if fnmatch.fnmatch(n.lower(), "discharge*.csv")]
    daily = [n for n in hits if "daily" in n.lower()]
    return (daily or hits or [None])[0]


def parse_table(lines):
    """A CWatM csv table (a title line, ``xloc``, ``yloc``, ``Date,<columns>``, rows) as
    ``{"columns", "lon", "lat", "dates" (datetime.date), "rows" (lists of float/None)}``."""
    head, body = {}, None
    for n, line in enumerate(lines[:10]):
        cells = [c.strip() for c in line.split(",")]
        key = cells[0].lower()
        if key in ("xloc", "yloc"):
            head[key] = cells[1:]
        elif key == "date":
            head["columns"] = cells[1:]
            body = n + 1
            break
    if body is None:
        return None
    columns = head["columns"]
    while columns and not columns[-1]:
        columns = columns[:-1]
    dates, rows = [], []
    for line in lines[body:]:
        cells = [c.strip() for c in line.split(",")]
        date = _date(cells[0]) if cells and cells[0] else None
        if date is None:
            continue
        dates.append(date)
        rows.append([_float(cells[i + 1]) if i + 1 < len(cells) else None
                     for i in range(len(columns))])
    pad = [""] * len(columns)
    return {"columns": columns, "lon": (head.get("xloc") or pad) + pad,
            "lat": (head.get("yloc") or pad) + pad, "dates": dates, "rows": rows}


def _date(text):
    for sep in ("/", "-", "."):
        parts = text.split(sep)
        if len(parts) == 3 and all(p.strip().isdigit() for p in parts):
            a, b, c = (int(p) for p in parts)
            y, m, d = (a, b, c) if a > 31 else (c, b, a)       # yyyy-mm-dd or dd/mm/yyyy
            try:
                return datetime.date(y, m, d)
            except ValueError:
                return None
    return None


def _float(text):
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value == value else None


def step_word(dates):
    if len(dates) < 2:
        return "single"
    days = (dates[-1] - dates[0]).days / (len(dates) - 1)
    if days > 300:
        return "annual"
    return "monthly" if days > 25 else "daily"


def _steps_per_year(word):
    return {"daily": 365, "monthly": 12, "annual": 1}.get(word, 1)


# --------------------------------------------------------------------------- figures

FIG_W = 820                  # CSS pixels of a figure; placed FIG_WIDTH_CM wide in Word


def axis(**extra):
    out = {"showgrid": True, "gridcolor": "#e6e6e6", "zeroline": False,
            "linecolor": "#9a9a9a", "showline": True, "ticks": "outside",
            "tickcolor": "#9a9a9a", "ticklen": 4, "automargin": True}
    out.update(extra)
    return out


def layout(height, **extra):
    out = {"width": FIG_W, "height": height, "paper_bgcolor": "white",
              "plot_bgcolor": "white",
              "font": {"family": "Calibri, Carlito, Arial, sans-serif", "size": 13,
                       "color": "#333333"},
              "margin": {"l": 70, "r": 20, "t": 40, "b": 50},
              "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                         "font": {"size": 12}},
              "xaxis": axis(), "yaxis": axis()}
    out.update(extra)
    return out


def figure_drawer(api):
    """``draw(figure dict) -> PNG bytes`` through the GUI's plotly.js."""
    def draw(figure):
        size = figure.get("layout") or {}
        try:
            return api.render_figure(figure, width=size.get("width", FIG_W),
                                     height=size.get("height", 320), dpi=DPI)
        except PluginError as exc:
            raise RuntimeError(f"a figure could not be drawn: {exc.message or exc.code}") \
                from None
    return draw


def save_docx(folder, data, out_name="cwatm_report.docx"):
    """Write the report; when that file is open in Word (locked), the next free
    ``<name>_<n>.docx``. Returns the file name."""
    stem, ext = os.path.splitext(out_name)
    last = None
    for n in range(1, 50):
        name = out_name if n == 1 else f"{stem}_{n}{ext}"
        try:
            with open(os.path.join(folder, name), "wb") as fh:
                fh.write(data)
            return name
        except PermissionError as exc:          # open in Word: try the next name
            last = exc
    raise last or OSError("no file name free")


# --------------------------------------------------------------------------- .docx writer

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_EMU_PER_CM = 360000
_TWIPS_PER_CM = 567
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _text(value):
    return escape(_BAD_XML.sub("", str(value)))


def png_size(data):
    """(width, height) in pixels of a PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    return struct.unpack(">II", data[16:24])


class Docx:
    """A small Word document: styled paragraphs, tables, PNG pictures, a page footer."""

    def __init__(self, footer="CWatM run report"):
        self.footer = footer
        self.body = []
        self.images = []                 # PNG bytes; rId = "rIdImg<n>"
        self.figures = 0
        self.tables = 0

    # -- content
    def paragraph(self, text, style=None, align=None, bold=False):
        ppr = ""
        if style or align:
            ppr = ("<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "")
                   + (f'<w:jc w:val="{align}"/>' if align else "") + "</w:pPr>")
        self.body.append(f"<w:p>{ppr}{self._run(text, bold=bold)}</w:p>")

    def heading(self, text, level):
        self.paragraph(text, style=f"Heading{level}")

    def rich(self, text, style=None, bullet=False):
        """One paragraph with **bold** parts (the only inline Markdown kept; `code`
        and *italic* markers are dropped)."""
        runs = []
        for k, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
            part = part.replace("`", "")
            part = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", part)
            if part:
                runs.append(self._run(part, bold=k % 2 == 1))
        if bullet:
            runs.insert(0, "<w:r><w:t>•</w:t></w:r><w:r><w:tab/></w:r>")
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        self.body.append(f"<w:p>{ppr}{''.join(runs)}</w:p>")

    def markdown(self, text):
        """Claude's Markdown answer: ``#``-headings -> Heading 2, ``-``/``*``/``1.`` items
        -> bullet paragraphs, the rest -> paragraphs (lines joined), ``**bold**`` kept."""
        para = []

        def flush():
            if para:
                self.rich(" ".join(para))
                para.clear()
        for raw in text.split("\n"):
            line = raw.strip()
            if not line or line in ("---", "***"):
                flush()
            elif line.startswith("#"):
                flush()
                self.paragraph(line.lstrip("#").strip().replace("**", ""), style="Heading2")
            elif re.match(r"^([-*•]|\d+[.)])\s+", line):
                flush()
                self.rich(re.sub(r"^([-*•]|\d+[.)])\s+", "", line),
                          style="ListBullet", bullet=True)
            else:
                para.append(line)
        flush()

    def image(self, png, width_cm, caption=None):
        w, h = png_size(png)
        self.images.append(png)
        n = len(self.images)
        cx = int(width_cm * _EMU_PER_CM)
        cy = int(cx * h / w)
        self.body.append(
            '<w:p><w:pPr><w:pStyle w:val="Figure"/></w:pPr><w:r><w:drawing>'
            '<wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="Figure {n}"/>'
            '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/>'
            '</wp:cNvGraphicFramePr><a:graphic><a:graphicData '
            'uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
            f'<pic:nvPicPr><pic:cNvPr id="{n}" name="image{n}.png"/><pic:cNvPicPr/>'
            f'</pic:nvPicPr><pic:blipFill><a:blip r:embed="rIdImg{n}"/><a:stretch>'
            '<a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm>'
            f'<a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
            '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')
        if caption:
            self.figures += 1
            self.body.append('<w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr>'
                             + self._run(f"Figure {self.figures}: ", bold=True)
                             + self._run(caption) + "</w:p>")

    def table(self, header, rows, widths=None, align=None, font_pt=9, caption=None):
        ncol = len(header)
        widths = widths or [17.0 / ncol] * ncol
        twips = [int(w * _TWIPS_PER_CM) for w in widths]
        align = align or "l" * ncol
        out = ['<w:tbl><w:tblPr><w:tblStyle w:val="ReportTable"/>'
               f'<w:tblW w:w="{sum(twips)}" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
               '<w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="0" '
               'w:lastColumn="0" w:noHBand="0" w:noVBand="1"/></w:tblPr><w:tblGrid>']
        out += [f'<w:gridCol w:w="{t}"/>' for t in twips]
        out.append("</w:tblGrid>")
        out.append(self._row(header, twips, "l" * ncol, font_pt, header=True))
        for k, row in enumerate(rows):
            out.append(self._row(row, twips, align, font_pt, shade=k % 2 == 1))
        out.append("</w:tbl>")
        self.body.append("".join(out))
        if caption:
            self.tables += 1
            self.body.append('<w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr>'
                             + self._run(f"Table {self.tables}: ", bold=True)
                             + self._run(caption) + "</w:p>")
        else:
            self.body.append('<w:p><w:pPr><w:pStyle w:val="AfterTable"/></w:pPr></w:p>')

    # -- pieces
    @staticmethod
    def _run(text, bold=False, size=None, colour=None):
        rpr = ""
        if bold or size or colour:
            rpr = ("<w:rPr>" + ("<w:b/>" if bold else "")
                   + (f'<w:color w:val="{colour}"/>' if colour else "")
                   + (f'<w:sz w:val="{int(size * 2)}"/><w:szCs w:val="{int(size * 2)}"/>'
                      if size else "") + "</w:rPr>")
        return f'<w:r>{rpr}<w:t xml:space="preserve">{_text(text)}</w:t></w:r>'

    def _row(self, cells, twips, align, font_pt, header=False, shade=False):
        out = ["<w:tr>" + ("<w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>" if header
                           else "<w:trPr><w:cantSplit/></w:trPr>")]
        fill = "DCE6F2" if header else ("F5F8FC" if shade else None)
        for k, cell in enumerate(cells):
            jc = "right" if align[k] == "r" else "left"
            out.append(f'<w:tc><w:tcPr><w:tcW w:w="{twips[k]}" w:type="dxa"/>'
                       + (f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>'
                          if fill else "")
                       + '</w:tcPr><w:p><w:pPr><w:spacing w:before="0" w:after="0" '
                       f'w:line="240" w:lineRule="auto"/><w:jc w:val="{jc}"/></w:pPr>'
                       + self._run(cell, bold=header, size=font_pt,
                                   colour="1F3864" if header else None)
                       + "</w:p></w:tc>")
        out.append("</w:tr>")
        return "".join(out)

    # -- the package
    def save(self, title="CWatM run report"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", _CONTENT_TYPES)
            z.writestr("_rels/.rels", _ROOT_RELS)
            z.writestr("docProps/core.xml", _core(title))
            z.writestr("word/styles.xml", _STYLES)
            z.writestr("word/footer1.xml", _FOOTER.replace("@@", _text(self.footer)))
            rels = [f'<Relationship Id="rIdStyles" Type="{_REL}/styles" '
                    'Target="styles.xml"/>',
                    f'<Relationship Id="rIdFooter" Type="{_REL}/footer" '
                    'Target="footer1.xml"/>']
            for n, png in enumerate(self.images, 1):
                z.writestr(f"word/media/image{n}.png", png)
                rels.append(f'<Relationship Id="rIdImg{n}" Type="{_REL}/image" '
                            f'Target="media/image{n}.png"/>')
            z.writestr("word/_rels/document.xml.rels",
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       f'<Relationships xmlns="{_PKG}">' + "".join(rels)
                       + "</Relationships>")
            z.writestr("word/document.xml", self._document())
        return buf.getvalue()

    def _document(self):
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document xmlns:w="{_W}" xmlns:r="{_R}" '
                'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/'
                'wordprocessingDrawing" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                "<w:body>" + "".join(self.body)
                + '<w:sectPr><w:footerReference w:type="default" r:id="rIdFooter"/>'
                '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1304" w:right="1134" '
                'w:bottom="1134" w:left="1134" w:header="709" w:footer="510" '
                'w:gutter="0"/></w:sectPr></w:body></w:document>')


def _core(title):
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
            'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{_text(title)}</dc:title><dc:creator>CWatM GUI</dc:creator>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>'
            "</cp:coreProperties>")


_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Default Extension="png" ContentType="image/png"/>'
    '<Override PartName="/word/document.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/word/footer1.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
    '<Override PartName="/docProps/core.xml" '
    'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    "</Types>")

_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<Relationships xmlns="{_PKG}">'
    f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
    'relationships/metadata/core-properties" Target="docProps/core.xml"/>'
    "</Relationships>")

_FOOTER = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:ftr xmlns:w="{_W}"><w:p><w:pPr><w:pStyle w:val="Footer"/></w:pPr>'
    '<w:r><w:t xml:space="preserve">@@  ·  page </w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>')


def _pstyle(style_id, name, ppr="", rpr="", based="Normal", nxt="Normal", outline=None):
    return (f'<w:style w:type="paragraph" w:styleId="{style_id}"><w:name w:val="{name}"/>'
            f'<w:basedOn w:val="{based}"/><w:next w:val="{nxt}"/><w:qFormat/>'
            "<w:pPr>" + ppr + (f'<w:outlineLvl w:val="{outline}"/>' if outline is not None
                               else "") + "</w:pPr>"
            f"<w:rPr>{rpr}</w:rPr></w:style>")


_LIGHT = '<w:rFonts w:ascii="Calibri Light" w:hAnsi="Calibri Light" w:cs="Calibri Light"/>'
_BORDER = 'w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"'
_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:styles xmlns:w="{_W}"><w:docDefaults><w:rPrDefault><w:rPr>'
    '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" w:cs="Calibri"/>'
    '<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/>'
    "</w:pPr></w:pPrDefault></w:docDefaults>"
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    "<w:qFormat/></w:style>"
    + _pstyle("Title", "Title", '<w:spacing w:before="1200" w:after="80"/>',
              _LIGHT + '<w:color w:val="1F3864"/><w:sz w:val="56"/><w:szCs w:val="56"/>')
    + _pstyle("Subtitle", "Subtitle", '<w:spacing w:after="160"/>',
              _LIGHT + '<w:color w:val="1F5FA8"/><w:sz w:val="32"/><w:szCs w:val="32"/>')
    + _pstyle("Heading1", "heading 1",
              '<w:keepNext/><w:keepLines/><w:spacing w:before="480" w:after="160"/>'
              '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="A9C4E8"/>'
              "</w:pBdr>",
              _LIGHT + '<w:color w:val="1F3864"/><w:sz w:val="34"/><w:szCs w:val="34"/>',
              outline=0)
    + _pstyle("Heading2", "heading 2",
              '<w:keepNext/><w:keepLines/><w:spacing w:before="320" w:after="100"/>',
              '<w:b/><w:color w:val="1F5FA8"/><w:sz w:val="25"/><w:szCs w:val="25"/>',
              outline=1)
    + _pstyle("Caption", "caption", '<w:spacing w:before="60" w:after="280"/>'
              '<w:jc w:val="center"/>',
              '<w:color w:val="595959"/><w:sz w:val="17"/><w:szCs w:val="17"/>')
    + _pstyle("Figure", "Figure", '<w:keepNext/><w:spacing w:before="120" w:after="0"/>'
              '<w:jc w:val="center"/>')
    + _pstyle("Small", "Small text", "",
              '<w:color w:val="595959"/><w:sz w:val="18"/><w:szCs w:val="18"/>')
    + _pstyle("Note", "Note", '<w:ind w:left="170"/><w:pBdr><w:left w:val="single" '
              'w:sz="18" w:space="8" w:color="E07B39"/></w:pBdr>',
              '<w:i/><w:color w:val="404040"/><w:sz w:val="19"/><w:szCs w:val="19"/>')
    + _pstyle("ListBullet", "List Bullet", '<w:spacing w:after="60"/>'
              '<w:tabs><w:tab w:val="left" w:pos="357"/></w:tabs>'
              '<w:ind w:left="357" w:hanging="357"/>')
    + _pstyle("AfterTable", "After table", '<w:spacing w:before="0" w:after="160"/>',
              '<w:sz w:val="8"/><w:szCs w:val="8"/>')
    + _pstyle("Footer", "footer", '<w:spacing w:after="0"/><w:jc w:val="center"/>',
              '<w:color w:val="7F7F7F"/><w:sz w:val="16"/><w:szCs w:val="16"/>')
    + '<w:style w:type="table" w:default="1" w:styleId="TableNormal">'
      '<w:name w:val="Normal Table"/><w:uiPriority w:val="99"/><w:semiHidden/><w:tblPr>'
      '<w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/>'
      '<w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>'
      '<w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
    + '<w:style w:type="table" w:styleId="ReportTable"><w:name w:val="Report Table"/>'
      '<w:basedOn w:val="TableNormal"/><w:tblPr><w:jc w:val="center"/><w:tblBorders>'
      f"<w:top {_BORDER}/><w:left {_BORDER}/><w:bottom {_BORDER}/><w:right {_BORDER}/>"
      f"<w:insideH {_BORDER}/><w:insideV {_BORDER}/></w:tblBorders><w:tblCellMar>"
      '<w:top w:w="45" w:type="dxa"/><w:left w:w="90" w:type="dxa"/>'
      '<w:bottom w:w="45" w:type="dxa"/><w:right w:w="90" w:type="dxa"/>'
      "</w:tblCellMar></w:tblPr></w:style>"
    "</w:styles>")
