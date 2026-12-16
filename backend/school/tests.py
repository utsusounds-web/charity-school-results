"""Tests for the bulk-entry, logo gallery, self-registration and help flows."""
import json
import re
from decimal import Decimal
import shutil
import tempfile

from django.contrib.auth.hashers import check_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from academics.codes import hash_code
from academics.models import (
    AcademicSession, ClassSubject, Classroom, Enrollment, FormTeacherAssignment, House,
    SchoolClass, Subject, TeacherAssignment, Term,
)
from accounts.models import User
from assessments.models import AssessmentCategory, starter_categories
from audit.models import AuditLog
from results.models import ResultSummary
from mobile.assistant import answer_question
from school.cherith_profile import apply_school_profile
from school.models import GradeScale, SchoolLogo, SchoolSettings
from scoring.models import ScoreEntry, ScoreSheet
from scoring.services import get_or_create_sheet
from students.models import Student
from teachers.models import Teacher, create_teacher


def png_bytes(width=60, height=40, colour="red"):
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (width, height), colour).save(buffer, format="PNG")
    return buffer.getvalue()


class BaseSchoolTest(TestCase):
    def setUp(self):
        self.media_dir = tempfile.mkdtemp(prefix="csr-media-")
        self.settings_override = override_settings(MEDIA_ROOT=self.media_dir)
        self.settings_override.enable()

        school = SchoolSettings.get()
        school.name = "CHERITH SCHOOLS"
        school.address = "12 Unity Road, Enugu"
        school.is_configured = True
        school.save()

        self.session = AcademicSession.objects.create(name="2026/2027", is_active=True)
        self.term = Term.objects.create(session=self.session, number=1, is_active=True)
        school_class = SchoolClass.objects.create(name="JSS 1", sort_order=1)
        self.classroom = Classroom.objects.create(school_class=school_class, arm="A")
        self.subject = Subject.objects.create(name="Mathematics", code="MTH")
        ClassSubject.objects.create(classroom=self.classroom, subject=self.subject)

        self.admin = User.objects.create_user(
            username="admin.test", password="Passw0rd123!", role=User.Role.ADMIN,
            first_name="Ada", last_name="Admin",
        )
        self.teacher = create_teacher(
            first_name="Tunde", last_name="Bello", username="tunde.bello",
            password="Passw0rd123!",
        )
        self.other_teacher = create_teacher(
            first_name="Ngozi", last_name="Eze", username="ngozi.eze",
            password="Passw0rd123!",
        )

    def tearDown(self):
        self.settings_override.disable()
        shutil.rmtree(self.media_dir, ignore_errors=True)

    def make_student(self, first="Ada", surname="Okafor", gender="F"):
        return Student.objects.create(
            first_name=first, surname=surname, gender=gender, classroom=self.classroom,
        )


class BulkStudentTests(BaseSchoolTest):
    def test_grid_saves_valid_rows_and_reports_bad_ones(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/students/add-many/",
            {
                "classroom": str(self.classroom.pk),
                "first_name": ["Ada", "Chidi", ""],
                "middle_name": ["Grace", "", ""],
                "surname": ["Okafor", "Eze", ""],
                "gender": ["F", "X", ""],
                "date_of_birth": ["2014-05-01", "not-a-date", ""],
                "guardian_name": ["Mr Okafor", "", ""],
                "guardian_phone": ["08030000000", "", ""],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/students/add-many/done/")
        self.assertEqual(Student.objects.count(), 1)
        student = Student.objects.get()
        self.assertEqual(student.first_name, "ADA")
        self.assertEqual(student.classroom, self.classroom)
        self.assertTrue(student.student_id.startswith("SR/"))
        self.assertEqual(student.enrollments.get(session=self.session).classroom, self.classroom)

        done = self.client.get("/students/add-many/done/")
        self.assertContains(done, "ADA")
        self.assertContains(done, "Choose a gender")

        # The result is shown once, then the page redirects back to the grid.
        self.assertEqual(self.client.get("/students/add-many/done/").status_code, 302)

    def test_blank_rows_are_skipped_and_all_invalid_rows_render_errors(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/students/add-many/",
            {
                "first_name": ["", "Chidi"],
                "surname": ["", ""],
                "gender": ["", ""],
                "middle_name": ["", ""],
                "date_of_birth": ["", ""],
                "guardian_name": ["", ""],
                "guardian_phone": ["", ""],
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "First name and surname are required")
        self.assertEqual(Student.objects.count(), 0)


class BulkTeacherTests(BaseSchoolTest):
    def test_grid_creates_logins_and_shows_passwords_once(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/teachers/add-many/",
            {
                "first_name": ["Bola", "Kemi"],
                "last_name": ["Ade", "Nwosu"],
                "phone": ["08030000001", ""],
                "email": ["bola@example.com", ""],
                "username": ["", ""],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/teachers/add-many/done/")
        self.assertEqual(Teacher.objects.count(), 4)  # two from setUp + two new
        bola = Teacher.objects.get(user__username="bola.ade")
        self.assertTrue(bola.staff_id.startswith("TCH/"))

        credentials = self.client.session["teacher_bulk_credentials"]
        self.assertEqual(len(credentials), 2)
        for entry in credentials:
            user = User.objects.get(username=entry["username"])
            self.assertNotEqual(user.password, entry["password"])
            self.assertTrue(user.check_password(entry["password"]))

        page = self.client.get("/teachers/add-many/done/")
        self.assertContains(page, "bola.ade")

        spreadsheet = self.client.get("/teachers/add-many/credentials.xlsx")
        self.assertEqual(spreadsheet.status_code, 200)
        self.assertTrue(spreadsheet.content.startswith(b"PK"))

        cleared = self.client.post("/teachers/add-many/done/", {"action": "clear"})
        self.assertRedirects(cleared, "/teachers/")
        self.assertNotIn("teacher_bulk_credentials", self.client.session)

    def test_requested_username_clash_is_reported_without_losing_other_rows(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/teachers/add-many/",
            {
                "first_name": ["Bola", "Kemi"],
                "last_name": ["Ade", "Nwosu"],
                "phone": ["", ""],
                "email": ["", ""],
                "username": ["tunde.bello", ""],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Teacher.objects.count(), 3)  # two from setUp, Kemi added
        page = self.client.get("/teachers/add-many/done/")
        self.assertContains(page, "kemi.nwosu")
        self.assertContains(page, "already taken")
        self.assertContains(page, "still need attention")


class LogoGalleryTests(BaseSchoolTest):
    def upload(self, width=60, height=40, colour="red", label="Main logo"):
        return self.client.post(
            "/settings/",
            {
                "action": "upload_logo",
                "logo_label": label,
                "logo_file": SimpleUploadedFile(
                    "logo.png", png_bytes(width, height, colour), content_type="image/png"
                ),
            },
        )

    def test_upload_rotate_switch_and_remove(self):
        self.client.force_login(self.admin)
        response = self.upload()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SchoolLogo.objects.count(), 1)
        first = SchoolLogo.objects.get()
        school = SchoolSettings.get()
        self.assertEqual(school.logo.name, first.image.name)

        from PIL import Image

        with Image.open(first.image.path) as image:
            self.assertEqual(image.size, (60, 40))

        rotate = self.client.post(
            "/settings/", {"action": "rotate_logo", "logo_id": str(first.pk)}
        )
        self.assertEqual(rotate.status_code, 302)
        first.refresh_from_db()
        with Image.open(first.image.path) as image:
            self.assertEqual(image.size, (40, 60))

        self.upload(width=30, height=30, colour="blue", label="Anniversary")
        second = SchoolLogo.objects.exclude(pk=first.pk).get()
        self.assertEqual(SchoolSettings.get().logo.name, second.image.name)

        switch = self.client.post(
            "/settings/", {"action": "use_logo", "logo_id": str(first.pk)}
        )
        self.assertEqual(switch.status_code, 302)
        self.assertEqual(SchoolSettings.get().logo.name, first.image.name)

        self.client.post("/settings/", {"action": "delete_logo", "logo_id": str(first.pk)})
        self.assertFalse(SchoolLogo.objects.filter(pk=first.pk).exists())
        self.assertEqual(SchoolSettings.get().logo.name, second.image.name)

        self.client.post("/settings/", {"action": "delete_logo", "logo_id": str(second.pk)})
        self.assertFalse(SchoolSettings.get().logo)

    def test_oversized_or_non_image_upload_is_refused(self):
        self.client.force_login(self.admin)
        big = SimpleUploadedFile(
            "huge.png", b"0" * (4 * 1024 * 1024 + 10), content_type="image/png"
        )
        response = self.client.post("/settings/", {"action": "upload_logo", "logo_file": big})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SchoolLogo.objects.count(), 0)

        text = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
        self.client.post("/settings/", {"action": "upload_logo", "logo_file": text})
        self.assertEqual(SchoolLogo.objects.count(), 0)


class RecordSheetTests(BaseSchoolTest):
    def setUp(self):
        super().setUp()
        AssessmentCategory.objects.create(name="First CA", max_score=20, sort_order=1)
        AssessmentCategory.objects.create(name="Examination", max_score=80, sort_order=2)
        self.assignment = TeacherAssignment.objects.create(
            teacher=self.teacher,
            classroom=self.classroom,
            subject=self.subject,
            session=self.session,
        )
        self.sheet, _ = get_or_create_sheet(self.assignment, self.term)
        self.make_student("Ada", "Okafor")
        self.make_student("Chidi", "Eze", "M")

    def test_teacher_and_admin_can_print_the_record_sheet(self):
        self.client.force_login(self.teacher.user)
        response = self.client.get(f"/score-sheets/{self.sheet.pk}/record-sheet.pdf")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn("Record_sheet_", response["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"%PDF"))

        self.client.force_login(self.admin)
        admin_response = self.client.get(f"/score-sheets/{self.sheet.pk}/record-sheet.pdf")
        self.assertEqual(admin_response.status_code, 200)

    def test_another_teacher_is_refused(self):
        self.client.force_login(self.other_teacher.user)
        response = self.client.get(f"/score-sheets/{self.sheet.pk}/record-sheet.pdf")
        self.assertEqual(response.status_code, 403)


class SelfRegistrationTests(BaseSchoolTest):
    def claim(self):
        return self.client.post(
            "/m/classes/",
            {"classroom": str(self.classroom.pk), "subject": str(self.subject.pk)},
        )

    def test_teacher_claim_creates_sheet_and_opens_it(self):
        self.client.force_login(self.teacher.user)
        response = self.claim()
        assignment = TeacherAssignment.objects.get(
            teacher=self.teacher, classroom=self.classroom, subject=self.subject
        )
        sheet = ScoreSheet.objects.get(assignment=assignment, term=self.term)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"/m/sheet/{sheet.pk}/")
        self.assertEqual(sheet.status, ScoreSheet.Status.DRAFT)

        page = self.client.get(response.url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Mathematics")

        # Claiming again reuses the same sheet.
        again = self.claim()
        self.assertEqual(again.url, f"/m/sheet/{sheet.pk}/")
        self.assertEqual(ScoreSheet.objects.count(), 1)

    def test_claim_is_refused_when_another_teacher_has_it(self):
        self.client.force_login(self.teacher.user)
        self.claim()
        self.client.force_login(self.other_teacher.user)
        response = self.claim()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/m/classes/")
        self.assertEqual(TeacherAssignment.objects.count(), 1)
        self.assertEqual(TeacherAssignment.objects.get().teacher, self.teacher)

    def test_claim_is_refused_for_subject_not_offered_by_the_class(self):
        physics = Subject.objects.create(name="Physics", code="PHY")
        self.client.force_login(self.teacher.user)
        response = self.client.post(
            "/m/classes/",
            {"classroom": str(self.classroom.pk), "subject": str(physics.pk)},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/m/classes/")
        self.assertFalse(TeacherAssignment.objects.exists())


class HelpAndDashboardTests(BaseSchoolTest):
    def test_help_page_renders_the_guide(self):
        self.client.force_login(self.admin)
        response = self.client.get("/help/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Getting started")
        self.assertContains(response, "record sheet")
        self.assertContains(response, "How to Use")
        self.assertContains(response, "Import patterned results")
        self.assertContains(response, "sporting houses")
        self.assertContains(response, "Sharing the link")
        self.assertContains(response, "Form teachers")

    def test_dashboard_shows_setup_checklist_until_complete(self):
        self.client.force_login(self.admin)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Getting started")
        self.assertContains(response, 'data-tour="setup"')
        self.assertContains(response, "CHERITH SCHOOLS")

    def test_teacher_phone_portal_help_and_manifest(self):
        self.client.force_login(self.teacher.user)
        help_page = self.client.get("/m/help/")
        self.assertEqual(help_page.status_code, 200)
        self.assertContains(help_page, "Score Sheet")
        self.assertContains(help_page, "Import patterned results")
        self.assertContains(help_page, "My Class")

        manifest = self.client.get("/m/manifest.webmanifest")
        payload = manifest.json()
        self.assertIn("CHERITH SCHOOLS", payload["name"])
        self.assertEqual(payload["short_name"], "CHERITH")

    def test_connection_page_shows_the_sign_up_state(self):
        self.client.force_login(self.admin)
        page = self.client.get("/connect/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Teacher sign-up")
        self.assertContains(page, "New teacher? Create your account")

    def test_shareable_join_links_and_qr(self):
        school = SchoolSettings.get()
        school.teacher_signup_code_hash = hash_code("SHARECODE")
        school.save(update_fields=["teacher_signup_code_hash", "updated_at"])
        self.client.force_login(self.admin)

        connect = self.client.get("/connect/")
        self.assertContains(connect, "Copy link")
        self.assertContains(connect, "WhatsApp")
        self.assertContains(connect, "data-share-link")
        self.assertTrue(connect.context["share_url"].endswith("/m/join/"))
        self.assertTrue(connect.context["join_ip_url"].endswith("/m/join/"))
        self.assertIn(connect.context["share_url"], connect.context["share_text"])

        dashboard = self.client.get("/")
        self.assertContains(dashboard, "data-copy-link")
        self.assertContains(dashboard, "WhatsApp")

        qr = self.client.get("/qr.png?target=https%3A%2F%2Fexample.test%2Fm%2Fjoin%2F")
        self.assertEqual(qr.status_code, 200)
        self.assertTrue(qr.content.startswith(b"\x89PNG"))


class MobileAccountTests(BaseSchoolTest):
    def test_password_change_rejects_wrong_current_password(self):
        self.client.force_login(self.teacher.user)
        response = self.client.post(
            "/m/profile/",
            {
                "current_password": "not-my-password",
                "new_password1": "NewPassw0rd!",
                "new_password2": "NewPassw0rd!",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "That is not your current password.")
        self.teacher.user.refresh_from_db()
        self.assertTrue(self.teacher.user.check_password("Passw0rd123!"))

    def test_password_change_saves_new_password_and_keeps_session(self):
        self.client.force_login(self.teacher.user)
        response = self.client.post(
            "/m/profile/",
            {
                "current_password": "Passw0rd123!",
                "new_password1": "NewPassw0rd!",
                "new_password2": "NewPassw0rd!",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Password changed")
        self.teacher.user.refresh_from_db()
        self.assertTrue(self.teacher.user.check_password("NewPassw0rd!"))
        self.assertEqual(self.client.get("/m/profile/").status_code, 200)

    def test_password_change_requires_matching_confirmation(self):
        self.client.force_login(self.teacher.user)
        response = self.client.post(
            "/m/profile/",
            {
                "current_password": "Passw0rd123!",
                "new_password1": "NewPassw0rd!",
                "new_password2": "DifferentPass1!",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The two new passwords do not match.")
        self.teacher.user.refresh_from_db()
        self.assertTrue(self.teacher.user.check_password("Passw0rd123!"))


class SignUpTests(BaseSchoolTest):
    def setUp(self):
        super().setUp()
        self.school = SchoolSettings.get()

    def enable(self, code="SCHOOLCODE"):
        self.school.teacher_signup_code_hash = hash_code(code)
        self.school.save(update_fields=["teacher_signup_code_hash"])

    def signup(self, **overrides):
        data = {
            "first_name": "Amaka",
            "last_name": "Nwosu",
            "phone": "08031234567",
            "password1": "Passw0rd123!",
            "password2": "Passw0rd123!",
            "code": "SCHOOLCODE",
        }
        data.update(overrides)
        return self.client.post("/m/join/", data)

    def test_sign_up_is_off_until_the_administrator_creates_a_code(self):
        page = self.client.get("/m/join/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Teacher sign-up is switched off")

        response = self.signup()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/login/")
        self.assertFalse(User.objects.filter(first_name="Amaka").exists())
        self.assertEqual(Teacher.objects.count(), 2)

    def test_a_wrong_school_code_creates_nothing(self):
        self.enable()
        response = self.signup(code="WRONGCODE")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "not correct")
        self.assertFalse(User.objects.filter(first_name="Amaka").exists())

    def test_a_valid_code_creates_the_account_and_opens_the_setup_screen(self):
        self.enable()
        page = self.client.get("/m/join/")
        self.assertContains(page, "School sign-up code")

        response = self.signup()
        self.assertEqual(response.status_code, 302)
        # First thing a new teacher sees is the quick lesson, then setup.
        self.assertEqual(response.url, "/m/lesson/?next=%2Fm%2Fsetup%2F")

        teacher = Teacher.objects.get(user__first_name="AMAKA")
        self.assertEqual(teacher.user.username, "amaka.nwosu")
        self.assertTrue(teacher.user.check_password("Passw0rd123!"))
        self.assertEqual(teacher.phone, "08031234567")
        self.assertEqual(str(teacher.user.pk), self.client.session["_auth_user_id"])

        page = self.client.get("/m/setup/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Choose everything you teach")
        self.assertContains(page, "Mathematics")

    def test_mismatched_passwords_are_refused(self):
        self.enable()
        response = self.signup(password2="DifferentPass1!")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The two passwords do not match.")
        self.assertFalse(User.objects.filter(first_name="Amaka").exists())

    def test_a_second_teacher_with_the_same_name_gets_a_numbered_username(self):
        self.enable()
        response = self.signup(first_name="Tunde", last_name="Bello")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(username="tunde.bello2").exists())


class TeacherSetupTests(BaseSchoolTest):
    def setUp(self):
        super().setUp()
        self.english = Subject.objects.create(name="English Language", code="ENG")
        ClassSubject.objects.create(classroom=self.classroom, subject=self.english)

    def offer(self, subject=None):
        return f"{self.classroom.pk}:{(subject or self.subject).pk}"

    def test_one_tick_per_subject_creates_every_sheet(self):
        self.client.force_login(self.teacher.user)
        response = self.client.post(
            "/m/setup/", {"offer": [self.offer(), self.offer(self.english)]}
        )
        self.assertEqual(response.status_code, 302)
        # A teacher who has not finished the first-login lesson is sent there first.
        self.assertEqual(response.url, "/m/lesson/?next=%2Fm%2F")
        self.assertEqual(TeacherAssignment.objects.filter(teacher=self.teacher).count(), 2)
        self.assertEqual(
            ScoreSheet.objects.filter(
                term=self.term, assignment__teacher=self.teacher
            ).count(),
            2,
        )

        home = self.client.get("/m/")
        self.assertContains(home, "Mathematics")
        self.assertContains(home, "English Language")

    def test_a_subject_taken_by_another_teacher_is_reported_and_left_alone(self):
        TeacherAssignment.objects.create(
            teacher=self.other_teacher,
            classroom=self.classroom,
            subject=self.subject,
            session=self.session,
        )
        self.client.force_login(self.teacher.user)
        response = self.client.post("/m/setup/", {"offer": [self.offer()]}, follow=True)
        self.assertContains(response, "Already taken by another teacher")
        self.assertEqual(TeacherAssignment.objects.count(), 1)
        self.assertEqual(TeacherAssignment.objects.get().teacher, self.other_teacher)

    def test_a_subject_the_class_does_not_offer_is_ignored(self):
        art = Subject.objects.create(name="Fine Art", code="ART")
        self.client.force_login(self.teacher.user)
        response = self.client.post("/m/setup/", {"offer": [self.offer(art)]}, follow=True)
        self.assertContains(response, "No subjects were selected.")
        self.assertFalse(TeacherAssignment.objects.exists())

    def test_form_teacher_claim_needs_the_class_code(self):
        self.client.force_login(self.teacher.user)
        response = self.client.post(
            "/m/setup/",
            {
                "is_form_teacher": "1",
                "form_class": str(self.classroom.pk),
                "form_code": "ANYCODE",
            },
            follow=True,
        )
        self.assertContains(response, "has no form teacher code yet")
        self.assertFalse(FormTeacherAssignment.objects.exists())

    def test_form_teacher_claim_rejects_a_wrong_code(self):
        self.classroom.form_code_hash = hash_code("CLASSCODE")
        self.classroom.save(update_fields=["form_code_hash"])
        self.client.force_login(self.teacher.user)
        response = self.client.post(
            "/m/setup/",
            {
                "is_form_teacher": "1",
                "form_class": str(self.classroom.pk),
                "form_code": "WRONGCODE",
            },
            follow=True,
        )
        self.assertContains(response, "not the form teacher code")
        self.assertFalse(FormTeacherAssignment.objects.exists())

    def test_form_teacher_claim_with_the_class_code_opens_the_folder(self):
        self.classroom.form_code_hash = hash_code("CLASSCODE")
        self.classroom.save(update_fields=["form_code_hash"])
        self.client.force_login(self.teacher.user)
        response = self.client.post(
            "/m/setup/",
            {
                "offer": [self.offer()],
                "is_form_teacher": "1",
                "form_class": str(self.classroom.pk),
                "form_code": "CLASSCODE",
            },
            follow=True,
        )
        self.assertContains(response, "You are now the form teacher of JSS 1 A")
        self.assertEqual(FormTeacherAssignment.objects.get().teacher, self.teacher)
        # Finishing the quick lesson lands on the portal home with the folder.
        home = self.client.post("/m/lesson/", {"next": "/m/"}, follow=True)
        self.assertContains(home, "My class folder")

    def test_a_class_that_already_has_a_form_teacher_is_protected(self):
        FormTeacherAssignment.objects.create(
            classroom=self.classroom, session=self.session, teacher=self.other_teacher
        )
        self.classroom.form_code_hash = hash_code("CLASSCODE")
        self.classroom.save(update_fields=["form_code_hash"])
        self.client.force_login(self.teacher.user)
        response = self.client.post(
            "/m/setup/",
            {
                "is_form_teacher": "1",
                "form_class": str(self.classroom.pk),
                "form_code": "CLASSCODE",
            },
            follow=True,
        )
        self.assertContains(response, "is already the form teacher of JSS 1 A")
        self.assertEqual(FormTeacherAssignment.objects.get().teacher, self.other_teacher)


class FormFolderTests(BaseSchoolTest):
    def setUp(self):
        super().setUp()
        self.student = self.make_student()
        Enrollment.objects.create(
            student=self.student, classroom=self.classroom, session=self.session
        )
        FormTeacherAssignment.objects.create(
            classroom=self.classroom, session=self.session, teacher=self.teacher
        )
        assignment = TeacherAssignment.objects.create(
            teacher=self.other_teacher,
            classroom=self.classroom,
            subject=self.subject,
            session=self.session,
        )
        self.sheet, _ = get_or_create_sheet(assignment, self.term)
        self.folder_url = f"/m/class/{self.classroom.pk}/"
        self.student_url = f"/m/class/{self.classroom.pk}/student/{self.student.pk}/"

    def test_the_form_teacher_sees_subjects_and_students(self):
        self.client.force_login(self.teacher.user)
        folder = self.client.get(self.folder_url)
        self.assertEqual(folder.status_code, 200)
        self.assertContains(folder, "Mathematics")
        self.assertContains(folder, "OKAFOR ADA")

        sheet = self.client.get(self.student_url)
        self.assertEqual(sheet.status_code, 200)
        self.assertContains(sheet, "Attendance and remarks")

    def test_another_teacher_cannot_open_the_folder(self):
        self.client.force_login(self.other_teacher.user)
        self.assertEqual(self.client.get(self.folder_url).status_code, 403)
        self.assertEqual(self.client.get(self.student_url).status_code, 403)

    def test_an_examinations_officer_can_read_but_not_write(self):
        exams = User.objects.create_user(
            username="exams.test", password="Passw0rd123!", role=User.Role.EXAMS
        )
        self.client.force_login(exams)
        self.assertEqual(self.client.get(self.folder_url).status_code, 200)
        page = self.client.get(self.student_url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "only the form teacher writes the remarks")

        response = self.client.post(
            self.student_url,
            {
                "present": "16",
                "total": "20",
                "class_remark": "Good.",
                "principal_remark": "Well done.",
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_the_form_teacher_writes_both_remarks(self):
        self.client.force_login(self.teacher.user)
        self.client.get(self.student_url)  # builds the summary from current scores
        response = self.client.post(
            self.student_url,
            {
                "present": "18",
                "total": "20",
                "class_remark": "A steady term with good conduct.",
                "principal_remark": "Keep it up next term.",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.student_url)

        summary = ResultSummary.objects.get(student=self.student, term=self.term)
        self.assertEqual(summary.attendance_present, 18)
        self.assertEqual(summary.attendance_total, 20)
        self.assertEqual(summary.class_teacher_remark, "A steady term with good conduct.")
        self.assertEqual(summary.principal_remark, "Keep it up next term.")

        entry = AuditLog.objects.get(action="result.remarks_updated")
        self.assertEqual(entry.detail["student"], "ADA OKAFOR")
        self.assertEqual(entry.detail["after"]["present"], 18)

    def test_impossible_attendance_is_refused(self):
        self.client.force_login(self.teacher.user)
        self.client.get(self.student_url)
        response = self.client.post(
            self.student_url,
            {"present": "25", "total": "20", "class_remark": "", "principal_remark": ""},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "0 ≤ present ≤ total ≤ 400")
        summary = ResultSummary.objects.get(student=self.student, term=self.term)
        self.assertEqual(summary.attendance_present, 0)

    def test_an_insulting_remark_is_refused(self):
        self.client.force_login(self.teacher.user)
        self.client.get(self.student_url)
        response = self.client.post(
            self.student_url,
            {
                "present": "18",
                "total": "20",
                "class_remark": "A stupid performance.",
                "principal_remark": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "respectful of the student")
        summary = ResultSummary.objects.get(student=self.student, term=self.term)
        self.assertEqual(summary.class_teacher_remark, "")

    def test_a_student_outside_the_class_is_not_found(self):
        outsider = self.make_student("Chidi", "Eze", "M")
        self.client.force_login(self.teacher.user)
        response = self.client.get(
            f"/m/class/{self.classroom.pk}/student/{outsider.pk}/"
        )
        self.assertEqual(response.status_code, 404)


class FormRemarkApiTests(BaseSchoolTest):
    """Autosave endpoint used by the remarks screen on the phone."""

    def setUp(self):
        super().setUp()
        self.student = self.make_student()
        Enrollment.objects.create(
            student=self.student, classroom=self.classroom, session=self.session
        )
        FormTeacherAssignment.objects.create(
            classroom=self.classroom, session=self.session, teacher=self.teacher
        )
        self.student_url = f"/m/class/{self.classroom.pk}/student/{self.student.pk}/"

    def payload(self, **overrides):
        data = {
            "present": "18",
            "total": "20",
            "class_remark": "A steady term with good conduct.",
            "principal_remark": "Keep it up next term.",
        }
        data.update(overrides)
        return data

    def post_json(self, data, user=None):
        account = user or self.teacher
        if hasattr(account, "user"):
            account = account.user
        self.client.force_login(account)
        return self.client.post(
            self.student_url, data=json.dumps(data), content_type="application/json"
        )

    def test_autosave_writes_remarks_and_returns_them(self):
        response = self.post_json(self.payload())
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["saved"]["present"], 18)
        self.assertEqual(body["saved"]["total"], 20)

        summary = ResultSummary.objects.get(student=self.student, term=self.term)
        self.assertEqual(summary.attendance_present, 18)
        self.assertEqual(summary.attendance_total, 20)
        self.assertEqual(summary.class_teacher_remark, "A steady term with good conduct.")
        self.assertEqual(summary.principal_remark, "Keep it up next term.")
        self.assertTrue(AuditLog.objects.filter(action="result.remarks_updated").exists())

    def test_autosave_collapses_whitespace_in_remarks(self):
        response = self.post_json(self.payload(class_remark="  Good   progress.  "))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["saved"]["class_remark"], "Good progress.")

    def test_autosave_refuses_impossible_attendance_and_keeps_old_values(self):
        self.post_json(self.payload())
        response = self.post_json(self.payload(present="25", total="20"))
        self.assertEqual(response.status_code, 400)
        self.assertIn("0 ≤ present ≤ total ≤ 400", response.json()["error"])
        summary = ResultSummary.objects.get(student=self.student, term=self.term)
        self.assertEqual(summary.attendance_present, 18)

    def test_autosave_refuses_an_insulting_remark(self):
        response = self.post_json(self.payload(class_remark="This lazy student."))
        self.assertEqual(response.status_code, 400)
        self.assertIn("respectful of the student", response.json()["error"])
        summary = ResultSummary.objects.get(student=self.student, term=self.term)
        self.assertEqual(summary.class_teacher_remark, "")

    def test_autosave_rejects_an_incomplete_payload(self):
        response = self.post_json({"present": "18", "total": "20"})
        self.assertEqual(response.status_code, 400)
        summary = ResultSummary.objects.get(student=self.student, term=self.term)
        self.assertEqual(summary.attendance_present, 0)

    def test_another_teacher_gets_a_json_refusal(self):
        response = self.post_json(self.payload(), user=self.other_teacher)
        self.assertEqual(response.status_code, 403)
        self.assertIn("form teacher", response.json()["error"])

    def test_an_examinations_officer_gets_a_json_refusal(self):
        exams = User.objects.create_user(
            username="exams.api", password="Passw0rd123!", role=User.Role.EXAMS
        )
        response = self.post_json(self.payload(), user=exams)
        self.assertEqual(response.status_code, 403)

    def test_signed_out_autosave_gets_a_json_401(self):
        response = self.client.post(
            self.student_url, data=json.dumps(self.payload()), content_type="application/json"
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "Sign in required.")

    def test_the_page_loads_the_autosave_script(self):
        self.client.force_login(self.teacher.user)
        page = self.client.get(self.student_url)
        self.assertContains(page, 'id="remarks-form"')
        self.assertContains(page, "mobile/remarks.js")
        self.assertContains(page, "Changes save automatically")


class FormTeacherAdminTests(BaseSchoolTest):
    def test_admin_sets_the_form_teacher_from_the_class_page(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/academics/classes/",
            {
                "action": "assign_form_teacher",
                "arm_id": str(self.classroom.pk),
                "teacher_id": str(self.teacher.pk),
            },
            follow=True,
        )
        self.assertContains(response, "is now the form teacher of JSS 1 A")
        self.assertEqual(FormTeacherAssignment.objects.get().teacher, self.teacher)

    def test_new_class_code_is_shown_once_and_matches_the_stored_hash(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/academics/classes/",
            {"action": "new_form_code", "arm_id": str(self.classroom.pk)},
            follow=True,
        )
        self.classroom.refresh_from_db()
        match = re.search(r"Class code for JSS 1 A: ([A-Z2-9]{8})", response.content.decode())
        self.assertIsNotNone(match)
        self.assertTrue(check_password(match.group(1), self.classroom.form_code_hash))
        self.assertContains(response, "cannot be shown again")

        page = self.client.get("/academics/classes/")
        self.assertNotContains(page, match.group(1))

    def test_clearing_the_class_code(self):
        self.classroom.form_code_hash = hash_code("CLASSCODE")
        self.classroom.save(update_fields=["form_code_hash"])
        self.client.force_login(self.admin)
        self.client.post(
            "/academics/classes/",
            {"action": "clear_form_code", "arm_id": str(self.classroom.pk)},
        )
        self.classroom.refresh_from_db()
        self.assertEqual(self.classroom.form_code_hash, "")

    def test_admin_creates_and_turns_off_the_school_sign_up_code(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/settings/", {"action": "generate_signup_code"}, follow=True
        )
        school = SchoolSettings.get()
        match = re.search(r"teachers this code: ([A-Z2-9]{8})", response.content.decode())
        self.assertIsNotNone(match)
        self.assertTrue(check_password(match.group(1), school.teacher_signup_code_hash))
        self.assertContains(response, "Teacher sign-up is on")

        self.client.post("/settings/", {"action": "disable_signup"}, follow=True)
        school.refresh_from_db()
        self.assertEqual(school.teacher_signup_code_hash, "")


class ScoreSheetPickerTests(BaseSchoolTest):
    """Daily teacher flow: Score Sheet -> What class? -> subject -> names."""

    def setUp(self):
        super().setUp()
        self.english = Subject.objects.create(name="English", code="ENG")
        self.art = Subject.objects.create(name="Art", code="ART")
        ClassSubject.objects.create(classroom=self.classroom, subject=self.english)
        ClassSubject.objects.create(classroom=self.classroom, subject=self.art)

        js2 = SchoolClass.objects.create(name="JSS 2", sort_order=2)
        self.classroom2 = Classroom.objects.create(school_class=js2, arm="A")
        ClassSubject.objects.create(classroom=self.classroom2, subject=self.subject)

        def sheet_for(teacher, room, subject):
            assignment = TeacherAssignment.objects.create(
                teacher=teacher, classroom=room, subject=subject, session=self.session
            )
            sheet, _ = get_or_create_sheet(assignment, self.term)
            return sheet

        # Tunde teaches JSS 1 Maths + English. Ngozi teaches JSS 1 Art + JSS 2 Maths.
        self.maths_sheet = sheet_for(self.teacher, self.classroom, self.subject)
        sheet_for(self.teacher, self.classroom, self.english)
        sheet_for(self.other_teacher, self.classroom, self.art)
        sheet_for(self.other_teacher, self.classroom2, self.subject)

    def test_picker_shows_only_the_teachers_own_classes(self):
        self.client.force_login(self.teacher.user)
        response = self.client.get("/m/sheets/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "What class?")
        self.assertContains(response, "JSS 1 A")
        self.assertContains(response, "Mathematics")
        self.assertContains(response, "English")
        self.assertNotContains(response, "JSS 2 A")
        self.assertNotContains(response, "Art")

    def test_class_with_two_subjects_lists_only_her_subjects(self):
        self.client.force_login(self.teacher.user)
        response = self.client.get(f"/m/sheets/class/{self.classroom.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mathematics")
        self.assertContains(response, "English")
        self.assertNotContains(response, "Art")
        self.assertContains(response, f"/m/sheet/{self.maths_sheet.pk}/")

    def test_class_with_one_subject_goes_straight_to_its_sheet(self):
        ClassSubject.objects.create(classroom=self.classroom2, subject=self.english)
        assignment = TeacherAssignment.objects.create(
            teacher=self.teacher, classroom=self.classroom2,
            subject=self.english, session=self.session,
        )
        sheet, _ = get_or_create_sheet(assignment, self.term)
        self.client.force_login(self.teacher.user)
        response = self.client.get(f"/m/sheets/class/{self.classroom2.pk}/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"/m/sheet/{sheet.pk}/")

    def test_another_teachers_class_is_refused(self):
        self.client.force_login(self.teacher.user)
        response = self.client.get(f"/m/sheets/class/{self.classroom2.pk}/")
        self.assertEqual(response.status_code, 403)

    def test_score_sheet_has_assessment_tabs_and_no_submit_button(self):
        AssessmentCategory.objects.create(name="First CA", max_score=20, sort_order=1)
        AssessmentCategory.objects.create(
            name="Classwork", max_score=10, sort_order=2, is_compulsory=False
        )
        student = self.make_student()
        Enrollment.objects.create(
            student=student, classroom=self.classroom, session=self.session
        )
        self.client.force_login(self.teacher.user)
        response = self.client.get(f"/m/sheet/{self.maths_sheet.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-assessment-tab")
        self.assertContains(response, "First CA")
        self.assertContains(response, "Classwork")
        self.assertContains(response, student.formal_name)
        self.assertNotContains(response, 'id="submit-sheet"')


class StarterAssessmentTests(BaseSchoolTest):
    def test_starter_set_has_classwork_and_project_and_totals_100(self):
        items = starter_categories()
        self.assertEqual(
            [item["name"] for item in items],
            ["First CA", "Second CA", "Classwork", "Project", "Examination"],
        )
        self.assertEqual(sum(item["max_score"] for item in items), 100)
        by_name = {item["name"]: item for item in items}
        self.assertFalse(by_name["Classwork"]["is_compulsory"])
        self.assertFalse(by_name["Project"]["is_compulsory"])
        self.assertTrue(by_name["First CA"]["is_compulsory"])
        self.assertTrue(by_name["Examination"]["is_compulsory"])


class FormTeacherPrintTests(BaseSchoolTest):
    """The form teacher prints her class from her phone, without publishing."""

    def setUp(self):
        super().setUp()
        self.student = self.make_student()
        self.student2 = self.make_student("Chidi", "Eze", "M")
        for student in (self.student, self.student2):
            Enrollment.objects.create(
                student=student, classroom=self.classroom, session=self.session
            )
        FormTeacherAssignment.objects.create(
            classroom=self.classroom, session=self.session, teacher=self.teacher
        )
        assignment = TeacherAssignment.objects.create(
            teacher=self.other_teacher, classroom=self.classroom,
            subject=self.subject, session=self.session,
        )
        self.sheet, _ = get_or_create_sheet(assignment, self.term)
        category = AssessmentCategory.objects.create(
            name="First CA", max_score=20, sort_order=1
        )
        ScoreEntry.objects.create(
            sheet=self.sheet, student=self.student, category=category,
            status=ScoreEntry.Status.SCORED, raw_score=15,
        )
        self.print_url = f"/m/class/{self.classroom.pk}/print/"
        self.student_print_url = (
            f"/m/class/{self.classroom.pk}/student/{self.student.pk}/print/"
        )

    def test_confirmation_page_names_incomplete_students(self):
        self.client.force_login(self.teacher.user)
        response = self.client.get(self.print_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Print report cards")
        self.assertContains(response, "1 of 2 results complete")
        self.assertContains(response, self.student2.formal_name)

    def test_form_teacher_downloads_the_class_zip_without_publishing(self):
        self.client.force_login(self.teacher.user)
        response = self.client.get(f"{self.print_url}?download=1")
        self.assertEqual(response.status_code, 200)
        self.assertStartsWith(response["Content-Type"], "application/zip")
        self.assertEqual(response.content[:2], b"PK")
        summary = ResultSummary.objects.get(student=self.student, term=self.term)
        self.assertEqual(summary.subjects_complete, 1)
        self.assertNotEqual(summary.status, ResultSummary.Status.PUBLISHED)
        self.assertTrue(
            AuditLog.objects.filter(action="report.mobile_bulk_download").exists()
        )

    def test_form_teacher_prints_one_student_pdf(self):
        self.client.force_login(self.teacher.user)
        response = self.client.get(self.student_print_url)
        self.assertEqual(response.status_code, 200)
        self.assertStartsWith(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_another_teacher_cannot_print(self):
        self.client.force_login(self.other_teacher.user)
        self.assertEqual(self.client.get(self.print_url).status_code, 403)
        self.assertEqual(
            self.client.get(f"{self.print_url}?download=1").status_code, 403
        )
        self.assertEqual(self.client.get(self.student_print_url).status_code, 403)


class CherithProfileTests(TestCase):
    """Website details pre-fill a fresh installation of this app."""

    def setUp(self):
        self.media_dir = tempfile.mkdtemp(prefix="csr-profile-")
        self.settings_override = override_settings(MEDIA_ROOT=self.media_dir)
        self.settings_override.enable()

    def tearDown(self):
        self.settings_override.disable()
        shutil.rmtree(self.media_dir, ignore_errors=True)

    def test_profile_fills_school_details_classes_grades_and_crest(self):
        school = SchoolSettings.get()
        apply_school_profile(school)
        school.refresh_from_db()

        self.assertEqual(school.name, "CHERITH SCHOOLS")
        self.assertEqual(school.address, "No. 14 Agric Quarters")
        self.assertIn("09167266159", school.phone)
        self.assertEqual(school.email, "utsusounds@gmail.com")
        self.assertEqual(school.motto, "Catch Them Young")
        self.assertEqual(school.principal_name, "MRS CHINELU ADELEKE")
        self.assertEqual(str(school.next_term_begins), "2027-01-11")
        self.assertIn("private to the student", school.report_footer_note)
        self.assertFalse(school.is_configured)
        self.assertTrue(school.logo.name.endswith("cherith-logo.png"))
        self.assertTrue(
            SchoolLogo.objects.filter(image=school.logo.name).exists()
        )

        self.assertEqual(SchoolClass.objects.count(), 14)
        names = list(
            SchoolClass.objects.order_by("sort_order").values_list("name", flat=True)
        )
        self.assertEqual(names[0], "Nursery 1")
        self.assertEqual(names[-1], "SS 3")
        self.assertEqual(Classroom.objects.count(), 14)

        scale = GradeScale.objects.get(is_default=True)
        bands = {band.grade: band for band in scale.bands.all()}
        self.assertEqual(bands["A"].lower, 70)
        self.assertEqual(bands["E"].remark, "Needs improvement")
        self.assertEqual(bands["F"].upper, Decimal("29.99"))

        # An older mixed-case spelling is brought to full capitals.
        school.name = "CHERITh Schools"
        school.save(update_fields=["name"])

        # Re-applying creates no duplicates.
        result = apply_school_profile(school)
        school.refresh_from_db()
        self.assertEqual(school.name, "CHERITH SCHOOLS")
        self.assertEqual(result["filled"], ["name"])
        self.assertEqual(result["classes_created"], 0)
        self.assertEqual(SchoolClass.objects.count(), 14)

    def test_setup_page_shows_the_profile_already_set_up(self):
        response = self.client.get("/setup/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already set up")
        self.assertContains(response, "CHERITH SCHOOLS")
        self.assertContains(response, "Catch Them Young")
        self.assertContains(response, "MRS CHINELU ADELEKE")
        self.assertContains(response, "09167266159")
        self.assertContains(response, "/static/img/cherith-logo.png")
        # The school is never asked to re-enter its own identity.
        self.assertNotContains(response, 'id="id_name"')
        self.assertNotContains(response, 'id="id_address"')
        self.assertNotContains(response, 'id="id_phone"')

        login = self.client.get("/login/")
        self.assertContains(login, "/static/img/cherith-logo.png")
        self.assertContains(login, "CHERITH SCHOOLS")

    def test_minimal_setup_post_only_needs_dates_and_admin(self):
        response = self.client.post(
            "/setup/",
            {
                "session_name": "2026/2027",
                "term_number": "1",
                "session_start": "2026-09-01",
                "session_end": "2027-07-31",
                "term_start": "2026-09-01",
                "term_end": "2026-12-15",
                "next_term_begins": "2027-01-11",
                "admin_first_name": "Ada",
                "admin_last_name": "Boss",
                "admin_username": "boss.test",
                "admin_password": "Passw0rd123!",
                "admin_password2": "Passw0rd123!",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/")

        school = SchoolSettings.get()
        self.assertTrue(school.is_configured)
        self.assertEqual(school.name, "CHERITH SCHOOLS")
        self.assertEqual(school.motto, "Catch Them Young")
        self.assertIn("09167266159", school.phone)
        self.assertTrue(school.logo.name.endswith("cherith-logo.png"))
        self.assertEqual(SchoolClass.objects.count(), 14)
        self.assertTrue(User.objects.filter(username="boss.test", is_staff=True).exists())
        self.assertEqual(
            set(AssessmentCategory.objects.values_list("name", flat=True)),
            {"First CA", "Second CA", "Classwork", "Project", "Examination"},
        )


class UppercaseNameTests(BaseSchoolTest):
    def test_student_and_guardian_names_are_stored_and_shown_uppercase(self):
        student = Student.objects.create(
            first_name="adaeze", middle_name="grace", surname="okafor",
            gender="F", classroom=self.classroom, guardian_name="mr okafor",
        )
        student.refresh_from_db()
        self.assertEqual(student.first_name, "ADAEZE")
        self.assertEqual(student.surname, "OKAFOR")
        self.assertEqual(student.guardian_name, "MR OKAFOR")
        self.assertEqual(student.full_name, "ADAEZE GRACE OKAFOR")
        self.assertEqual(student.formal_name, "OKAFOR ADAEZE GRACE")

    def test_teacher_and_user_names_are_uppercase(self):
        teacher = create_teacher(
            first_name="funke", last_name="adeyemi", username="funke.test",
            password="Passw0rd123!",
        )
        teacher.user.refresh_from_db()
        self.assertEqual(teacher.user.first_name, "FUNKE")
        self.assertEqual(teacher.user.last_name, "ADEYEMI")
        self.assertEqual(teacher.user.get_full_name(), "FUNKE ADEYEMI")
        self.assertEqual(teacher.full_name, "FUNKE ADEYEMI")

    def test_principal_name_is_uppercase(self):
        school = SchoolSettings.get()
        school.principal_name = "Mrs Chinelu Adeleke"
        school.save(update_fields=["principal_name"])
        school.refresh_from_db()
        self.assertEqual(school.principal_name, "MRS CHINELU ADELEKE")

    def test_existing_mixed_case_names_display_uppercase(self):
        # Bypass save() normalisation to simulate an older stored record.
        User.objects.filter(pk=self.teacher.user.pk).update(first_name="Tunde")
        self.teacher.user.refresh_from_db()
        self.assertEqual(self.teacher.user.get_full_name(), "TUNDE BELLO")
        self.client.force_login(self.teacher.user)
        response = self.client.get("/m/")
        self.assertContains(response, "TUNDE")


class HouseAndPatternImportTests(BaseSchoolTest):
    def setUp(self):
        super().setUp()
        self.student = self.make_student()
        self.student2 = self.make_student("Chidi", "Eze", "M")
        for student in (self.student, self.student2):
            Enrollment.objects.create(
                student=student, classroom=self.classroom, session=self.session
            )
        self.first_ca = AssessmentCategory.objects.create(
            name="First CA", max_score=20, sort_order=1
        )
        self.exam = AssessmentCategory.objects.create(
            name="Examination", max_score=40, sort_order=2
        )
        assignment = TeacherAssignment.objects.create(
            teacher=self.teacher, classroom=self.classroom,
            subject=self.subject, session=self.session,
        )
        self.sheet, _ = get_or_create_sheet(assignment, self.term)
        self.import_url = f"/m/sheet/{self.sheet.pk}/import/"

    def test_admin_creates_a_house_with_a_colour(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/academics/houses/",
            {"action": "add_house", "name": "Grace House", "color": "#dc2626", "sort_order": 1, "is_active": "on"},
        )
        self.assertEqual(response.status_code, 302)
        house = House.objects.get(name="Grace House")
        self.assertEqual(house.color, "#dc2626")
        self.assertEqual(house.text_color, "#ffffff")
        page = self.client.get("/academics/houses/")
        self.assertContains(page, "GRACE HOUSE")

    def test_house_with_students_cannot_be_deleted(self):
        house = House.objects.create(name="Grace House", color="#2563eb")
        self.student.house = house
        self.student.save(update_fields=["house"])
        self.client.force_login(self.admin)
        self.client.post(
            "/academics/houses/",
            {"action": "delete_house", "house_id": str(house.pk)},
        )
        self.assertTrue(House.objects.filter(pk=house.pk).exists())

    def test_pasted_pattern_imports_scores_and_houses(self):
        pasted = (
            "Student Name\tHouse\tFirst CA\tExamination\n"
            "Ada Okafor\tGrace House\t15\t32\n"
            "Eze Chidi\tPraise House\t\t20\n"
            "Unknown Pupil\tGrace House\t10\t10\n"
        )
        self.client.force_login(self.teacher.user)
        response = self.client.post(self.import_url, {"paste": pasted})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"/m/sheet/{self.sheet.pk}/")

        self.student.refresh_from_db()
        self.student2.refresh_from_db()
        self.assertEqual(self.student.house.name, "Grace House")
        self.assertEqual(self.student2.house.name, "Praise House")
        first = ScoreEntry.objects.get(sheet=self.sheet, student=self.student, category=self.first_ca)
        exam = ScoreEntry.objects.get(sheet=self.sheet, student=self.student2, category=self.exam)
        self.assertEqual(str(first.raw_score), "15.00")
        self.assertEqual(str(exam.raw_score), "20.00")
        # The blank First CA cell for Chidi was skipped, not saved as zero.
        self.assertFalse(
            ScoreEntry.objects.filter(
                sheet=self.sheet, student=self.student2, category=self.first_ca
            ).exists()
        )

    def test_uploaded_workbook_imports_the_same_pattern(self):
        from io import BytesIO

        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["Student Name", "House", "First CA"])
        sheet.append(["Ada Okafor", "Grace House", 17])
        buffer = BytesIO()
        workbook.save(buffer)
        buffer.seek(0)
        upload = SimpleUploadedFile(
            "results.xlsx", buffer.read(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.client.force_login(self.teacher.user)
        response = self.client.post(self.import_url, {"file": upload})
        self.assertEqual(response.status_code, 302)
        entry = ScoreEntry.objects.get(sheet=self.sheet, student=self.student, category=self.first_ca)
        self.assertEqual(str(entry.raw_score), "17.00")

    def test_another_teacher_cannot_import_into_this_sheet(self):
        self.client.force_login(self.other_teacher.user)
        response = self.client.post(
            self.import_url, {"paste": "Ada Okafor\tGrace House\t15\n"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ScoreEntry.objects.filter(sheet=self.sheet).exists())

    def test_sheet_shows_photo_age_and_house(self):
        from django.core.files.base import ContentFile

        house = House.objects.create(name="Grace House", color="#2563eb")
        self.student.house = house
        self.student.date_of_birth = "2014-05-01"
        self.student.photo.save("ada.png", ContentFile(png_bytes()), save=False)
        self.student.save()
        self.client.force_login(self.teacher.user)
        response = self.client.get(f"/m/sheet/{self.sheet.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "student-avatar")
        self.assertContains(response, "Age ")
        self.assertContains(response, "GRACE HOUSE")

    def test_form_teacher_gets_my_class_tab_ordinary_teacher_does_not(self):
        FormTeacherAssignment.objects.create(
            classroom=self.classroom, session=self.session, teacher=self.teacher
        )
        self.client.force_login(self.teacher.user)
        home = self.client.get("/m/")
        self.assertContains(home, 'href="/m/class/"')

        self.client.force_login(self.other_teacher.user)
        other_home = self.client.get("/m/")
        self.assertNotContains(other_home, 'href="/m/class/"')


class LessonAndAssistantTests(BaseSchoolTest):
    def login(self, user):
        return self.client.post(
            "/login/",
            {"username": user.username, "password": "Passw0rd123!", "next": "/m/sheets/"},
        )

    def test_teacher_login_goes_to_lesson_until_completed(self):
        response = self.login(self.teacher.user)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("/m/lesson/"))
        self.assertIn("next=%2Fm%2Fsheets%2F", response.url)

        page = self.client.get("/m/lesson/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "What class?")
        self.assertContains(page, "Import patterned results")

        done = self.client.post("/m/lesson/", {"next": "/m/sheets/"})
        self.assertEqual(done.status_code, 302)
        self.assertEqual(done.url, "/m/sheets/")
        self.teacher.user.refresh_from_db()
        self.assertIsNotNone(self.teacher.user.onboarding_completed_at)

        self.client.logout()
        again = self.login(self.teacher.user)
        self.assertEqual(again.url, "/m/sheets/")

    def test_admin_login_skips_the_teacher_lesson(self):
        response = self.login(self.admin)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/m/sheets/")

    def test_assistant_answers_teacher_questions(self):
        cases = {
            "How do I import Excel results?": "import_excel",
            "Where do I print report cards?": "print_reports",
            "My phone lost Wi-Fi, are my scores saved?": "offline_saving",
            "The connection is not private, what is this certificate?": "connection_certificate",
            "Where do I write the principal remark as form teacher?": "form_teacher",
            "How do I join with the school code?": "join_login_setup",
            "What does the house colour and age mean?": "houses_age_photo",
        }
        for question, topic in cases.items():
            with self.subTest(question=question):
                self.assertEqual(answer_question(question)["id"], topic)
        fallback = answer_question("banana football weather today")
        self.assertEqual(fallback["id"], "fallback")
        self.assertTrue(fallback["suggestions"])

    def test_assistant_page_and_json_endpoint(self):
        self.client.force_login(self.teacher.user)
        page = self.client.get("/m/assistant/?q=How+do+I+import+Excel+results%3F")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Import patterned results")
        self.assertContains(page, "Ask CHERITH")

        data = self.client.get(
            "/m/assistant/?format=json&q=Where+do+I+print+report+cards%3F"
        )
        self.assertEqual(data.status_code, 200)
        payload = data.json()
        self.assertEqual(payload["id"], "print_reports")
        self.assertTrue(any(url == "/m/class/" for _label, url in payload["links"]))

        home = self.client.get("/m/")
        self.assertContains(home, "Ask CHERITH")
