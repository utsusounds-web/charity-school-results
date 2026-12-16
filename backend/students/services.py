import io
import uuid
from datetime import date, datetime
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from academics.models import AcademicSession, Classroom, Enrollment, House
from audit.services import log
from students.models import Student

STUDENT_COLUMNS = [
    ("Admission Number", 22),
    ("Surname", 18),
    ("First Name", 18),
    ("Middle Name", 18),
    ("Gender", 10),
    ("Date Of Birth", 16),
    ("Class", 16),
    ("Guardian Name", 22),
    ("Guardian Phone", 18),
    ("Address", 28),
    ("House", 18),
]

HOUSE_COLORS = ["#2563eb", "#dc2626", "#0ea5e9", "#7c3aed", "#c9a227", "#db2777"]


def house_for_name(name):
    """Find a sporting house by name (any casing) or create it with the
    next colour in the cycle. The admin can recolour it in Houses."""
    name = (name or "").strip()
    if not name:
        return None
    house = House.objects.filter(name__iexact=name).first()
    if house is not None:
        return house
    color = HOUSE_COLORS[House.objects.count() % len(HOUSE_COLORS)]
    return House.objects.create(name=name, color=color, sort_order=House.objects.count() + 1)


def build_template(extra_notes=None):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Students"
    for index, (header, width) in enumerate(STUDENT_COLUMNS, start=1):
        cell = sheet.cell(row=1, column=index, value=header)
        cell.font = Font(bold=True)
        sheet.column_dimensions[cell.column_letter].width = width
    sample = [
        "ADM/2026/0001", "Adeyemi", "John", "Oluwaseun", "M", "2013-04-12",
        "JSS 1A", "Mr. Adeyemi", "08030000000", "12 Marina Road, Lagos", "Grace House",
    ]
    for index, value in enumerate(sample, start=1):
        sheet.cell(row=2, column=index, value=value)
    notes = workbook.create_sheet("Instructions")
    notes.column_dimensions["A"].width = 100
    rows = extra_notes or [
        "Do not change the column headers.",
        "Gender accepts M, F, Male or Female.",
        "Dates may be YYYY-MM-DD or DD/MM/YYYY.",
        "Class must match an existing class arm exactly, for example JSS 1A.",
        "Leave Admission Number blank to generate one automatically.",
        "Rows with duplicate admission numbers are skipped, never overwritten.",
        "House is optional: type a sporting house name such as Grace House and it is assigned (created if new).",
    ]
    for row, text in enumerate(rows, start=1):
        notes.cell(row=row, column=1, value=text)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def parse_date(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognised date '{text}'")


def normalise_gender(value):
    text = (str(value) or "").strip().lower()
    if text in ("m", "male", "boy"):
        return Student.Gender.MALE
    if text in ("f", "female", "girl"):
        return Student.Gender.FEMALE
    raise ValueError("Gender must be M or F.")


def parse_student_file(file_obj):
    workbook = load_workbook(file_obj, data_only=True)
    sheet = workbook["Students"] if "Students" in workbook.sheetnames else workbook.active
    headers = [str(cell.value or "").strip() for cell in sheet[1]]
    expected = [header for header, _ in STUDENT_COLUMNS]
    missing = [header for header in expected[:5] if header not in headers]
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing))
    index = {header: idx for idx, header in enumerate(headers) if header}
    classrooms = {c.display_name.lower(): c for c in Classroom.objects.all()}
    rooms_by_compact = {c.display_name.replace(" ", "").lower(): c for c in Classroom.objects.all()}
    existing_admissions = set(
        Student.objects.values_list("admission_number", flat=True)
    )
    seen_in_file = set()
    rows = []
    for row_number, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        if not any(value not in (None, "") for value in row):
            continue
        def value(header):
            idx = index.get(header)
            return row[idx] if idx is not None and idx < len(row) else None

        data = {
            "row": row_number,
            "admission_number": str(value("Admission Number") or "").strip(),
            "surname": str(value("Surname") or "").strip(),
            "first_name": str(value("First Name") or "").strip(),
            "middle_name": str(value("Middle Name") or "").strip(),
            "gender": value("Gender"),
            "date_of_birth": value("Date Of Birth"),
            "classroom": str(value("Class") or "").strip(),
            "guardian_name": str(value("Guardian Name") or "").strip(),
            "guardian_phone": str(value("Guardian Phone") or "").strip(),
            "address": str(value("Address") or "").strip(),
            "house": str(value("House") or "").strip(),
        }
        errors = []
        if not data["surname"]:
            errors.append("Surname is required.")
        if not data["first_name"]:
            errors.append("First name is required.")
        try:
            data["gender_value"] = normalise_gender(data["gender"])
        except ValueError as exc:
            errors.append(str(exc))
            data["gender_value"] = ""
        try:
            data["date_of_birth_value"] = parse_date(data["date_of_birth"])
        except ValueError as exc:
            errors.append(str(exc))
            data["date_of_birth_value"] = None
        classroom = None
        if data["classroom"]:
            key = data["classroom"].lower()
            classroom = classrooms.get(key) or rooms_by_compact.get(key.replace(" ", ""))
            if classroom is None:
                errors.append(f"Class '{data['classroom']}' does not exist.")
        data["classroom_obj"] = classroom
        duplicate = bool(data["admission_number"]) and (
            data["admission_number"] in existing_admissions
            or data["admission_number"].lower() in seen_in_file
        )
        if duplicate:
            errors.append("Duplicate admission number — row will be skipped.")
        seen_in_file.add(data["admission_number"].lower())
        data["errors"] = errors
        data["duplicate"] = duplicate
        rows.append(data)
    return rows


def save_import_rows(rows, actor, request=None):
    active_session = AcademicSession.objects.filter(is_active=True).first()
    created, skipped = [], []
    with transaction.atomic():
        for data in rows:
            if data["errors"] and not all(
                message.startswith("Duplicate") for message in data["errors"]
            ):
                skipped.append((data["row"], "; ".join(data["errors"])))
                continue
            if data.get("duplicate"):
                skipped.append((data["row"], "Duplicate admission number."))
                continue
            student = Student(
                admission_number=data["admission_number"],
                surname=data["surname"],
                first_name=data["first_name"],
                middle_name=data["middle_name"],
                gender=data["gender_value"],
                date_of_birth=data.get("date_of_birth_value"),
                classroom=data.get("classroom_obj"),
                house=house_for_name(data.get("house", "")),
                guardian_name=data["guardian_name"],
                guardian_phone=data["guardian_phone"],
                address=data["address"],
            )
            student.save()
            if student.classroom and active_session:
                Enrollment.objects.get_or_create(
                    student=student, session=active_session,
                    defaults={"classroom": student.classroom},
                )
            created.append(student)
        log(
            actor, "students.import", detail={"created": len(created), "skipped": len(skipped)},
            request=request,
        )
    return created, skipped


def export_students_workbook(students):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Students"
    headers = [
        "Student ID", "Admission Number", "Surname", "First Name", "Middle Name", "Gender",
        "Date Of Birth", "Class", "House", "Guardian Name", "Guardian Phone", "Status",
    ]
    for index, header in enumerate(headers, start=1):
        cell = sheet.cell(row=1, column=index, value=header)
        cell.font = Font(bold=True)
        sheet.column_dimensions[cell.column_letter].width = 20
    for row_index, student in enumerate(students, start=2):
        values = [
            student.student_id,
            student.admission_number,
            student.surname,
            student.first_name,
            student.middle_name,
            student.get_gender_display(),
            student.date_of_birth.isoformat() if student.date_of_birth else "",
            student.classroom.display_name if student.classroom else "",
            student.house.name if student.house else "",
            student.guardian_name,
            student.guardian_phone,
            student.get_status_display(),
        ]
        for col, value in enumerate(values, start=1):
            sheet.cell(row=row_index, column=col, value=value)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def create_enrollment(student, classroom, session):
    enrollment, _ = Enrollment.objects.update_or_create(
        student=student, session=session, defaults={"classroom": classroom}
    )
    if session.is_active:
        student.classroom = classroom
        student.save(update_fields=["classroom", "updated_at"])
    return enrollment


BULK_FIELDS = (
    "first_name", "middle_name", "surname", "gender",
    "date_of_birth", "guardian_name", "guardian_phone",
)


def bulk_create_students(rows, classroom, actor, request=None):
    """Create several students from the quick-entry grid.

    Each row is saved on its own savepoint so one bad row never discards the
    rest. Blank rows are ignored; problems are returned per row for display.
    """
    active_session = AcademicSession.objects.filter(is_active=True).first()
    created, problems = [], []
    with transaction.atomic():
        for number, row in enumerate(rows, start=1):
            values = {key: (row.get(key) or "").strip() for key in BULK_FIELDS}
            if not any(values.values()):
                continue
            label = f"Row {number}"
            if not values["first_name"] or not values["surname"]:
                problems.append((label, "First name and surname are required."))
                continue
            name = f"{values['first_name']} {values['surname']}"
            label = f"Row {number} ({name})"
            try:
                gender = normalise_gender(values["gender"])
            except ValueError:
                problems.append((label, "Choose a gender (male or female)."))
                continue
            try:
                date_of_birth = parse_date(values["date_of_birth"])
            except ValueError as exc:
                problems.append((label, str(exc)))
                continue
            try:
                with transaction.atomic():
                    student = Student.objects.create(
                        first_name=values["first_name"],
                        middle_name=values["middle_name"],
                        surname=values["surname"],
                        gender=gender,
                        date_of_birth=date_of_birth,
                        classroom=classroom,
                        guardian_name=values["guardian_name"],
                        guardian_phone=values["guardian_phone"],
                    )
                    if classroom and active_session:
                        Enrollment.objects.get_or_create(
                            student=student,
                            session=active_session,
                            defaults={"classroom": classroom},
                        )
            except Exception as exc:  # keep the rest of the class usable
                problems.append((label, f"Could not be saved: {exc}"))
                continue
            created.append(student)
    if created:
        log(
            actor,
            "students.bulk_created",
            detail={"created": len(created), "problems": len(problems),
                    "classroom": classroom.display_name if classroom else ""},
            request=request,
        )
    return created, problems


def promotion_target_classroom(classroom, classrooms):
    """Best guess at the next class in sort order (admin can override)."""
    ordered = list(classrooms.order_by("school_class__sort_order", "arm"))
    try:
        index = ordered.index(classroom)
    except ValueError:
        return None
    for candidate in ordered[index + 1:]:
        if candidate.school_class_id != classroom.school_class_id or index + 1 < len(ordered):
            return candidate
    return None
