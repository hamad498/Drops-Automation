from collections import Counter
from uuid import uuid4

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from pages.inspection_checklist_page import (
    InspectionChecklistPage,
    clean,
    compact,
    happy,
)


class DroppedObjectInspectionBookPage(InspectionChecklistPage):
    # Sidebar link (portal spells it "Blanck")
    MENU = (
        "a[ng-click=\"LoadInspectionSurveyGrid("
        "'','Blanck Check List')\"]"
    )
    BADGE = MENU + " .mbadge"

    ZONE = "select[ng-model='SurveyFormControls.ZoneId']"
    SEARCH = "input[ng-model='SurveyFormControls.GenericSearch']"
    ROWS = "tr[ng-repeat='item in InspectionSurveyList']"
    FILTERS = {"zone": ZONE}

    PROOFREADING = "#CheckProfTech"   # Proofreading/Technical Comments
    NOTE_ICON = "a[title='View Notes'] span.ti-comment-alt"

    TITLE = "Blanck Check List"

    def __init__(self, driver):
        super().__init__(driver)
        self.report = (
            happy.ROOT / "reports"
            / f"inspection_book_{uuid4().hex[:12]}"
        )
        self.report.mkdir(parents=True, exist_ok=True)

    # ---------- navigation ----------
    def open_book(self):
        # Same Client/Rig/Job flow as Checklist, but clicks our MENU.
        self.open_checklist()

    def section_title(self):
        return self.driver.execute_script(
            """
            let s = angular.element(arguments[0]).scope();
            while (s && s.InspectionSurveyTitle === undefined) {
                s = s.$parent;
            }
            return s ? s.InspectionSurveyTitle : null;
            """,
            self.element(self.ZONE),
        )

    def badge_count(self):
        text = clean(
            self.element(self.BADGE).get_attribute("textContent")
        ).replace(",", "")
        return int(text) if text.isdigit() else None

    # ---------- Pass / Fail / N/A column ----------
    def book_rows(self):
        """Current page only: condition + checkboxes in screen order."""
        self.wait_grid()
        return self.driver.execute_script(
            """
            const visible = e => e && e.getClientRects().length;
            return Array.from(document.querySelectorAll(arguments[0]))
              .filter(visible)
              .map(row => {
                const item = angular.element(row).scope().item;
                const marks = Array.from(row.querySelectorAll('span[title]'))
                  .map(span => {
                    const box = span.querySelector("input[type='checkbox']");
                    return box ? {
                      label: span.getAttribute('title'),
                      checked: box.checked,
                      disabled: box.disabled
                    } : null;
                  })
                  .filter(Boolean);
                const results = Array.from(row.querySelectorAll(
                  "li[ng-repeat='inspect in item.InspectionResults'] strong"
                )).filter(visible).length;
                return {
                  reference: (item.ReferenceNo || '').toString().trim(),
                  condition: (item.Condition || '').toString().trim(),
                  marks: marks,
                  visible_results: results
                };
              });
            """,
            self.ROWS,
        )

    @staticmethod
    def expected_marks(condition):
        return {
            "Pass": condition == "Pass",
            "Fail": condition == "Fail",
            "N/A": condition in ("", "Acceptable"),
        }

    def verify_book_rows(self, label):
        for row in self.book_rows():
            name = f"{label} / {row['reference']}"
            marks = row["marks"]

            self.check(
                name + " / labels",
                ["Pass", "Fail", "N/A"],
                [m["label"] for m in marks],
            )
            self.check(
                name + " / read-only",
                True,
                bool(marks) and all(m["disabled"] for m in marks),
            )
            self.check(
                name + f" / ticks match Condition '{row['condition']}'",
                self.expected_marks(row["condition"]),
                {m["label"]: m["checked"] for m in marks},
            )
            self.check(
                name + " / Pass-Fail results hidden",
                0,
                row["visible_results"],
            )

    # ---------- Notes ----------
    def note_icon_highlighted(self, reference):
        """Comment icon gets class 'c2' (coloured) when the item has notes."""
        icon = self.find_row(reference).find_element(
            By.CSS_SELECTOR, self.NOTE_ICON
        )
        return "c2" in (icon.get_attribute("class") or "").split()

    def note_field(self, css):
        return self.note_form().find_element(By.CSS_SELECTOR, css)

    def note_buttons(self):
        """Visible button captions in the Notes form: Save / Update / Cancel."""
        return sorted(
            clean(button.text)
            for button in self.modal_scope(self.note_form).find_elements(
                By.CSS_SELECTOR, "button.modern-btn"
            )
            if button.is_displayed() and clean(button.text)
        )

    def open_add_note(self):
        self.modal_click(self.notes_list, "[title='Add Note']")
        self.note_form()

    def open_view_note(self, subject):
        self.wait.until(
            lambda _: self.click_element(
                self.find_note(subject).find_element(
                    By.CSS_SELECTOR, "[title='View']"
                )
            )
        )
        self.note_form()

    def set_note_status(self, value):
        Select(self.note_field("#ddlStatus")).select_by_value(value)

    def proofreading_checked(self):
        return self.element(self.PROOFREADING).is_selected()

    # ---------- exports ----------
    def export_contains(self, path, kind, text):
        """True when the export contains the text (spaces ignored)."""
        wanted = compact(text)

        if kind == "pdf":
            import pymupdf

            with pymupdf.open(path) as document:
                return wanted in compact(
                    "".join(page.get_text() for page in document)
                )

        from openpyxl import load_workbook

        book = load_workbook(path, data_only=True)
        try:
            return any(
                wanted in compact(value)
                for sheet in book
                for row in sheet.values
                for value in row
                if value is not None
            )
        finally:
            book.close()

    def verify_book_excel(self, path, rows):
        from openpyxl import load_workbook

        book = load_workbook(path, data_only=True)
        exported = []

        try:
            for sheet in book:
                values = list(sheet.values)
                if not values:
                    continue

                headers = [clean(v).lower() for v in values[0]]
                ref_col = next(
                    (i for i, h in enumerate(headers) if "ref" in h),
                    None,
                )
                print("[BOOK] Excel headers:", values[0])

                for cells in values[1:]:
                    if any(v is not None for v in cells):
                        exported.append(
                            clean(cells[ref_col]) if ref_col is not None else ""
                        )
        finally:
            book.close()

        self.check("Excel / item count", len(rows), len(exported))
        self.check(
            "Excel / references",
            Counter(r["reference"] for r in rows),
            Counter(exported),
        )

    def verify_book_pdf(self, path, rows):
        import pymupdf

        with pymupdf.open(path) as document:
            text = compact(
                "\n".join(page.get_text() for page in document)
            )

        for label, value in (
            ("Client", happy.CLIENT),
            ("Rig", happy.RIG),
            ("Job", happy.JOB),
        ):
            self.check(f"PDF / {label} shown", True, compact(value) in text)

        missing = [
            r["reference"] for r in rows
            if compact(r["description"]) not in text
        ]
        self.check("PDF / every item description present", [], missing)

    # ---------- paging + Proofreading ----------
    def first_page(self):
        """Go back to page 1 of the grid."""
        state = self.wait_grid()
        while state["CurrentPage"] > 1:
            self.turn_page(-1)
            state = self.wait_grid()

    def notes_only(self, value):
        # The Proofreading checkbox keeps the current page number.
        # Coming from page 2, the filtered list (1 page) shows
        # "No record found", so always start from page 1.
        self.first_page()
        super().notes_only(value)

    def state(self):
        """A genuinely empty grid (page 1, 'No record found') counts as 0."""
        state = super().state()

        if (
            state
            and state["model_rows"] == 0
            and not state["rows"]
            and state["CurrentPage"] <= 1
        ):
            state["TotalRecords"] = 0
            state["TotalPages"] = 1

        return state