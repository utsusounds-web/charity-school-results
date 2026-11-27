"""Printable class record sheet for a score sheet.

The sheet is generated the moment a teacher is given a class and subject, so
work can start on paper even before a phone is set up. Scores already entered
are pre-filled; blank columns stay empty for handwriting.
"""
from io import BytesIO

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from academics.models import Enrollment
from assessments.models import categories_for
from scoring.models import ScoreEntry

MIN_WRITING_ROWS = 25
PAGE_MARGIN = 14 * mm
NAVY = colors.HexColor("#0b2545")


def _image_flowable(school, size):
    if not school.logo:
        return ""
    try:
        path = school.logo.path
        from PIL import Image as PILImage

        with PILImage.open(path) as probe:
            width, height = probe.size
        if not width or not height:
            return ""
        ratio = min(size / width, size / height)
        return Image(path, width=width * ratio, height=height * ratio)
    except Exception:
        return ""


def _styles():
    base = getSampleStyleSheet()
    return {
        "school": ParagraphStyle(
            "SchoolName", parent=base["Title"], fontSize=15, leading=18,
            textColor=NAVY, alignment=TA_CENTER, spaceAfter=2,
        ),
        "meta": ParagraphStyle("Meta", parent=base["Normal"], fontSize=9, leading=12),
        "title": ParagraphStyle(
            "SheetTitle", parent=base["Heading2"], fontSize=11, alignment=TA_CENTER,
            spaceBefore=4, spaceAfter=6,
        ),
        "small": ParagraphStyle("Small", parent=base["Normal"], fontSize=7.5, leading=9.5),
        "cell": ParagraphStyle("Cell", parent=base["Normal"], fontSize=8, leading=10),
    }


def _entries_by_student(sheet):
    mapping = {}
    for entry in sheet.entries.all():
        mapping.setdefault(entry.student_id, {})[entry.category_id] = entry
    return mapping


def render_record_sheet_pdf(sheet):
    from school.models import SchoolSettings

    school = SchoolSettings.get()
    styles = _styles()
    categories = list(categories_for(sheet.assignment.classroom, sheet.assignment.subject))
    enrollments = list(
        Enrollment.objects.filter(
            session=sheet.session, classroom=sheet.assignment.classroom
        )
        .select_related("student")
        .order_by("student__surname", "student__first_name")
    )
    entries = _entries_by_student(sheet)

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=PAGE_MARGIN,
        rightMargin=PAGE_MARGIN,
        topMargin=PAGE_MARGIN,
        bottomMargin=18 * mm,
        title=f"Record sheet — {sheet.assignment.classroom.display_name} {sheet.assignment.subject.name}",
        author=school.name or "Charity School Results",
    )

    story = []
    logo = _image_flowable(school, 20 * mm)
    name_block = [Paragraph(school.name or "School", styles["school"])]
    if school.address:
        name_block.append(Paragraph(school.address, styles["small"]))
    contact = " · ".join(part for part in (school.phone, school.email, school.motto) if part)
    if contact:
        name_block.append(Paragraph(contact, styles["small"]))
    header = Table([[logo, name_block]], colWidths=[24 * mm, document.width - 24 * mm])
    header.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (0, 0), "LEFT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(header)
    story.append(Spacer(1, 4))
    story.append(Paragraph("CLASS SCORE RECORD SHEET", styles["title"]))

    meta_left = [
        ["Class", sheet.assignment.classroom.display_name],
        ["Subject", sheet.assignment.subject.name],
        ["Teacher", sheet.assignment.teacher.full_name],
    ]
    meta_right = [
        ["Session", sheet.session.name],
        ["Term", sheet.term.name],
        ["Number on roll", str(len(enrollments))],
    ]
    meta = Table(
        [[Table(meta_left, colWidths=[24 * mm, 62 * mm]),
          Table(meta_right, colWidths=[24 * mm, 50 * mm])]],
        colWidths=[document.width / 2, document.width / 2],
    )
    meta_style = TableStyle(
        [
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ]
    )
    meta.setStyle(meta_style)
    story.append(meta)
    story.append(Spacer(1, 6))

    header_row = ["No.", "Student ID", "Student name"]
    for category in categories:
        header_row.append(f"{category.name}\n({category.max_score:g})")
    header_row += ["Total", "Grade"]
    rows = [header_row]

    total_max = sum(float(category.max_score) for category in categories) or 1
    for index, enrollment in enumerate(enrollments, start=1):
        student = enrollment.student
        row = [str(index), student.student_id, student.formal_name]
        scored = 0.0
        complete = True
        for category in categories:
            entry = entries.get(student.pk, {}).get(category.pk)
            if entry and entry.status == ScoreEntry.Status.SCORED and entry.raw_score is not None:
                row.append(f"{entry.raw_score:g}")
                scored += float(entry.raw_score)
            else:
                row.append("")
                complete = False
        row.append(f"{scored:g}" if complete else "")
        row.append("")
        rows.append(row)

    for _ in range(max(0, MIN_WRITING_ROWS - len(enrollments))):
        rows.append([str(len(rows)), "", ""] + [""] * (len(categories) + 2))

    table = Table(rows, repeatRows=1, colWidths=_column_widths(document.width, len(categories)))
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")),
                ("TEXTCOLOR", (0, 0), (-1, 0), NAVY),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 7.2),
                ("FONTSIZE", (0, 1), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94a3b8")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (0, -1), "CENTER"),
                ("ALIGN", (3, 1), (-1, -1), "CENTER"),
                ("ROWBACKGROUNDS", (0, 1), (-1, len(enrollments)), [colors.white, colors.HexColor("#fafcff")]),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            f"Maximum obtainable: {total_max:g}. Enter every score for every student; "
            "a missing score is never counted as zero.",
            styles["small"],
        )
    )
    story.append(Spacer(1, 14))

    signatures = Table(
        [
            ["Teacher's name", "Signature", "Date"],
            ["", "", ""],
        ],
        colWidths=[document.width / 3] * 3,
    )
    signatures.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 1), (-1, 1), 0.6, colors.HexColor("#475569")),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#475569")),
                ("TOPPADDING", (0, 1), (-1, 1), 18),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(signatures)

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(PAGE_MARGIN, 9 * mm, f"{school.name or 'School'} · {sheet.assignment.classroom.display_name} · {sheet.assignment.subject.name}")
        canvas.drawRightString(
            A4[0] - PAGE_MARGIN, 9 * mm,
            f"Sheet {sheet.pk} · {timezone.localtime():%d %b %Y %H:%M} · page {doc.page}",
        )
        canvas.restoreState()

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


def _column_widths(page_width, category_count):
    fixed = 10 * mm + 30 * mm + 42 * mm
    tail = 16 * mm + 14 * mm
    remaining = page_width - fixed - tail
    category_width = max(12 * mm, remaining / max(1, category_count))
    widths = [10 * mm, 30 * mm, 42 * mm] + [category_width] * category_count + [16 * mm, 14 * mm]
    total = sum(widths)
    if total > page_width:
        scale = page_width / total
        widths = [width * scale for width in widths]
    return widths


def record_sheet_filename(sheet):
    label = f"{sheet.assignment.classroom.display_name}-{sheet.assignment.subject.code}-{sheet.term.name}"
    return "Record_sheet_" + "".join(char if char.isalnum() or char in "-_" else "_" for char in label) + ".pdf"
