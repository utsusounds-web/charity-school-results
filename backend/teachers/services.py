import io
import uuid

from django.conf import settings
from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from accounts.models import User
from audit.services import log
from teachers.models import Teacher, create_teacher

TEACHER_COLUMNS = [
    ("First Name", 18),
    ("Surname", 18),
    ("Username", 16),
    ("Email", 26),
    ("Phone", 16),
    ("Initial Password", 20),
]


def build_template():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Teachers"
    for index, (header, width) in enumerate(TEACHER_COLUMNS, start=1):
        cell = sheet.cell(row=1, column=index, value=header)
        cell.font = Font(bold=True)
        sheet.column_dimensions[cell.column_letter].width = width
    sample = ["Ada", "Okafor", "ada.okafor", "ada@example.com", "08030000000", "ChangeMe123"]
    for index, value in enumerate(sample, start=1):
        sheet.cell(row=2, column=index, value=value)
    notes = workbook.create_sheet("Instructions")
    notes.column_dimensions["A"].width = 90
    for row, text in enumerate(
        [
            "Use unique usernames; they are how teachers sign in on their phones.",
            "Passwords must be at least 8 characters.",
            "Share each teacher's username and password privately.",
            "Existing usernames are skipped, never overwritten.",
        ],
        start=1,
    ):
        notes.cell(row=row, column=1, value=text)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def parse_teacher_file(file_obj):
    workbook = load_workbook(file_obj, data_only=True)
    sheet = workbook["Teachers"] if "Teachers" in workbook.sheetnames else workbook.active
    headers = [str(cell.value or "").strip() for cell in sheet[1]]
    index = {header: idx for idx, header in enumerate(headers) if header}
    existing = {u.lower() for u in User.objects.values_list("username", flat=True)}
    seen = set()
    rows = []
    for row_number, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        if not any(value not in (None, "") for value in row):
            continue
        def value(header):
            idx = index.get(header)
            return row[idx] if idx is not None and idx < len(row) else None

        data = {
            "row": row_number,
            "first_name": str(value("First Name") or "").strip(),
            "last_name": str(value("Surname") or "").strip(),
            "username": str(value("Username") or "").strip(),
            "email": str(value("Email") or "").strip(),
            "phone": str(value("Phone") or "").strip(),
            "password": str(value("Initial Password") or "").strip(),
        }
        errors = []
        if not data["first_name"] or not data["last_name"]:
            errors.append("First name and surname are required.")
        if not data["username"]:
            errors.append("Username is required.")
        elif data["username"].lower() in existing or data["username"].lower() in seen:
            errors.append("Username already exists — row will be skipped.")
        if len(data["password"]) < 8:
            errors.append("Password must be at least 8 characters.")
        seen.add(data["username"].lower())
        data["errors"] = errors
        rows.append(data)
    return rows


def save_teacher_rows(rows, actor, request=None):
    created, skipped = [], []
    with transaction.atomic():
        for data in rows:
            if data["errors"]:
                skipped.append((data["row"], "; ".join(data["errors"])))
                continue
            teacher = create_teacher(
                first_name=data["first_name"],
                last_name=data["last_name"],
                username=data["username"],
                password=data["password"],
                email=data["email"],
                phone=data["phone"],
            )
            created.append(teacher)
        log(actor, "teachers.import", detail={"created": len(created), "skipped": len(skipped)}, request=request)
    return created, skipped


def temp_path_for(token):
    from pathlib import Path

    return Path(settings.DATA_DIR) / "tmp" / f"teachers-{token}.xlsx"


PASSWORD_WORDS = (
    "Kestrel", "Harmony", "Cedar", "Bright", "Delta", "Falcon", "Garden",
    "Harbour", "Ivory", "Jasmine", "Kite", "Lagoon", "Mango", "Nectar",
    "Oasis", "Palm", "Quartz", "River", "Sapphire", "Tiger", "Umbrella",
    "Violet", "Willow", "Amber", "Bamboo", "Coral", "Diamond", "Emerald",
    "Forest", "Granite", "Honey", "Indigo", "Jupiter", "Kola", "Lemon",
    "Mercury", "Noble", "Ocean", "Pearl", "Rainbow", "Sunrise", "Topaz",
    "Unity", "Valley", "Wheat", "Yellow", "Zebra", "Anchor", "Beacon", "Crown",
)


def suggest_username(first_name, last_name, taken=None):
    """first.last, then first.last2, first.last3 ... never clashes."""
    from django.utils.text import slugify

    base = ".".join(part for part in (slugify(first_name), slugify(last_name)) if part) or "teacher"
    taken = taken if taken is not None else set(User.objects.values_list("username", flat=True))
    taken_lower = {name.lower() for name in taken}
    candidate = base
    counter = 2
    while candidate.lower() in taken_lower:
        candidate = f"{base}{counter}"
        counter += 1
    return candidate


def generate_password():
    import secrets

    return f"{secrets.choice(PASSWORD_WORDS)}{secrets.randbelow(9000) + 1000}"


def bulk_create_teachers(rows, actor, request=None):
    """Create several teachers from the quick-entry grid.

    A temporary password is generated for every teacher and returned once, in
    plain text, so the administrator can hand it over. Only the salted hash is
    stored in the database.
    """
    created, problems = [], []
    taken = set(User.objects.values_list("username", flat=True))
    for number, row in enumerate(rows, start=1):
        first_name = (row.get("first_name") or "").strip()
        last_name = (row.get("last_name") or "").strip()
        phone = (row.get("phone") or "").strip()
        email = (row.get("email") or "").strip()
        requested_username = (row.get("username") or "").strip()
        if not any((first_name, last_name, phone, email, requested_username)):
            continue
        label = f"Row {number}"
        if not first_name or not last_name:
            problems.append((label, "First name and surname are required."))
            continue
        label = f"Row {number} ({first_name} {last_name})"
        if requested_username:
            if requested_username.lower() in {name.lower() for name in taken}:
                problems.append((label, f"Username '{requested_username}' is already taken."))
                continue
            username = requested_username
        else:
            username = suggest_username(first_name, last_name, taken)
        password = generate_password()
        try:
            from django.db import transaction

            with transaction.atomic():
                teacher = create_teacher(
                    first_name=first_name,
                    last_name=last_name,
                    username=username,
                    password=password,
                    email=email,
                    phone=phone,
                )
        except Exception as exc:
            problems.append((label, f"Could not be saved: {exc}"))
            continue
        taken.add(username)
        created.append(
            {
                "teacher": teacher,
                "username": username,
                "password": password,
            }
        )
    if created:
        log(
            actor,
            "teachers.bulk_created",
            detail={"created": len(created), "problems": len(problems)},
            request=request,
        )
    return created, problems


def credentials_csv(entries):
    """Spreadsheet of one-time teacher credentials (never stored).

    ``entries`` are dicts with staff_id, name, username, password and phone.
    """
    import io

    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Teacher logins"
    headers = ["Staff ID", "Teacher", "Username", "Temporary password", "Phone"]
    for index, header in enumerate(headers, start=1):
        cell = sheet.cell(row=1, column=index, value=header)
        cell.font = Font(bold=True)
        sheet.column_dimensions[cell.column_letter].width = 24
    for index, entry in enumerate(entries, start=2):
        for column, value in enumerate(
            [
                entry["staff_id"],
                entry["name"],
                entry["username"],
                entry["password"],
                entry.get("phone", ""),
            ],
            start=1,
        ):
            sheet.cell(row=index, column=column, value=value)
    sheet.cell(row=len(entries) + 3, column=1, value="Each teacher should change this password after signing in.")
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
