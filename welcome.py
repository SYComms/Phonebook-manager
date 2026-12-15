"""Customer welcome pack (2-page A4 PDF) for the Phone Book Manager."""
import io
from datetime import date
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

NAVY = colors.HexColor("#0F172A")
ACCENT = colors.HexColor("#4F5BD5")
CYAN = colors.HexColor("#0EA5C6")
MUTED = colors.HexColor("#5B6478")
LINE = colors.HexColor("#DDE2EC")
SOFT = colors.HexColor("#F3F5FA")

BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=10.5, leading=15, textColor=NAVY, alignment=TA_LEFT)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=9, leading=12.5, textColor=MUTED)
H1 = ParagraphStyle("h1", parent=BODY, fontName="Helvetica-Bold", fontSize=22, leading=27, textColor=NAVY)
H2 = ParagraphStyle("h2", parent=BODY, fontName="Helvetica-Bold", fontSize=13.5, leading=18, textColor=NAVY, spaceBefore=10, spaceAfter=4)
LABEL = ParagraphStyle("label", parent=BODY, fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=MUTED)
VALUE = ParagraphStyle("value", parent=BODY, fontName="Courier-Bold", fontSize=11, leading=14, textColor=NAVY)
STEPN = ParagraphStyle("stepn", parent=BODY, fontName="Helvetica-Bold", fontSize=12, textColor=colors.white, alignment=1)


def _p(text, style=BODY):
    return Paragraph(text, style)


def _e(v):
    return escape(str(v if v is not None else ""))


def _box(rows, widths, bg=SOFT, pad=6):
    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
    ]))
    return t


def _steps(items, width):
    rows = []
    for i, (title, text) in enumerate(items, 1):
        rows.append([_p(str(i), STEPN), [_p(f"<b>{_e(title)}</b>"), _p(text)]])
    t = Table(rows, colWidths=[10 * mm, width - 10 * mm])
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (1, 0), (1, -1), 8),
             ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]
    for r in range(len(rows)):
        style.append(("BACKGROUND", (0, r), (0, r), ACCENT))
    t.setStyle(TableStyle(style))
    return t


def build_pdf(*, company, brand, login, password, link, desk_rows=None, wave=True):
    """brand = {'name','email','phone'}; desk_rows = (grandstream_rows, yealink_rows) or None."""
    buf = io.BytesIO()
    W, H = A4
    margin = 18 * mm
    width = W - 2 * margin
    bname = brand.get("name", "SY Comms")

    def frame(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, H - 22 * mm, W, 22 * mm, stroke=0, fill=1)
        canvas.setFillColor(CYAN)
        canvas.rect(0, H - 23.2 * mm, W, 1.2 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 14)
        canvas.drawString(margin, H - 13.5 * mm, f"{bname}  ·  Phone Book")
        canvas.setFont("Helvetica", 9)
        canvas.drawRightString(W - margin, H - 13.5 * mm, f"Welcome pack · {company}")
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(margin, 10 * mm, f"{bname} · {brand.get('email', '')} · {brand.get('phone', '')}")
        canvas.drawRightString(W - margin, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin,
                            topMargin=30 * mm, bottomMargin=18 * mm,
                            title=f"{bname} phone book – welcome pack for {company}", author=bname)
    s = []

    # ---------------- page 1
    s += [_p(f"Welcome, {_e(company)}", H1), Spacer(1, 3 * mm),
          _p("Your company now has <b>one shared contact list</b> that you manage yourselves. Anything you add or change "
             "appears on your " + ("<b>Wave app</b> and your " if wave else "") + "<b>desk phones</b> – no support ticket needed."),
          Spacer(1, 5 * mm), _p("Your login", H2)]
    s.append(_box([
        [_p("WEB ADDRESS", LABEL), _p(f'<link href="{_e(link)}" color="#4F5BD5">{_e(link)}</link>',
                                      ParagraphStyle("lnk", parent=VALUE, fontSize=9, leading=12))],
        [_p("USERNAME", LABEL), _p(_e(login), VALUE)],
        [_p("PASSWORD", LABEL), _p(_e(password), VALUE)],
    ], [32 * mm, width - 32 * mm]))
    s += [Spacer(1, 2 * mm),
          _p("Keep this login safe – anyone with it can change your company's contacts. Forgotten it? Contact us and we'll "
             "send a new one.", SMALL),
          Spacer(1, 4 * mm), _p("Getting started", H2),
          _steps([
              ("Sign in", "Open the web address above on any computer, tablet or phone and enter your username and password."),
              ("Add your contacts", "Either <b>upload a spreadsheet</b> (Excel or CSV) or <b>edit online</b> – add, change or delete "
                                    "rows like a spreadsheet. The app checks your columns and fixes common problems, such as "
                                    "numbers that have lost their leading 0."),
              ("Review and publish", "You'll see exactly what will be added, changed or removed. Nothing changes until you press "
                                     "<b>Publish</b>."),
          ], width),
          Spacer(1, 3 * mm), _p("Spreadsheet tips", H2)]
    s.append(_box([
        [_p("<b>Columns</b>"), _p("Name, Company, Number, Mobile, Other number, Email, Job title – any order. Different headings "
                                  "are fine: the app lets you match each column before you go ahead.")],
        [_p("<b>Numbers</b>"), _p("UK numbers in any format (01743 123456, +44 1743 123456). Spaces and brackets are tidied up.")],
        [_p("<b>Replace or add</b>"), _p("<i>Replace</i> makes the list exactly match your file. <i>Only add or update</i> leaves "
                                         "anything not in the file alone.")],
        [_p("<b>Template</b>"), _p("Download a ready-made template from the app's upload section.")],
    ], [32 * mm, width - 32 * mm], bg=colors.white))
    s.append(PageBreak())

    # ---------------- page 2
    s += [_p("Where your contacts appear", H2)]
    where = []
    if wave:
        where.append([_p("<b>Wave app</b><br/>(mobile &amp; desktop)"),
                      _p("Straight away, under <b>Contacts → Company Contacts</b>. Only your company can see them. If a change "
                         "doesn't show, sign out of Wave and back in.")])
    where.append([_p("<b>Desk phones</b>"),
                  _p("Your phones download the list automatically, about every 2 hours. Your phone's directory and caller "
                     "name display use it – no setup on your part.")])
    s.append(_box(where, [38 * mm, width - 38 * mm], bg=colors.white))

    if desk_rows:
        gs, yl = desk_rows
        KV = ParagraphStyle("kv", parent=VALUE, fontSize=9, leading=11)
        KL = ParagraphStyle("kl", parent=LABEL, fontSize=8, leading=10)
        s += [Spacer(1, 2 * mm), _p("Desk-phone settings", H2),
              _p("Only needed if you set up your own phones – we normally do this for you. These settings only open your "
                 "company's phone book; keep them private.", SMALL), Spacer(1, 2 * mm)]
        s.append(KeepTogether([_p("<b>Grandstream</b> – phone web page → Phonebook → Phonebook Management", SMALL),
                               _box([[_p(_e(k), KL), _p(_e(v), KV)] for k, v in gs], [62 * mm, width - 62 * mm], pad=3)]))
        s.append(Spacer(1, 3 * mm))
        s.append(KeepTogether([_p("<b>Yealink</b> – phone web page → Directory → Remote Phone Book (line 1)", SMALL),
                               _box([[_p(_e(k), KL), _p(_e(v), ParagraphStyle("v2", parent=KV, fontSize=8))]
                                     for k, v in yl], [62 * mm, width - 62 * mm], pad=3)]))

    tips = ["Your contacts are private to your company – other businesses on our system can't see them.",
            "You can download your whole list as a spreadsheet at any time (<b>Download CSV</b>).",
            "Several people can share the login, but only one should publish changes at a time."]
    s.append(KeepTogether([Spacer(1, 2 * mm), _p("Good to know", H2),
                           _box([[_p("•"), _p(t)] for t in tips], [8 * mm, width - 8 * mm], bg=colors.white, pad=4)]))
    s.append(KeepTogether([Spacer(1, 3 * mm), _p("Need help?", H2),
                           _box([[_p("<b>Email</b>"), _p(_e(brand.get("email", ""))), _p("<b>Phone</b>"), _p(_e(brand.get("phone", "")))]],
                                [22 * mm, (width - 44 * mm) / 2, 22 * mm, (width - 44 * mm) / 2]),
                           Spacer(1, 2 * mm), _p(f"Issued {date.today().strftime('%d %B %Y')}.", SMALL)]))

    doc.build(s, onFirstPage=frame, onLaterPages=frame)
    return buf.getvalue()
