"""
What GUC Friend collects from the portal and CMS, using a GucSession.

A page that fails is skipped (logged by kind only, never by content) so
one broken page never loses the rest of a connect.
"""

from ..observability.logging import get_logger
from .client import CMS_BASE, PORTAL_BASE, GucAuthError, GucSession
from .extract import MAX_FILE_BYTES, SUPPORTED_EXTENSIONS, extension_of, extract_text, redact_credentials
from .parsers import (
    CmsCoursePage,
    CmsCourseRef,
    CmsFileRef,
    PortalItem,
    aspnet_form_fields,
    parse_attendance,
    parse_cms_course_page,
    parse_cms_courses,
    parse_course_grades,
    parse_exam_seats,
    parse_grade_course_options,
    parse_grades_overview,
    parse_notifications,
    parse_registered_courses,
    parse_schedule,
)

logger = get_logger("guc_sources")

GRADES_URL = PORTAL_BASE + "Grade/CheckGrade_01.aspx"

_PORTAL_PAGES = [
    ("notification", PORTAL_BASE + "Main/Notifications.aspx", parse_notifications),
    ("schedule", PORTAL_BASE + "Scheduling/GroupSchedule.aspx", parse_schedule),
    ("attendance", PORTAL_BASE + "Attendance/ClassAttendance_ViewStudentAttendance_001.aspx", parse_attendance),
    ("exam_seat", PORTAL_BASE + "Exam/ViewExamSeat_01.aspx", parse_exam_seats),
    ("registration", PORTAL_BASE + "Registration/CourseRegistrationView_001.aspx", parse_registered_courses),
]


def _collect_grades(session: GucSession) -> list[PortalItem]:
    html = session.get(GRADES_URL)
    items = parse_grades_overview(html)
    fields = aspnet_form_fields(html)
    select_name = next((name for name in fields if name.endswith("smCrsLst")), None)
    if not select_name:
        return items
    for value, label in parse_grade_course_options(html):
        try:
            posted = dict(fields, **{select_name: value, "__EVENTTARGET": select_name, "__EVENTARGUMENT": ""})
            items.extend(parse_course_grades(session.post_form(GRADES_URL, posted), label))
        except GucAuthError:
            raise
        except Exception:
            logger.warning("guc_portal_page_failed", extra={"page_kind": "course_grades"})
    return items


def collect_portal(session: GucSession) -> list[PortalItem]:
    items: list[PortalItem] = []
    for kind, url, parser in _PORTAL_PAGES[:2]:
        items.extend(_safe_page(session, kind, url, parser))
    try:
        items.extend(_collect_grades(session))
    except GucAuthError:
        raise
    except Exception:
        logger.warning("guc_portal_page_failed", extra={"page_kind": "grades"})
    for kind, url, parser in _PORTAL_PAGES[2:]:
        items.extend(_safe_page(session, kind, url, parser))
    return items


def _safe_page(session, kind, url, parser) -> list[PortalItem]:
    try:
        return parser(session.get(url))
    except GucAuthError:
        raise
    except Exception:
        logger.warning("guc_portal_page_failed", extra={"page_kind": kind})
        return []


def list_cms_courses(session: GucSession) -> list[CmsCourseRef]:
    return parse_cms_courses(session.get(CMS_BASE + "apps/student/HomePageStn.aspx"))


def collect_cms_course(session: GucSession, course: CmsCourseRef) -> CmsCoursePage:
    url = f"{CMS_BASE}apps/student/CourseViewStn.aspx?id={course.course_id}&sid={course.season_id}"
    return parse_cms_course_page(session.get(url))


def fetch_cms_file(session: GucSession, file: CmsFileRef) -> str | None:
    """Text of a CMS file; "" for a permanent skip (type, size, no text); None if the download failed (retry later)."""
    if extension_of(file.path) not in SUPPORTED_EXTENSIONS:
        return ""
    try:
        data = session.download(CMS_BASE.rstrip("/") + file.path, MAX_FILE_BYTES)
    except GucAuthError:
        raise
    except Exception:
        logger.warning("guc_cms_file_failed", extra={"reason": "download"})
        return None
    if data is None:
        logger.info("guc_cms_file_skipped", extra={"reason": "too_large"})
        return ""
    return redact_credentials(extract_text(data, file.path))
