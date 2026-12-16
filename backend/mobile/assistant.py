"""Ask CHERITH — a fully offline, on-device assistant for teachers.

This is not a cloud AI and needs no data/internet: it is a small,
deterministic knowledge base built from the app's own screens and
flows. It scores the teacher's question against topic keywords and
answers with the exact steps and the exact button/link to use in this
portal. Every answer is grounded in a real route in mobile/urls.py,
so the assistant teaches the app as it actually is on this host.
"""
import re

DEFAULT_SUGGESTIONS = [
    "How do I enter scores for my class?",
    "How do I import results from Excel?",
    "Where do I print report cards?",
    "My phone lost Wi-Fi — are my scores saved?",
    "What do the photo, age and house colour mean?",
    "How do I join or sign in?",
]

_FALLBACK = {
    "id": "fallback",
    "title": "I can help with that — try asking like this",
    "steps": [
        "I know this app's screens: joining and sign-in, choosing your subjects, entering scores, importing patterned Excel results, and — for form teachers — remarks and printing report cards.",
        "Ask in your own words, for example: “How do I import Excel results?”, “Where do I print report cards?”, or “My phone lost Wi-Fi, are my scores saved?”",
        "If your question is about adding students, houses or changing allocations, that is done by the administrator on the host computer — ask the administrator, or open the full guide below.",
    ],
    "links": [
        ("Replay the quick lesson", "/m/lesson/"),
        ("Full How to Use guide", "/m/help/"),
        ("Go to Score Sheet", "/m/sheets/"),
    ],
    "suggestions": DEFAULT_SUGGESTIONS,
}

TOPICS = [
    {
        "id": "import_excel",
        "title": "Import patterned results from Excel",
        "keywords": [
            "import", "excel", "paste", "upload", "pattern", "patterned",
            "spreadsheet", "xlsx", "csv", "already made", "already patterned",
        ],
        "steps": [
            "Open Score Sheet, choose your class, then tap your subject — you import into one subject sheet at a time.",
            "On the score sheet tap Import patterned results.",
            "Paste rows copied from Excel, or upload an .xlsx/.csv file. One row per student: Student Name, House, then each assessment column (First CA, Second CA, Classwork, Project, Examination).",
            "Leave a score cell blank to skip it — you can continue later from where you stopped.",
            "Tap Import scores. Saved scores go straight into each student’s result. Names that do not match this class, and scores outside the maximum, are reported to you by name.",
            "A house name in the pattern assigns that student to the house; its colour comes from Academics → Houses on the host.",
        ],
        "links": [("Go to Score Sheet", "/m/sheets/")],
        "suggestions": [
            "How do I enter scores for my class?",
            "What happens if a name is not found in my import?",
            "Where do I print report cards?",
        ],
    },
    {
        "id": "print_reports",
        "title": "Printing report cards (form teachers)",
        "keywords": [
            "print report", "print report cards", "printing", "print",
            "download report", "report cards", "report card", "class zip",
        ],
        "steps": [
            "Printing is done by the form teacher from My Class — the same portal, no separate login.",
            "Open My Class, then your class folder.",
            "Tap Print report cards at the top of the folder to download the whole class (one PDF per student), or open one student and tap Print report card for a single card.",
            "Before downloading you are shown how many students are complete. Students with missing subjects are named, and printed as Incomplete — finish those scores first if you can.",
            "On the desktop, Report cards downloads only published results; the phone path above is the form teacher’s ready-to-print path.",
        ],
        "links": [("Go to My Class folders", "/m/class/")],
        "suggestions": [
            "Where do I write the form teacher and principal remarks?",
            "How do I enter scores for my class?",
            "How do I import results from Excel?",
        ],
    },
    {
        "id": "enter_scores",
        "title": "Entering scores — Score Sheet → class → subject → names",
        "keywords": [
            "enter scores", "enter score", "add scores", "typing scores",
            "score sheet", "what class", "names appear", "student names",
            "first ca", "second ca", "assessment tabs", "autosave", "saves",
            "excused", "type the score", "marking",
        ],
        "steps": [
            "Tap Score Sheet at the bottom of the portal.",
            "It asks “What class?” — only classes allocated to you appear. Tap the class.",
            "Tap your subject in that class. All the student names for that class appear automatically from the host, with photo or initials, age and house colour.",
            "Use the assessment tabs at the top (First CA, Second CA, Classwork, Project, Examination) as each assessment happens through the term.",
            "Type the score next to the student. It saves to the school computer by itself and goes straight into that student’s result — there is no Submit button.",
            "A blank means missing, never zero. Use Excused / N/A for a student who did not sit that assessment.",
        ],
        "links": [("Go to Score Sheet", "/m/sheets/")],
        "suggestions": [
            "How do I import results from Excel instead of typing?",
            "My phone lost Wi-Fi — are my scores saved?",
            "I typed a wrong score, how do I correct it?",
        ],
    },
    {
        "id": "form_teacher",
        "title": "Form teacher features — My Class folder, remarks and printing",
        "keywords": [
            "form teacher", "my class", "class folder", "remark", "remarks",
            "principal remark", "principal comment", "attendance",
            "days present", "comment", "comments",
        ],
        "steps": [
            "You keep every normal teacher feature in this same portal — your own Score Sheets and imports work as usual.",
            "Your extra feature is My Class (bottom tab, and a section on Home). Open your class folder there.",
            "Every subject teacher’s saved scores arrive in the folder automatically. Open a student to see the full result sheet.",
            "On that student’s page write days present/total days, the form teacher’s remark and the principal’s remark — they autosave like scores.",
            "Tap Print report cards at the top of the folder for the whole class, or Print report card on a student for one card.",
            "You never edit another teacher’s scores. If a score is wrong, that teacher corrects it on her own sheet.",
        ],
        "links": [("Go to My Class folders", "/m/class/")],
        "suggestions": [
            "Where do I print report cards?",
            "How do I become form teacher of my class?",
            "How do I enter scores for my own subject?",
        ],
    },
    {
        "id": "join_login_setup",
        "title": "Joining, signing in and choosing your subjects",
        "keywords": [
            "sign up", "signup", "join", "log in", "login", "sign in",
            "sign-up code", "school code", "create account", "first time",
            "choose my subjects", "tick", "allocated", "setup",
        ],
        "steps": [
            "Connect to the school Wi-Fi, then open the link or scan the QR code your administrator shared (Connection page on the host).",
            "If sign-up is on, tap “New teacher? Create your account”, type the school sign-up code given to you privately by the administrator, and choose a password.",
            "Otherwise sign in with the username and temporary password from the administrator, then change your password under Account.",
            "The quick lesson appears first time you log in — finish it once. Then tick every class and subject you teach on the setup screen; a score sheet is created for each tick.",
            "If you are a form teacher, tick “Yes, I am the form teacher”, choose your class and type the class code from the administrator.",
            "Every day after that: Score Sheet → What class? → subject → names.",
        ],
        "links": [
            ("Create your account (join)", "/m/join/"),
            ("Choose my classes & subjects", "/m/setup/"),
            ("Replay the quick lesson", "/m/lesson/"),
        ],
        "suggestions": [
            "How do I enter scores for my class?",
            "My subject says taken by another teacher",
            "How do I change my password?",
        ],
    },
    {
        "id": "offline_saving",
        "title": "Offline saving — Wi-Fi drops and scores",
        "keywords": [
            "offline", "lost wifi", "lost wi-fi", "no network", "no internet",
            "server is down", "server down", "saved", "pending", "sync",
            "queue", "drafts", "work lost",
        ],
        "steps": [
            "Keep typing. Scores, attendance and remarks are kept safely on this phone first.",
            "The top banner turns yellow while entries are waiting. They are sent automatically as soon as the school server is reachable again — needing no button from you.",
            "A change is only marked Saved (blue) after the server confirms it was stored on the host.",
            "The queue card on Home links to Pending if anything still needs attention. Do not clear browser data on a shared phone mid-work; sign out and clear offline copies under Pending when finished.",
        ],
        "links": [("View pending sync", "/m/pending/")],
        "suggestions": [
            "How do I enter scores for my class?",
            "The server is down, where do I start it?",
            "How do I change my password?",
        ],
    },
    {
        "id": "connection_certificate",
        "title": "Connecting your phone — Wi-Fi, link and certificate",
        "keywords": [
            "certificate", "not private", "connection is not private",
            "connect", "wifi", "wi-fi", "qr code", "scan", "link does not open",
            "ip address", "schoolresult.local",
        ],
        "steps": [
            "Your phone must be on the school Wi-Fi — the same network as the host computer. Mobile data will not reach it.",
            "Open the shared link or scan the QR code from the host’s Connection page (the administrator can copy, share or WhatsApp it, and display the QR in the control panel).",
            "If the school name does not open, use the numeric IP link shown beside the QR on that page.",
            "A “connection is not private” warning is expected the first time: this is the school’s own certificate. Follow the one-time Android or iPhone certificate steps on the Connection page, given to you by the administrator. Scanning a QR code opens the address — it cannot install that trust by itself.",
            "After that, add the portal to your home screen from the browser menu so it opens like an app.",
        ],
        "links": [("Full How to Use guide", "/m/help/")],
        "suggestions": [
            "How do I join or sign in?",
            "My phone lost Wi-Fi — are my scores saved?",
            "How do I enter scores for my class?",
        ],
    },
    {
        "id": "houses_age_photo",
        "title": "Houses, colours, age and photos beside names",
        "keywords": [
            "house", "houses", "colour", "color", "grace house",
            "praise house", "age", "photo", "picture", "initials",
            "sporting",
        ],
        "steps": [
            "The coloured chip beside a student’s name is the student’s sporting house (for example GRACE HOUSE), in that house’s colour.",
            "Age comes from the student’s date of birth on the host record, and the photo (or initials if there is no photo) is the student’s photo on that record.",
            "The administrator sets the houses and their colours under Academics → Houses on the host computer, and assigns houses on the student form, in the student Excel import, or through the House column of a patterned-results import.",
            "If a photo, age or house is wrong or missing for a student, ask the administrator to update that student record — it then shows correctly everywhere, including report cards.",
        ],
        "links": [("Go to Score Sheet", "/m/sheets/")],
        "suggestions": [
            "How do I import results from Excel?",
            "How do I enter scores for my class?",
            "Where do I print report cards?",
        ],
    },
    {
        "id": "correction",
        "title": "Correcting a wrong score",
        "keywords": [
            "wrong score", "mistake", "correct", "correction", "fix a score",
            "changed my mind", "undo", "overwrite",
        ],
        "steps": [
            "Open the same score sheet (Score Sheet → your class → subject).",
            "Type the correct score over the old one — it saves to the host and updates that student’s result straight away. Every change is recorded.",
            "If the sheet is read-only (already closed by the administrator), ask the administrator or examinations officer to reopen/return it for correction on the desktop.",
            "Only the teacher who owns the sheet can change its scores.",
        ],
        "links": [("Go to Score Sheet", "/m/sheets/")],
        "suggestions": [
            "How do I enter scores for my class?",
            "How do I import results from Excel?",
        ],
    },
    {
        "id": "password_account",
        "title": "Password and account",
        "keywords": [
            "password", "change password", "forgot password", "reset password",
            "sign out", "logout", "account setting",
        ],
        "steps": [
            "Open Account at the bottom of the portal to change your password (current password, then the new one twice).",
            "If you forgot your password, ask the administrator to reset it from the teacher list on the host — you will get a temporary one to change at next sign-in.",
            "Always sign out on a shared phone. Unfinished offline changes stay on that phone and sync when your account signs in on it again.",
        ],
        "links": [("Go to Account", "/m/profile/")],
        "suggestions": [
            "How do I join or sign in?",
            "My phone lost Wi-Fi — are my scores saved?",
        ],
    },
    {
        "id": "paper_record",
        "title": "Paper record sheet — print, mark, then type",
        "keywords": [
            "paper", "print record sheet", "blank sheet", "mark on paper",
            "write on paper",
        ],
        "steps": [
            "Open your score sheet and tap Print record sheet.",
            "The PDF lists every student in the class and each assessment column, pre-filled with scores already entered.",
            "Mark the paper scores, then type them into the same sheet on your phone when ready — or import them with Import patterned results.",
        ],
        "links": [("Go to Score Sheet", "/m/sheets/")],
        "suggestions": [
            "How do I import results from Excel?",
            "How do I enter scores for my class?",
        ],
    },
    {
        "id": "setup_problems",
        "title": "Subject missing or taken by another teacher",
        "keywords": [
            "taken by", "not listed", "subject is missing", "no subjects",
            "not allocated", "cannot see my class", "no students",
            "names do not appear", "no term",
        ],
        "steps": [
            "First check you are looking at the right place: Score Sheet shows only classes and subjects allocated to you. Reopen Choose my subjects (from Score Sheet) and tick anything missing that is free.",
            "If a subject you teach is not listed at all, the administrator must first add it to that class under Academics → Subjects on the host.",
            "If it says “taken by” another teacher, that class-subject already has its one teacher for this session — ask the administrator to change the allocation if it is wrong.",
            "If names do not appear for a class, the administrator may need to enrol the students in that class for this session, or activate the session/term. Ask the administrator to check Students and Sessions & terms on the host.",
        ],
        "links": [
            ("Choose my classes & subjects", "/m/setup/"),
            ("Go to Score Sheet", "/m/sheets/"),
        ],
        "suggestions": [
            "How do I join or sign in?",
            "How do I enter scores for my class?",
        ],
    },
    {
        "id": "lesson_help",
        "title": "Quick lesson and full guide",
        "keywords": [
            "lesson", "tutorial", "guide", "manual", "teach me",
            "how to use the app", "instructions", "help page",
        ],
        "steps": [
            "The quick lesson teaches the everyday routine in six short steps and appears at first login until you finish it.",
            "Replay it any time from Account → Replay quick lesson, and read the full labelled guide under How to use.",
            "Most days you only need one path: Score Sheet → What class? → subject → type scores. Everything autosaves to the host.",
        ],
        "links": [
            ("Replay the quick lesson", "/m/lesson/"),
            ("Full How to Use guide", "/m/help/"),
        ],
        "suggestions": [
            "How do I enter scores for my class?",
            "How do I import results from Excel?",
            "Where do I print report cards?",
        ],
    },
]


def _normalise(text):
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).split())


def answer_question(question):
    """Return the best-matching topic answer for a teacher's question."""
    normalised = _normalise(question)
    tokens = set(normalised.split())
    best = None
    best_score = 0
    for topic in TOPICS:
        score = 0
        for keyword in topic["keywords"]:
            key = _normalise(keyword)
            if " " in key:
                if key in normalised:
                    score += 2 + len(key.split())
            elif key in tokens:
                score += 1
        if score > best_score:
            best = topic
            best_score = score
    if best is None or best_score == 0:
        return dict(_FALLBACK)
    return {
        "id": best["id"],
        "title": best["title"],
        "steps": best["steps"],
        "links": list(best["links"]),
        "suggestions": list(best.get("suggestions") or DEFAULT_SUGGESTIONS),
    }
