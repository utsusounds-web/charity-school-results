from django.contrib import messages
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import admin_required, staff_required
from assessments.forms import AssessmentCategoryForm
from assessments.models import AssessmentCategory, starter_categories
from audit.services import log


@staff_required
def assessment_list(request):
    categories = AssessmentCategory.objects.select_related("school_class", "subject")
    form = AssessmentCategoryForm()
    if request.GET.get("edit"):
        form = AssessmentCategoryForm(
            instance=get_object_or_404(AssessmentCategory, pk=request.GET["edit"])
        )
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add":
            form = AssessmentCategoryForm(request.POST)
            if form.is_valid():
                category = form.save()
                log(
                    request.user, "assessment.created", obj=category,
                    detail={"name": category.name, "max": str(category.max_score)}, request=request,
                )
                messages.success(request, "Assessment category added.")
                return redirect("/assessments/")
            messages.error(request, "Fix the assessment fields.")
        elif action == "edit":
            category = get_object_or_404(AssessmentCategory, pk=request.POST["category_id"])
            form = AssessmentCategoryForm(request.POST, instance=category)
            if form.is_valid():
                form.save()
                messages.success(request, "Assessment category updated.")
                return redirect("/assessments/")
            messages.error(request, "Fix the assessment fields.")
        elif action == "toggle":
            category = get_object_or_404(AssessmentCategory, pk=request.POST["category_id"])
            category.is_active = not category.is_active
            category.save(update_fields=["is_active"])
            messages.success(request, "Assessment category updated.")
            return redirect("/assessments/")
        elif action == "starter":
            created = 0
            for item in starter_categories():
                _, was_created = AssessmentCategory.objects.get_or_create(
                    name=item["name"], school_class=None, subject=None,
                    defaults={
                        "max_score": item["max_score"],
                        "sort_order": item["sort_order"],
                        "is_compulsory": item.get("is_compulsory", True),
                    },
                )
                created += int(was_created)
            messages.success(request, f"{created} starter categories added.")
            return redirect("/assessments/")
    totals = categories.filter(is_active=True).aggregate(max_sum=Sum("max_score"))
    return render(
        request,
        "assessments/list.html",
        {
            "categories": categories,
            "form": form,
            "max_sum": totals["max_sum"] or 0,
            "edit_id": request.GET.get("edit", ""),
        },
    )
