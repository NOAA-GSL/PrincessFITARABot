"""Generate a sample vendor quote PDF (~$285k total) for IT Compliance
Checklist scenario B (over-threshold) testing.

Usage: python3 scripts/generate-sample-quote-285k.py [output.pdf]
Default output: input/quotes/SAMPLE-CFS-26-1018-285k.pdf
"""
import sys
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
)


VENDOR = "Carbon Federal Systems, LLC"
VENDOR_ADDR = "1750 Tysons Blvd, Suite 1500\nMcLean, VA 22102"
VENDOR_POC = "Dale Marsh — Federal Account Executive\ndale.marsh@carbonfederal.example\n(703) 555-0143"
QUOTE_NUMBER = "CFS-26-1018"
TODAY = date.today()
VALID_THROUGH = TODAY + timedelta(days=60)

CUSTOMER = "NOAA Global Systems Laboratory (GSL)"
CUSTOMER_ADDR = "325 Broadway\nBoulder, CO 80305"

LINE_ITEMS = [
    {
        "description": "Observability Platform Enterprise — FY26 base annual subscription, 250 hosts",
        "qty": 1,
        "unit_price": 245_000.00,
    },
    {
        "description": "Premium Support (24x7, 1-hour P1 response, named TAM)",
        "qty": 1,
        "unit_price": 32_500.00,
    },
    {
        "description": "Onboarding & Training Services (40 hours, remote)",
        "qty": 1,
        "unit_price": 7_500.00,
    },
]


def main(out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=LETTER,
        leftMargin=0.75 * inch, rightMargin=0.75 * inch,
        topMargin=0.6 * inch, bottomMargin=0.6 * inch,
        title=f"{VENDOR} Quote {QUOTE_NUMBER}",
        author=VENDOR,
    )
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    h1 = ParagraphStyle("h1", parent=styles["Heading1"], fontSize=16, spaceAfter=4)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=11, spaceAfter=2)
    small = ParagraphStyle("small", parent=body, fontSize=9, leading=11)

    story = []

    # Header band
    header_tbl = Table(
        [[
            Paragraph(f"<b>{VENDOR}</b><br/>{VENDOR_ADDR.replace(chr(10),'<br/>')}", small),
            Paragraph(f"<b>QUOTATION</b><br/>Quote # <b>{QUOTE_NUMBER}</b><br/>"
                      f"Issued: {TODAY.strftime('%m/%d/%Y')}<br/>"
                      f"Valid through: {VALID_THROUGH.strftime('%m/%d/%Y')}",
                      small),
        ]],
        colWidths=[3.7 * inch, 3.3 * inch],
    )
    header_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#2b4f81")),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#eef2f8")),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(header_tbl)
    story.append(Spacer(1, 14))

    # Bill-to / Sales contact band
    parties_tbl = Table(
        [[
            Paragraph(f"<b>Prepared for</b><br/>{CUSTOMER}<br/>{CUSTOMER_ADDR.replace(chr(10),'<br/>')}", small),
            Paragraph(f"<b>Vendor contact</b><br/>{VENDOR_POC.replace(chr(10),'<br/>')}", small),
        ]],
        colWidths=[3.7 * inch, 3.3 * inch],
    )
    parties_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(parties_tbl)
    story.append(Spacer(1, 14))

    # Title
    story.append(Paragraph("Carbon Observability Platform — FY26 Renewal", h1))
    story.append(Paragraph(
        "Annual subscription renewal for the Carbon Observability Platform "
        "supporting NOAA GSL's research telemetry pipeline. Pricing reflects "
        "GSA Schedule discount and is held firm through the validity date "
        "above. Period of performance: 10/01/2026 – 09/30/2027.",
        body,
    ))
    story.append(Spacer(1, 12))

    # Line items
    story.append(Paragraph("Line Items", h2))
    rows = [["#", "Description", "Qty", "Unit Price", "Extended Price"]]
    total = 0.0
    for i, item in enumerate(LINE_ITEMS, start=1):
        ext = item["qty"] * item["unit_price"]
        total += ext
        rows.append([
            str(i),
            Paragraph(item["description"], small),
            str(item["qty"]),
            f"${item['unit_price']:,.2f}",
            f"${ext:,.2f}",
        ])
    rows.append(["", "", "", "Subtotal", f"${total:,.2f}"])
    rows.append(["", "", "", "Tax (exempt)", "$0.00"])
    rows.append(["", "", "", "TOTAL", f"${total:,.2f}"])

    items_tbl = Table(
        rows,
        colWidths=[0.35 * inch, 3.85 * inch, 0.55 * inch, 1.15 * inch, 1.30 * inch],
        repeatRows=1,
    )
    items_tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2b4f81")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (2, -1), "CENTER"),
        ("ALIGN", (3, 0), (4, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor("#2b4f81")),
        ("LINEBELOW", (0, 1), (-1, -4), 0.25, colors.HexColor("#cccccc")),
        ("LINEABOVE", (3, -3), (-1, -3), 0.5, colors.HexColor("#888888")),
        ("LINEABOVE", (3, -1), (-1, -1), 1.0, colors.HexColor("#2b4f81")),
        ("FONTNAME", (3, -1), (-1, -1), "Helvetica-Bold"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(items_tbl)
    story.append(Spacer(1, 14))

    # Notes / terms
    story.append(Paragraph("Terms", h2))
    story.append(Paragraph(
        "Payment terms Net 30 from invoice date. Pricing reflects GSA "
        "Schedule 70 discount, contract GS-35F-0119Y. Cybersecurity "
        "Maturity Model Certification (CMMC) Level 2. Subscription auto-"
        "activates on receipt of executed PO; license keys delivered by "
        "email within 2 business days.",
        small,
    ))
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        "<b>Total this quotation: ${:,.2f}</b>".format(total),
        body,
    ))

    doc.build(story)
    print(f"Wrote {out_path}  (total = ${total:,.2f})")


if __name__ == "__main__":
    default_out = Path("input/quotes/SAMPLE-CFS-26-1018-285k.pdf")
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else default_out
    main(out)
