"""
HTML parsers for CMS (cms.guc.edu.eg) and the student portal
(apps.guc.edu.eg/student_ext). Pure functions of an HTML string, built
against anonymised copies of the real pages (tests/fixtures/guc/).

Every parser returns an empty result on markup it doesn't recognise and
never raises: GUC can change a page at any time, and a page we can't read
must not fail the rest of a connect.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime

import lxml.html

_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_COURSE_RE = re.compile(r"\b([A-Z]{2,5})\s?-?\s?(\d{3})\b")


@dataclass(frozen=True)
class CmsCourseRef:
    course_id: int
    season_id: int
    code: str
    name: str = ""


@dataclass(frozen=True)
class CmsFileRef:
    path: str
    title: str
    type_label: str
    week: str


@dataclass
class CmsCoursePage:
    title: str
    announcement_text: str
    files: list[CmsFileRef] = field(default_factory=list)


@dataclass
class PortalItem:
    kind: str
    title: str
    text: str
    item_date: str | None = None
    course_code: str | None = None


def _doc(html: str):
    if not html or not html.strip():
        return None
    try:
        return lxml.html.fromstring(html)
    except Exception:
        return None


def _clean(text: str | None) -> str:
    lines = [_SPACE_RE.sub(" ", line).strip() for line in (text or "").splitlines()]
    return "\n".join(line for line in lines if line)


def _flat(text: str | None) -> str:
    return _SPACE_RE.sub(" ", (text or "").replace("\n", " ")).strip()


def course_code(text: str | None) -> str | None:
    match = _COURSE_RE.search((text or "").upper())
    return f"{match.group(1)} {match.group(2)}" if match else None


def _iso_date(text: str | None) -> str | None:
    text = _flat(text)
    for fmt in ("%m/%d/%Y", "%d - %B - %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _table(doc, id_suffix: str):
    for table in doc.iter("table"):
        if (table.get("id") or "").endswith(id_suffix):
            return table
    return None


def _rows(table) -> list[list[str]]:
    rows = []
    for tr in table.iter("tr"):
        cells = [_flat(cell.text_content()) for cell in tr if cell.tag in ("td", "th")]
        if cells:
            rows.append(cells)
    return rows


def _safe(default):
    def wrap(func):
        def inner(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception:
                return default() if callable(default) else default
        inner.__name__ = func.__name__
        inner.__doc__ = func.__doc__
        return inner
    return wrap


# ---- CMS -----------------------------------------------------------------

_COURSE_LINK_RE = re.compile(r"CourseViewStn\.aspx\?id=(\d+)&(?:amp;)?sid=(\d+)", re.I)


@_safe(list)
def parse_cms_courses(html: str) -> list[CmsCourseRef]:
    doc = _doc(html)
    if doc is None:
        return []
    seen, courses = set(), []
    for anchor in doc.iter("a"):
        match = _COURSE_LINK_RE.search(anchor.get("href") or "")
        code = course_code(anchor.text_content())
        if not match or not code:
            continue
        key = (int(match.group(1)), int(match.group(2)))
        if key in seen:
            continue
        seen.add(key)
        courses.append(CmsCourseRef(course_id=key[0], season_id=key[1], code=code))
    return courses


_ITEM_TITLE_RE = re.compile(r"^\s*\d+\s*-\s*(.*?)\s*(?:\(([^()]*)\))?\s*$", re.S)


@_safe(lambda: CmsCoursePage(title="", announcement_text="", files=[]))
def parse_cms_course_page(html: str) -> CmsCoursePage:
    doc = _doc(html)
    if doc is None:
        return CmsCoursePage(title="", announcement_text="", files=[])

    title = ""
    for span in doc.iter("span"):
        if (span.get("id") or "").endswith("LabelCourseName"):
            raw = _flat(span.text_content())
            title = re.sub(r"^\(\|[^|]*\|\)\s*", "", raw)
            title = re.sub(r"\s*\(\d+\)\s*$", "", title).strip()
            break

    announcements = []
    for div in doc.iter("div"):
        if (div.get("id") or "").endswith("ContentPlaceHoldercontent_desc"):
            announcements.append(_clean(div.text_content()))

    files: list[CmsFileRef] = []
    for card in doc.iter("div"):
        if "weeksdata" not in (card.get("class") or ""):
            continue
        heading = next(iter(card.iter("h2")), None)
        week = re.sub(r"(?i)^\s*week\s*:\s*", "", _flat(heading.text_content() if heading is not None else ""))

        for block in card.iter("div"):
            strong = block.find("div/strong")
            if strong is not None and _flat(strong.text_content()) == "Announcement":
                paragraph = block.find("p")
                text = _flat(paragraph.text_content() if paragraph is not None else "")
                if text:
                    announcements.append(f"Week {week}: {text}")

        for anchor in card.iter("a"):
            href = anchor.get("href") or ""
            if not href.startswith("/Uploads/"):
                continue
            body = anchor.getparent()
            while body is not None and "card-body" not in (body.get("class") or ""):
                body = body.getparent()
            label_div = None
            if body is not None:
                label_div = next((d for d in body.iter("div") if (d.get("id") or "").startswith("content")), None)
            label = _flat(label_div.text_content()) if label_div is not None else ""
            match = _ITEM_TITLE_RE.match(label)
            item_title = (match.group(1) if match else label).strip()
            type_label = ((match.group(2) if match else "") or "").strip()
            files.append(CmsFileRef(path=href, title=item_title, type_label=type_label, week=week))

    return CmsCoursePage(title=title, announcement_text="\n\n".join(a for a in announcements if a), files=files)


# ---- Portal --------------------------------------------------------------

_REDIRECT_RE = re.compile(r"sTo\('([0-9a-fA-F-]{8,})'\)")


def parse_redirect_token(html: str) -> str | None:
    """Portal pages first answer with a tiny packed-JS redirect to <page>?v=<token>."""
    match = _REDIRECT_RE.search(html or "")
    return match.group(1) if match else None


@_safe(list)
def parse_notifications(html: str) -> list[PortalItem]:
    doc = _doc(html)
    if doc is None:
        return []
    items = []
    for button in doc.iter("button"):
        if "openmodeldetials" not in (button.get("class") or ""):
            continue
        subject = _flat(button.get("data-subject_text"))
        staff = _flat(button.get("data-staff_full_name"))
        date = _iso_date(button.get("data-email_time"))
        body = _clean(button.get("data-body_text"))
        title = re.sub(r"(?i)^notification system:\s*", "", subject)
        text = "\n".join(part for part in (subject, f"From: {staff}" if staff else "", f"Date: {date}" if date else "", body) if part)
        items.append(PortalItem(kind="notification", title=title, text=text, item_date=date, course_code=course_code(subject)))
    return items


_PERIODS = ["First Period", "Second Period", "Third Period", "Fourth Period", "Fifth Period"]


@_safe(list)
def parse_schedule(html: str) -> list[PortalItem]:
    doc = _doc(html)
    if doc is None:
        return []
    table = _table(doc, "scdTbl")
    if table is None:
        return []

    items = []
    for tr in table.iter("tr"):
        if next(tr.iterancestors("table")) is not table:
            continue
        cells = [cell for cell in tr if cell.tag == "td"]
        if len(cells) < 2:
            continue
        day = _flat(cells[0].text_content())
        if day not in ("Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"):
            continue
        lines = []
        for index, cell in enumerate(cells[1:]):
            period = _PERIODS[index] if index < len(_PERIODS) else f"Period {index + 1}"
            slot = _flat(cell.text_content()) or "Free"
            lines.append(f"{period}: {slot}")
        items.append(PortalItem(kind="schedule", title=f"Schedule: {day}", text=f"{day}\n" + "\n".join(lines)))

    timings = []
    for tr in doc.iter("tr"):
        cells = [_flat(c.text_content()) for c in tr if c.tag == "td"]
        if cells and all(re.fullmatch(r"\d{1,2}:\d{2}-\d{1,2}:\d{2}", c) for c in cells):
            timings.append(" | ".join(f"{_PERIODS[i] if i < len(_PERIODS) else i + 1} {c}" for i, c in enumerate(cells)))
    if timings:
        labels = ["Pharmacy, Dentistry, Applied Arts and Law study groups", "Engineering, Management and Business Informatics study groups"]
        text = "\n".join(f"{labels[i] if i < len(labels) else 'Other'}: {t}" for i, t in enumerate(timings))
        items.append(PortalItem(kind="schedule", title="Period times", text=f"Period times\n{text}"))
    return items


@_safe(list)
def parse_grades_overview(html: str) -> list[PortalItem]:
    doc = _doc(html)
    if doc is None:
        return []
    table = _table(doc, "midDg")
    if table is None:
        return []
    items = []
    for cells in _rows(table)[1:]:
        if len(cells) < 2:
            continue
        items.append(PortalItem(
            kind="grades", title=f"Midterm result: {cells[0]}",
            text=f"Midterm result for {cells[0]}: {cells[1]}%", course_code=course_code(cells[0]),
        ))
    return items


def _grade_select(doc):
    for select in doc.iter("select"):
        if (select.get("name") or "").endswith("smCrsLst"):
            return select
    return None


@_safe(list)
def parse_grade_course_options(html: str) -> list[tuple[str, str]]:
    doc = _doc(html)
    if doc is None:
        return []
    select = _grade_select(doc)
    if select is None:
        return []
    return [(o.get("value"), _flat(o.text_content())) for o in select.iter("option") if o.get("value")]


@_safe(list)
def parse_course_grades(html: str, course_label: str) -> list[PortalItem]:
    doc = _doc(html)
    if doc is None:
        return []
    table = None
    for candidate in doc.iter("table"):
        rows = _rows(candidate)
        if rows and rows[0][:2] == ["Quiz/Assignment", "Element Name"]:
            table = candidate
            break
    if table is None:
        return []
    lines = [f"{c[0]} - {c[1]}: {c[2]} (by {c[3]})" for c in _rows(table)[1:] if len(c) >= 4]
    if not lines:
        return []
    return [PortalItem(
        kind="grades", title=f"Coursework grades: {course_label}",
        text=f"Coursework grades for {course_label}\n" + "\n".join(lines), course_code=course_code(course_label),
    )]


@_safe(list)
def parse_attendance(html: str) -> list[PortalItem]:
    doc = _doc(html)
    if doc is None:
        return []
    table = _table(doc, "DG_AbsenceReport")
    if table is None:
        return []
    items = []
    for cells in _rows(table)[1:]:
        if len(cells) < 4:
            continue
        code = course_code(cells[1])
        items.append(PortalItem(
            kind="attendance", title=f"Attendance: {cells[1]} {cells[2]}",
            text=f"Attendance warning for {cells[1]} {cells[2]} ({cells[0]}): Absence level {cells[3]}",
            course_code=code,
        ))
    return items


@_safe(list)
def parse_exam_seats(html: str) -> list[PortalItem]:
    doc = _doc(html)
    if doc is None:
        return []
    table = _table(doc, "Table2")
    if table is None:
        return []
    rows = _rows(table)
    if not rows or not rows[0] or "Exam Day" not in rows[0]:
        return []
    header = rows[0]
    items = []
    for cells in rows[1:]:
        if len(cells) != len(header):
            continue
        record = dict(zip(header, cells))
        name = record.get("Course Name - Season", "")
        text = "Exam seat: " + "; ".join(f"{k}: {v}" for k, v in record.items())
        items.append(PortalItem(
            kind="exam_seat", title=f"Exam seat: {name}", text=text,
            item_date=_iso_date(record.get("Date")), course_code=course_code(name),
        ))
    return items


@_safe(list)
def parse_registered_courses(html: str) -> list[PortalItem]:
    doc = _doc(html)
    if doc is None:
        return []
    table = _table(doc, "DataGridCourses")
    if table is None:
        return []
    items = []
    for cells in _rows(table)[1:]:
        if len(cells) < 4:
            continue
        items.append(PortalItem(
            kind="registration", title=f"Registered: {cells[2]}",
            text=f"Registered course ({cells[1]}): {cells[2]}, status {cells[3]}", course_code=course_code(cells[2]),
        ))
    return items


@_safe(dict)
def aspnet_form_fields(html: str) -> dict[str, str]:
    doc = _doc(html)
    if doc is None:
        return {}
    fields = {}
    for node in doc.iter("input"):
        if (node.get("type") or "").lower() == "hidden" and node.get("name"):
            fields[node.get("name")] = node.get("value") or ""
    for select in doc.iter("select"):
        if select.get("name"):
            chosen = next((o.get("value") for o in select.iter("option") if o.get("selected") is not None), "")
            fields[select.get("name")] = chosen or ""
    return fields
