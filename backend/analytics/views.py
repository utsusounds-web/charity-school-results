from django.db.models import Avg, Count, F, Max, Min, Q, Subquery
from django.shortcuts import render

from academics.models import Classroom, Term
from accounts.decorators import staff_required
from results.models import ResultSummary, SubjectResult
from school.models import get_default_scale

PASS_MARK = 40
PALETTE = ["#0b2545", "#0f766e", "#c9a227", "#2563eb", "#7c3aed", "#dc2626", "#0891b2", "#65a30d"]


def _visible_terms():
    return (
        Term.objects.select_related("session")
        .order_by(F("session__start_date").desc(nulls_last=True), "-session__name", "number")
    )


@staff_required
def analytics_index(request):
    terms = list(_visible_terms())
    active = Term.objects.filter(is_active=True).first()
    term_id = request.GET.get("term") or (active.pk if active else (terms[0].pk if terms else None))
    term = next((item for item in terms if str(item.pk) == str(term_id)), None)
    classroom_id = request.GET.get("classroom") or ""
    classroom = Classroom.objects.filter(pk=classroom_id).first() if classroom_id else None
    classrooms = Classroom.objects.filter(is_active=True).select_related("school_class").order_by(
        "school_class__sort_order", "school_class__name", "arm"
    )

    context = {
        "terms": terms,
        "term": term,
        "classrooms": classrooms,
        "classroom": classroom,
        "has_data": False,
        "charts": {},
        "kpis": {},
        "subject_rows": [],
        "top_students": [],
        "class_rows": [],
        "pass_mark": PASS_MARK,
    }
    if term is None:
        return render(request, "analytics/index.html", context)

    published = ResultSummary.objects.filter(term=term, status=ResultSummary.Status.PUBLISHED)
    if classroom:
        published = published.filter(classroom=classroom)
    context["published_count"] = published.count()
    if not published.exists():
        context["needs_publish"] = True
        return render(request, "analytics/index.html", context)

    student_ids = published.values("student_id")
    results = SubjectResult.objects.filter(term=term, student_id__in=Subquery(student_ids))
    if classroom:
        results = results.filter(classroom=classroom)

    aggregate = published.aggregate(
        mean_average=Avg("average"),
        best_average=Max("average"),
        worst_average=Min("average"),
        students=Count("id"),
        incomplete=Count("id", filter=Q(subjects_complete__lt=F("subjects_offered"))),
    )
    with_average = published.filter(average__isnull=False).count()
    passing = published.filter(average__gte=PASS_MARK).count()
    pass_rate = (passing / with_average * 100) if with_average else 0
    subject_rows = list(
        results.filter(is_complete=True)
        .values("subject__name")
        .annotate(
            average=Avg("final_percentage"),
            highest=Max("final_percentage"),
            lowest=Min("final_percentage"),
            entries=Count("id"),
            passed=Count("id", filter=Q(final_percentage__gte=PASS_MARK)),
        )
        .order_by("subject__name")
    )
    for row in subject_rows:
        row["pass_rate"] = (row["passed"] / row["entries"] * 100) if row["entries"] else 0
        row["average"] = round(float(row["average"] or 0), 1)
        row["highest"] = round(float(row["highest"] or 0), 1)
        row["lowest"] = round(float(row["lowest"] or 0), 1)
        row["pass_rate"] = round(row["pass_rate"], 1)

    class_rows = list(
        results.filter(is_complete=True)
        .values("classroom__school_class__name", "classroom__arm")
        .annotate(average=Avg("final_percentage"), entries=Count("id"))
        .order_by("classroom__school_class__sort_order", "classroom__school_class__name", "classroom__arm")
    )
    for row in class_rows:
        row["label"] = f"{row['classroom__school_class__name']} {row['classroom__arm']}".strip()
        row["average"] = round(float(row["average"] or 0), 1)

    scale = get_default_scale()
    counts = dict(results.exclude(grade="").values_list("grade").annotate(total=Count("id")))
    if scale:
        grades = [band.grade for band in scale.bands.all()]
    else:
        grades = sorted(counts)
    grade_data = [counts.get(grade, 0) for grade in grades]

    trend_rows = list(
        ResultSummary.objects.filter(status=ResultSummary.Status.PUBLISHED)
        .values("term_id", "term__number", "term__session__name", "term__session__start_date")
        .annotate(average=Avg("average"))
        .order_by(F("term__session__start_date").asc(nulls_last=True), "term__number")
    )
    trend_rows = trend_rows[-8:]
    trend_labels = [f"T{row['term__number']} {row['term__session__name']}" for row in trend_rows]
    trend_data = [round(float(row["average"] or 0), 1) for row in trend_rows]

    top_students = list(
        published.exclude(average=None)
        .select_related("student", "classroom__school_class")
        .order_by("-average", "student__surname")[:10]
    )
    strongest = max(subject_rows, key=lambda row: row["average"], default=None)
    weakest = min(subject_rows, key=lambda row: row["average"], default=None)

    context.update(
        {
            "has_data": True,
            "published_count": aggregate["students"],
            "subject_rows": subject_rows,
            "top_students": top_students,
            "class_rows": class_rows,
            "kpis": {
                "students": aggregate["students"],
                "average": round(float(aggregate["mean_average"] or 0), 1),
                "best": round(float(aggregate["best_average"] or 0), 1),
                "incomplete": aggregate["incomplete"],
                "pass_rate": round(pass_rate, 1),
                "passing": passing,
                "strongest": strongest,
                "weakest": weakest,
            },
            "charts": {
                "subjects": {
                    "labels": [row["subject__name"] for row in subject_rows],
                    "averages": [row["average"] for row in subject_rows],
                    "pass_rates": [row["pass_rate"] for row in subject_rows],
                },
                "grades": {"labels": grades, "data": grade_data},
                "classes": {
                    "labels": [row["label"] for row in class_rows],
                    "averages": [row["average"] for row in class_rows],
                },
                "trend": {"labels": trend_labels, "averages": trend_data},
                "palette": PALETTE,
                "pass_mark": PASS_MARK,
            },
        }
    )
    return render(request, "analytics/index.html", context)
