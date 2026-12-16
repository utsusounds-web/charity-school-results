"""Import patterned results (pasted from Excel or an .xlsx upload).

The pattern is for one subject sheet: one row per student with columns
Student Name | House | First CA | Second CA | Classwork | Project |
Examination (whichever assessment components the school configured).
Blank score cells are skipped, so a teacher can continue from where
she stopped. Matched scores are saved through the normal score-save
service, so they land straight in each student's result; names that do
not match an enrolled student are reported, never silently dropped.
"""
import csv
import io
import re
import uuid
from decimal import Decimal, InvalidOperation

from academics.models import Enrollment
from assessments.models import categories_for
from students.services import house_for_name

from .services import MAX_ITEMS_PER_SAVE, save_entries

NAME_HEADERS = {
    "studentname", "student", "name", "fullname", "pupilname", "pupil",
    "studentnames", "names",
}
HOUSE_HEADERS = {"house", "sportinghouse", "housename", "houseName".lower()}
CATEGORY_ALIASES = {
    "ca1": "firstca",
    "ca2": "secondca",
    "exam": "examination",
}


def normalise_key(text):
    cleaned = re.sub(r"[^A-Z0-9]+", " ", str(text or "").upper())
    return " ".join(cleaned.split())


def _header_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def parse_pasted(text):
    lines = [line for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return []
    delimiter = "\t" if any("\t" in line for line in lines) else ","
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter)
    return [[cell.strip() for cell in row] for row in reader if any(c.strip() for c in row)]


def parse_workbook(file_obj):
    from openpyxl import load_workbook

    workbook = load_workbook(file_obj, data_only=True, read_only=True)
    sheet = workbook.active
    rows = []
    for values in sheet.iter_rows(values_only=True):
        row = []
        for value in values:
            if value is None:
                row.append("")
            elif isinstance(value, float) and value.is_integer():
                row.append(str(int(value)))
            else:
                row.append(str(value).strip())
        if any(row):
            rows.append(row)
    return rows


def _column_plan(rows, categories):
    """Return (name_idx, house_idx, {category_index: category}, data_rows)."""
    by_key = {}
    for category in categories:
        by_key[_header_key(category.name)] = category
    if rows:
        mapped = {}
        house_idx = None
        name_idx = None
        for idx, cell in enumerate(rows[0]):
            key = _header_key(cell)
            if key in NAME_HEADERS:
                name_idx = idx
            elif key in HOUSE_HEADERS:
                house_idx = idx
            elif key in by_key:
                mapped[idx] = by_key[key]
            elif key in CATEGORY_ALIASES and CATEGORY_ALIASES[key] in by_key:
                mapped[idx] = by_key[CATEGORY_ALIASES[key]]
        if name_idx is not None or mapped:
            return (0 if name_idx is None else name_idx), house_idx, mapped, rows[1:]
    mapped = {2 + offset: category for offset, category in enumerate(categories)}
    return 0, 1, mapped, rows


def _student_keys(student):
    keys = {
        normalise_key(student.full_name),
        normalise_key(student.formal_name),
        normalise_key(f"{student.surname} {student.first_name}"),
        normalise_key(student.student_id),
        normalise_key(student.admission_number),
    }
    return {key for key in keys if key}


def import_patterned_results(sheet, rows, actor):
    categories = list(
        categories_for(sheet.assignment.classroom, sheet.assignment.subject)
    )
    enrollments = (
        Enrollment.objects.filter(
            session=sheet.session, classroom=sheet.assignment.classroom
        )
        .select_related("student", "student__house")
    )
    lookup = {}
    ambiguous = set()
    for enrollment in enrollments:
        student = enrollment.student
        for key in _student_keys(student):
            if key in lookup and lookup[key].pk != student.pk:
                ambiguous.add(key)
            else:
                lookup[key] = student
    for key in ambiguous:
        lookup.pop(key, None)

    name_idx, house_idx, column_categories, data_rows = _column_plan(rows, categories)

    def cell(row, idx):
        if idx is None or idx >= len(row):
            return ""
        return (row[idx] or "").strip()

    items = []
    unmatched = []
    invalid = []
    house_updates = 0
    blank_cells = 0
    for row in data_rows:
        raw_name = cell(row, name_idx)
        if not raw_name:
            continue
        student = lookup.get(normalise_key(raw_name))
        if student is None:
            if raw_name not in unmatched:
                unmatched.append(raw_name)
            continue
        if house_idx is not None:
            house_name = cell(row, house_idx)
            if house_name:
                house = house_for_name(house_name)
                if house is not None and student.house_id != house.pk:
                    student.house = house
                    student.save(update_fields=["house", "updated_at"])
                    house_updates += 1
        for idx, category in column_categories.items():
            raw = cell(row, idx)
            if not raw:
                blank_cells += 1
                continue
            try:
                score = Decimal(raw.replace(",", "").rstrip("%"))
            except InvalidOperation:
                invalid.append(f"{student.full_name} — {category.name}: {raw!r}")
                continue
            items.append(
                {
                    "student": student.pk,
                    "category": category.pk,
                    "score": str(score),
                    "status": "SCORED",
                    "version": None,
                    "client_uuid": str(uuid.uuid4()),
                }
            )

    saved = 0
    conflicts = 0
    errors = list(invalid)
    for start in range(0, len(items), MAX_ITEMS_PER_SAVE):
        chunk = items[start : start + MAX_ITEMS_PER_SAVE]
        chunk_saved, chunk_conflicts, chunk_errors = save_entries(sheet, actor, chunk)
        saved += len(chunk_saved)
        conflicts += len(chunk_conflicts)
        for error in chunk_errors:
            errors.append(str(error.get("error") or error))
    return {
        "rows_read": len(data_rows),
        "saved": saved,
        "blank_cells": blank_cells,
        "house_updates": house_updates,
        "unmatched": unmatched,
        "invalid": errors,
        "conflicts": conflicts,
    }
