"""Corrective Actions registers (rig side).

Registers that share the same grid page:
    "Open"     -> Open Corrective Actions Register
    "Pending"  -> Pending Corrective Actions        (after Close from Open)
    "Close"    -> Close out Corrective Actions
    "Client"   -> Client Close out Corrective Actions

Covered: navigation, badge / pager / grid, search, Details modal, Close
Corrective Action flow (alert, form, validation, submit), Notes,
Proofreading/Technical Comments colours, Export to PDF / Excel,
Pending: Approve / Decline / Cancel decision, Delete Record, Pending exports.

Constants are prefixed CA_ on purpose: the parent Checklist page uses ROWS /
SEARCH for its own grid while entering the rig.
"""

import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.ui import Select, WebDriverWait

from pages.inventory_extensions import InventoryExtensions

from pages.inspection_checklist_page import (
    InspectionChecklistPage,
    clean,
    compact,
    happy,
)


def norm(value):
    """Compare text ignoring all spaces and a trailing ' - '."""
    return re.sub(r"-+$", "", compact(value or ""))


def pdf_norm(value):
    """PDF text: also ignore underscores (on Windows the PDF text reader
    moves '_' to the end of the line or cell)."""
    return norm(value).replace("_", "")


class CorrectiveActionsPage(InspectionChecklistPage):
    # ================= sidebar =================
    PARENT_MENU = (
        "//a[contains(@class,'new-side-a') and not(@ng-click)]"
        "[.//span[contains(normalize-space(),'Corrective Actions Register')]]"
    )
    REGISTERS = {
        "Open": "LoadCorrectiveActions('Open','Corrective Actions Register')",
        "Pending": "LoadCorrectiveActions('Pending','Pending Corrective Actions')",
        "Close": "LoadCorrectiveActions('Close','Close out Corrective Actions')",
        "Client": (
            "LoadCorrectiveActions('Close by client',"
            "'Client Close out Corrective Actions')"
        ),
    }

    # ================= grid =================
    CA_ROWS = "tr[ng-repeat='item in CorrectiveActionsData']"
    CA_SEARCH = "input[ng-model='SearchWord']"
    CA_SEARCH_BUTTON = (
        "button[ng-click='GetSearchCorrectiveActions()'],"
        "button[ng-click='GetSearchCloseCorrectiveActions()']"
    )
    CA_PROOFREADING = "#CheckProfTech"
    EXPORT_PDF = "button[ng-click*='ExportToPDF()']"
    EXPORT_EXCEL = "button[ng-click*='ExportToExcel()']"
    # Empty grid shows "No record found" (any case, record/records).
    NO_RECORDS = r"^no records? found$"

    ROW_CLOSE = "span[title='Change Status to Close']"
    ROW_DETAILS = "span[title='Details']"
    ROW_NOTES = "[title='View Notes']"
    ROW_DELETE = "span[title='Delete Record']"

    # ================= Details modal =================
    DETAILS_TITLE = "Corrective Action Details"
    DETAILS_CLOSE = "button[ng-click='ClearCorrectiveActionDetail()']"
    DETAILS_CLOSE_ACTION = (
        "button[ng-click='ChangeStatusToClose(CorrectionControls.carID)']"
    )
    DETAILS_LABELS = [
        "Reference #",
        "Item Type",
        "Recommended Action",
        "Severity",
        "Description",
        "Observation",
        "Status",
    ]

    # ================= SweetAlert =================
    ALERT = ".sweet-alert.showSweetAlert.visible"
    ALERT_CONFIRM = ALERT + " button.confirm"
    ALERT_CANCEL = ALERT + " button.cancel"
    CONFIRM_TEXT = "Change Corrective Action Status to Close!"
    SUCCESS_TEXT = (
        "Corrective Action has been closed and submitted for Approval."
    )

    # ================= Close corrective action form =================
    CLOSE_FORM = {
        "logged_by": "#txtLoggedBy",
        "updater": "#txtUpdaterName",
        "position": "#txtPosition",
        "order": "#txtOrderNumber",
        "detail": "#txtUpdatesDetail",
    }
    CLOSE_MAXLENGTH = {
        "updater": "200",
        "position": "200",
        "order": "50",
        "detail": "2000",
    }
    CLOSE_ERRORS = {
        "updater": "Updater name is required",
        "position": "Position is required",
        "order": "Order Number is required",
        "detail": "Updates Detail is required",
        "image": "Image is required",
    }
    CLOSE_IMAGE_INPUT = "#brwFile"
    CLOSE_IMAGE_ADD = "img[ng-click='AddButtonClick()']"
    CLOSE_SUBMIT = "#btnClose_Corrective_Actions"
    CLOSE_CANCEL = "#btnClose"

    # ================= Notes =================
    NOTE_ADD = "[title='Add Note'][ng-click='ViewNotes()']"
    NOTE_SUBJECT = "#txtSubject"
    NOTE_DESCRIPTION = "#textareaDescription"
    NOTE_STATUS = "#ddlStatus"
    # Created On has a different id per register: match on what it shows.
    NOTE_CREATED_ON = "#txtCreatedOn, input[ng-value*='NotesObj.CreatedOn']"

    # ================= exports =================
    EXCEL_HEADERS = [
        "Photo", "Item Type", "Ref No", "Location", "Observation",
        "Recommended Actions", "Severity", "status",
    ]
    PDF_HEADERS = [
        "Photo", "Item Type", "Item Ref ID / Drawing No.", "Location",
        "Description", "Observation", "Recommended Actions", "Severity",
        "Status",
    ]
    PDF_TITLE = "Corrective Actions Register Report"

    # Confirmed app bugs: reported as [KNOWN BUG], they do not fail the run.
    KNOWN_BUGS = {
        "CA-01": "Cancel does not clear the Close Corrective Action form",
        "CA-02": "Close form errors stay after the fields are filled "
                 "(only a page reload clears them)",
        "CA-03": "Close form text fields accept spaces only",
        "CA-04": "Popup x button is hidden behind the top bar",
        "CA-05": "Pending / Close out Excel export: Location column shows "
                 "the Ref No",
        "CA-06": "Pending / Close out Excel export: AfterImage column shows a "
                 "server file path instead of the image",
        "CA-07": "Pending / Close out PDF export: text is cut off (Order "
                 "column, Job No in the header)",
        "CA-08": "Pending export files are named 'Client Close Out "
                 "CorrectiveActions'",
        "CA-09": "CA Dashboard: 'Corrective Actions by Status' Close Out bar "
                 "also counts Client Close out records",
    }

    # ================= Corrective Actions Dashboard =================
    CA_DASHBOARD_MENU = "a[ng-click='LoadCADashboard()']"
    CHART_TABLE = (
        "[aria-label='A tabular representation of the data in the chart.'] table"
    )
    DASHBOARD_CARDS = {
        "all": "ALL CORRECTIVE ACTIONS",
        "open": "OPEN FINDINGS",
        "close": "CLOSE OUT FINDINGS",
        "areas": "AREAS",
        "status": "CORRECTIVE ACTIONS BY STATUS",
    }

    # ================= Pending: Approve / Decline =================
    PENDING_APPROVE = "#btnapp"
    PENDING_DECLINE = "#btndec"
    PENDING_CANCEL = "#btncancel"
    PENDING_PROMPT = "Do You Want To Approve The Corrective Action To Close?"
    APPROVE_TEXT = "Do you want to approve the Corrective Action to Close?"
    DECLINE_TEXT = "Do you want to Decline the Corrective Action to Close?"
    PENDING_SUCCESS_TEXT = "Close Corrective Action!"
    DELETE_TEXT = (
        "Are you sure to delete this record? (Record will permanently delete)"
    )

    PENDING_PDF_TITLE = "Pending Corrective Actions Report"
    CLOSE_PDF_TITLE = "Close Corrective Actions Report"
    CLIENT_PDF_TITLE = "Client Close Out CorrectiveActions Report"
    NO_IMAGE = "noimagefound"   # placeholder image of records without a photo
    PENDING_PDF_HEADERS = [
        "Before Image", "Item Type", "Location", "Item Ref ID / Drawing No.",
        "Description", "Observation", "Recommended Action", "Severity",
        "Status", "Order", "Update Detail",
    ]
    PENDING_EXCEL_HEADERS = [
        "Photo", "AfterImage", "Item Type", "Location", "Observation",
        "Recommended Actions", "Severity", "status", "OrderNumber",
    ]

    def __init__(self, driver):
        super().__init__(driver)
        self.report = (
            happy.ROOT / "reports"
            / f"corrective_actions_{uuid4().hex[:12]}"
        )
        self.report.mkdir(parents=True, exist_ok=True)
        self.register = None
        self.notes_x_checked = False
        self.close_x_checked = False
        self.known_bugs = []

    # =====================================================================
    # navigation
    # =====================================================================
    def register_css(self, register):
        return f"a[ng-click=\"{self.REGISTERS[register]}\"]"

    def expand_menu(self, register):
        """Open the 'Corrective Actions Register' submenu if it is closed."""
        if self.visible(self.register_css(register)):
            return

        def opened(_):
            if self.visible(self.register_css(register)):
                return True
            parents = [
                e for e in self.driver.find_elements(By.XPATH, self.PARENT_MENU)
                if e.is_displayed()
            ]
            if parents:
                self.click_element(parents[0])
            return False

        self.wait.until(
            opened, message="Corrective Actions submenu did not expand"
        )

    def open_register(self, register="Open", enter_rig=True):
        """Login first. enter_rig=False when the rig menu is already open."""
        if enter_rig:
            # Reuses the tested Client/Rig/Job navigation of the Checklist page.
            self.open_checklist()

        self.expand_menu(register)
        mark = self.request_mark()
        self.click(self.register_css(register))
        self.wait_action(mark)
        self.wait_ca_grid()
        self.register = register

    def reload_register(self):
        """Reload the browser page and reopen the current register.
        Used to get a truly fresh Close form (Cancel does not reset it)."""
        register = self.register or "Open"
        self.driver.refresh()
        self.wait.until(
            lambda d: d.execute_script("return document.readyState") == "complete",
            message="Page did not reload",
        )
        self.open_register(register, enter_rig=False)

    def badge_count(self, register=None):
        register = register or self.register
        self.expand_menu(register)
        badges = self.driver.find_elements(
            By.CSS_SELECTOR, self.register_css(register) + " .mbadge"
        )
        if not badges:
            return None
        text = clean(badges[0].get_attribute("textContent")).replace(",", "")
        return int(text) if text.isdigit() else None

    # =====================================================================
    # grid
    # =====================================================================
    def ca_state(self):
        """Pager text, visible row count and 'No Records Found'."""
        return self.driver.execute_script(
            """
            const shown = e => !!e && e.getClientRects().length > 0
                && !e.classList.contains('ng-hide');
            const rows = Array.from(document.querySelectorAll(arguments[0]))
                .filter(shown).length;
            let pager = '';
            for (const e of document.querySelectorAll('body *')) {
              if (!shown(e) || e.children.length > 2) continue;
              const t = e.textContent.replace(/\\s+/g, ' ').trim();
              if (/Total Records\\s*:/i.test(t) && t.length < 80) { pager = t; break; }
            }
            const empty = new RegExp(arguments[1], 'i');
            const no_records = Array.from(document.querySelectorAll('td'))
                .some(td => shown(td) && empty.test(
                    td.textContent.replace(/\\s+/g, ' ').trim()));
            const loading = Array.from(
                document.querySelectorAll('.splash-loading')).some(shown);
            return {
              rows, pager, loading,
              no_records,
              search: (document.querySelector(arguments[2]) || {}).value || '',
            };
            """,
            self.CA_ROWS, self.NO_RECORDS, self.CA_SEARCH,
        )

    def wait_ca_grid(self):
        """Wait until the grid is loaded and stable for three polls."""
        last, repeats = None, 0

        def ready(_):
            nonlocal last, repeats
            state = self.ca_state()
            if state["loading"] or not (
                state["rows"] or state["no_records"] or state["pager"]
            ):
                repeats = 0
                return False
            repeats = repeats + 1 if state == last else 1
            last = state
            return state if repeats >= 3 else False

        return self.wait.until(ready, message="Corrective Actions grid did not load")

    def pager(self):
        """{'page': 1, 'pages': 1, 'total': 1} from 'Page: 1 of 1, Total Records: 1'."""
        text = self.wait_ca_grid()["pager"]
        page = re.search(r"Page\s*:?\s*(\d+)\s*of\s*(\d+)", text, re.I)
        total = re.search(r"Total Records\s*:\s*(\d+)", text, re.I)
        return {
            "text": text,
            "page": int(page.group(1)) if page else None,
            "pages": int(page.group(2)) if page else None,
            "total": int(total.group(1)) if total else None,
        }

    def header_info(self):
        body = self.driver.find_element(By.TAG_NAME, "body").text
        job = re.search(r"Job Number:\s*(\S+)", body)
        exam = re.search(r"Date of Examination:\s*([^\n]+)", body)
        return {
            "job": job.group(1).strip() if job else None,
            "date": exam.group(1).strip() if exam else None,
        }

    def ca_rows(self):
        """Rows on the current page (DOM text + Angular item for the Id)."""
        self.wait_ca_grid()
        rows = self.driver.execute_script(
            """
            const t = e => e ? e.textContent.replace(/\\s+/g, ' ').trim() : '';
            const shown = e => !!e && e.getClientRects().length > 0
                && !e.classList.contains('ng-hide');
            const rgb = e => {
              if (!e) return null;
              const m = getComputedStyle(e).backgroundColor.match(/[\\d.]+/g);
              if (!m || (m.length === 4 && +m[3] === 0)) return null;
              return m.slice(0, 3).map(Number);
            };
            return Array.from(document.querySelectorAll(arguments[0]))
              .filter(shown)
              .map(tr => {
                const item = window.angular
                    ? (angular.element(tr).scope() || {}).item || {} : {};
                const td = tr.querySelectorAll(':scope > td');
                const bind = n => {
                  const e = tr.querySelector(`[ng-bind='item.${n}']`);
                  return e && shown(e.parentElement) ? t(e) : '';
                };
                const link = td[0] && td[0].querySelector('a');
                const img = td[0] && td[0].querySelector('img');
                const notes = tr.querySelector(arguments[3] + ' .badge');
                const icon = tr.querySelector(arguments[3] + ' .ti-comment-alt');
                const has = css => shown(tr.querySelector(css));
                const updater = Array.from(td).find(
                    c => /UpdaterName:/.test(c.textContent));
                return {
                  id: item.Id ?? ('ref:' + bind('RefNo')),
                  reference: bind('RefNo'),
                  drawing: bind('DrawingRefNo'),
                  item_type: bind('ItemType'),
                  height: bind('Height'),
                  height_unit: bind('HeightUnit'),
                  weight: bind('Weight'),
                  weight_unit: bind('WeightUnit'),
                  location: bind('Location'),
                  observation: bind('Observation'),
                  recommended: bind('RecomendedActions') || t(td[5]),
                  severity: t(td[6]),
                  severity_colour: td[6] ? td[6].style.backgroundColor : '',
                  status: bind('status'),
                  updater_block: updater ? updater.innerText : '',
                  image: link ? link.getAttribute('href') : '',
                  thumb: img ? img.getAttribute('src') : '',
                  notes: notes && shown(notes) ? parseInt(t(notes)) || 0 : 0,
                  note_icon_coloured: !!icon && icon.classList.contains('c2'),
                  row_class: tr.className,
                  row_rgb: rgb(td[1]) || rgb(tr),
                  actions: {
                    close: has(arguments[1]),
                    details: has(arguments[2]),
                    notes: has(arguments[3]),
                    delete: has(arguments[4]),
                  },
                };
              });
            """,
            self.CA_ROWS, self.ROW_CLOSE, self.ROW_DETAILS,
            self.ROW_NOTES, self.ROW_DELETE,
        )
        for row in rows:
            row["colour"] = self.colour_name(row["row_rgb"], row["row_class"])
            row["updater"] = self.parse_updater(row.pop("updater_block"))
            row["comments"] = ""
            if "RecomendedActions:" in row["recommended"]:
                head, _, tail = row["recommended"].partition("RecomendedActions:")
                row["comments"] = clean(head.replace("Comments:", ""))
                row["recommended"] = clean(tail)
        return rows

    @staticmethod
    def colour_name(rgb, css_class=""):
        """'none', 'red' (Open notes) or 'green' (Closed notes)."""
        if "notesnocolor" in (css_class or "").split() or not rgb:
            return "none"
        r, g, b = rgb
        if max(rgb) - min(rgb) < 12:
            return "none"          # white / grey / near-white stripe
        if g > r and g > b:
            return "green"
        if r > g and r > b:
            return "red"
        return "other"

    @staticmethod
    def parse_updater(text):
        """Pending grid: 'UpdaterName: x Position: y UpdateDetail: z'."""
        text = text or ""
        result = {}
        for key, label, end in (
            ("updater", "UpdaterName", "Position"),
            ("position", "Position", "UpdateDetail"),
            ("detail", "UpdateDetail", None),
        ):
            pattern = label + r":\s*(.*?)\s*" + (rf"(?={end}:|$)" if end else "$")
            match = re.search(pattern, text, re.S)
            result[key] = clean(match.group(1)) if match else ""
        return result

    def pager_button(self, symbol):
        for element in self.driver.find_elements(
            By.XPATH, f"//*[self::button or self::a][normalize-space()='{symbol}']"
        ):
            if element.is_displayed():
                return element
        return None

    def all_ca_rows(self):
        """Rows from every page; returns to the first page afterwards."""
        rows = self.ca_rows()
        info = self.pager()
        moves = 0
        while info["pages"] and info["page"] and info["page"] < info["pages"]:
            button = self.pager_button("»")
            assert button is not None, "Next page button not found"
            mark = self.request_mark()
            self.wait.until(lambda _: self.click_element(button))
            self.wait_action(mark)
            info = self.pager()
            rows += self.ca_rows()
            moves += 1
        for _ in range(moves):
            mark = self.request_mark()
            self.wait.until(lambda _: self.click_element(self.pager_button("«")))
            self.wait_action(mark)
        return rows

    # One item can have several corrective actions, so a Ref No is not
    # unique. A record is identified by Ref No + Observation + Item Type.
    RECORD_KEYS = ("reference", "observation", "item_type")

    @classmethod
    def record(cls, row):
        """The identity of a grid row, to pass to the row methods below."""
        return {key: row[key] for key in cls.RECORD_KEYS}

    @classmethod
    def is_record(cls, row, record):
        """record: a dict from record(), or a plain Ref No."""
        if isinstance(record, dict):
            return all(norm(row.get(k)) == norm(record.get(k)) for k in cls.RECORD_KEYS)
        return row["reference"] == str(record)

    @classmethod
    def order_key(cls, row):
        """Key for the orders map: {order_key(row): order number}."""
        return tuple(norm(row.get(k)) for k in cls.RECORD_KEYS)

    @staticmethod
    def label(record):
        return record["reference"] if isinstance(record, dict) else str(record)

    @staticmethod
    def from_portal(row):
        """Closed through the portal form: Update Detail is filled.
        Records added from the desktop app have no Update Detail."""
        return any(row["updater"].values())

    def check_portal_rule(self, row, where="Grid"):
        """Portal records: UpdaterName, Position, UpdateDetail all filled and a
        close-out photo. App records: all three empty and no photo."""
        ref = row["reference"]
        filled = [k for k, v in row["updater"].items() if v]
        self.check(f"{where} / ref {ref} / Update Detail all filled or all empty",
                   True, len(filled) in (0, 3))
        has_photo = bool(row["image"]) and self.NO_IMAGE not in row["image"].lower()
        self.check(f"{where} / ref {ref} / photo only on portal-closed records",
                   self.from_portal(row), has_photo)

    def find_rows(self, record, rows=None):
        rows = self.ca_rows() if rows is None else rows
        return [r for r in rows if self.is_record(r, record)]

    def ca_row(self, record):
        rows = self.find_rows(record)
        assert len(rows) == 1, (
            f"Expected one grid row for {self.label(record)}, found {len(rows)}"
        )
        return rows[0]

    def has_row(self, record):
        return bool(self.find_rows(record))

    def row_element(self, record):
        bind = lambda tr, name: next(
            (clean(e.text) for e in tr.find_elements(
                By.CSS_SELECTOR, f"[ng-bind='item.{name}']")), "")
        for tr in self.visible(self.CA_ROWS):
            row = {
                "reference": bind(tr, "RefNo"),
                "observation": bind(tr, "Observation"),
                "item_type": bind(tr, "ItemType"),
            }
            if self.is_record(row, record):
                return tr
        raise AssertionError(f"Grid row not found: {self.label(record)}")

    def row_action(self, reference, css):
        def perform(_):
            icons = [
                e for e in self.row_element(reference).find_elements(
                    By.CSS_SELECTOR, css
                )
                if e.is_displayed()
            ]
            return bool(icons) and self.click_element(icons[0])

        mark = self.request_mark()
        self.wait.until(
            perform, message=f"Could not click {css} for {self.label(reference)}")
        self.wait_action(mark)

    def ca_search(self, text, enter=False):
        box = self.element(self.CA_SEARCH)
        box.send_keys(Keys.CONTROL, "a", Keys.BACKSPACE)
        if text:
            box.send_keys(text)
        mark = self.request_mark()
        if enter:
            box.send_keys(Keys.ENTER)
        else:
            self.click(self.CA_SEARCH_BUTTON)
        self.wait_action(mark)
        self.wait_ca_grid()

    def clear_search(self):
        self.ca_search("")

    def ca_proofreading(self, value=None):
        """Read (value=None) or set the Proofreading/Technical Comments box."""
        box = self.element(self.CA_PROOFREADING)
        if value is not None and box.is_selected() != value:
            mark = self.request_mark()
            self.click(self.CA_PROOFREADING)
            self.wait_action(mark)
            self.wait_ca_grid()
        return self.element(self.CA_PROOFREADING).is_selected()

    def reset_view(self):
        if self.ca_state()["search"]:
            self.clear_search()
        if self.ca_proofreading():
            self.ca_proofreading(False)

    def recover(self):
        """After a failed phase: close popups/modals and reset the grid."""
        steps = [
            lambda: self.visible(self.ALERT_CANCEL)
            and self.alert_answer(confirm=False),
            lambda: self.visible(self.ALERT_CONFIRM)
            and self.alert_answer(confirm=True),
            lambda: self.close_form_open() and self.cancel_close_form(),
            lambda: self.visible(self.DETAILS_CLOSE) and self.close_details(),
            lambda: self.visible("input[ng-model='NotesObj.Subject']")
            and self.dismiss_note_form(),
            lambda: self.visible(self.NOTE_ADD) and self.ca_close_notes(),
            self.reset_view,
        ]
        for step in steps:
            try:
                step()
            except Exception as error:
                print("[CA] Recovery step failed:", error)

    def phase(self, name, action):
        """Same as the shared phase(), but tidies up after a failure so the
        next phase starts from a clean grid."""
        passed = super().phase(name, action)
        if not passed:
            self.recover()
        return passed

    def known_bug(self, bug_id, label, expected, actual):
        """Like check(), but a failure of a confirmed app bug is recorded as
        KNOWN BUG (listed in known_bugs.csv) instead of failing the run.
        If it passes, the bug may be fixed and it is shown as a normal PASS."""
        if expected == actual:
            return self.check(f"{label} [{bug_id} looks fixed]", expected, actual)
        target = self.report / f"known_bug_{len(self.results) + 1}.png"
        screenshot = str(target) if self.safe_screenshot(target) else ""
        row = {
            "check": f"{label} [{bug_id}]",
            "expected": expected,
            "actual": actual,
            "result": "KNOWN BUG",
            "screenshot": screenshot,
        }
        self.results.append(row)
        self.checkpoint()
        self.known_bugs.append(dict(row, bug=bug_id,
                                    description=self.KNOWN_BUGS[bug_id]))
        print(f"[KNOWN BUG {bug_id}] {label}: "
              f"expected={expected!r}; actual={actual!r}")

    def save_report(self):
        super().save_report()
        import csv

        path = self.report / "known_bugs.csv"
        with path.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, fieldnames=[
                "bug", "description", "check", "expected", "actual", "screenshot",
            ], extrasaction="ignore")
            writer.writeheader()
            writer.writerows(self.known_bugs)
        if self.known_bugs:
            print(f"\nKnown app bugs seen: {len(self.known_bugs)} "
                  f"(not failures) -> {path}")
            for bug in sorted({b['bug'] for b in self.known_bugs}):
                print(f"  {bug}: {self.KNOWN_BUGS[bug]}")

    # =====================================================================
    # Corrective Actions Dashboard (Google Charts)
    # =====================================================================
    def register_available(self, register):
        """A register link only exists while it has records (ng-if)."""
        try:
            self.expand_menu("Open")
        except Exception:
            return False
        return bool(self.visible(self.register_css(register)))

    def open_ca_dashboard(self, enter_rig=True):
        if enter_rig:
            self.open_checklist()
        self.expand_menu("Open")   # opens the Corrective Actions submenu
        mark = self.request_mark()
        self.click(self.CA_DASHBOARD_MENU)
        self.wait_action(mark)
        self.register = None
        # Google Charts draw after the data arrives: wait for every card's
        # hidden data table.
        self.wait.until(
            lambda _: all(self.chart_table(t) is not None
                          for t in self.DASHBOARD_CARDS.values()),
            message="CA Dashboard charts did not load",
        )

    def chart_table(self, title):
        """Hidden data table of the chart under a card title:
        {'headers': [...], 'rows': [[...], ...]} or None."""
        return self.driver.execute_script(
            """
            const want = arguments[0].toLowerCase(), css = arguments[1];
            const t = e => e.textContent.replace(/\\s+/g, ' ').trim();
            const shown = e => e.getClientRects().length > 0;
            const heads = Array.from(document.querySelectorAll('body *')).filter(
                e => shown(e) && e.children.length === 0
                     && t(e).toLowerCase() === want);
            for (const head of heads) {
              let box = head;
              for (let i = 0; i < 6 && box; i++) {
                box = box.parentElement;
                const table = box && box.querySelector(css);
                if (table) {
                  return {
                    headers: Array.from(table.querySelectorAll('thead th')).map(t),
                    rows: Array.from(table.querySelectorAll('tbody tr')).map(
                        tr => Array.from(tr.querySelectorAll('td')).map(t)),
                  };
                }
              }
            }
            return null;
            """,
            title, self.CHART_TABLE,
        )

    @staticmethod
    def to_number(text):
        try:
            value = float(str(text).replace(",", ""))
        except ValueError:
            return 0
        return int(value) if value.is_integer() else value

    def chart_counts(self, key):
        """Single-series chart -> {label: number}."""
        table = self.chart_table(self.DASHBOARD_CARDS[key]) or {"rows": []}
        return {
            clean(row[0]): self.to_number(row[1])
            for row in table["rows"] if len(row) >= 2
        }

    def chart_series_totals(self, key):
        """Multi-series chart (Areas) -> {series: total over all bars}."""
        table = self.chart_table(self.DASHBOARD_CARDS[key]) or {
            "headers": [], "rows": []}
        totals = {}
        for row in table["rows"]:
            for header, cell in zip(table["headers"][1:], row[1:]):
                totals[clean(header)] = (
                    totals.get(clean(header), 0) + self.to_number(cell))
        return totals

    # ---------------- chart marks: hover (tooltip) and click ----------------
    # JS that finds the chart box of a card title (same rule as chart_table).
    CHART_BOX_JS = """
        const want = arguments[0].toLowerCase(), css = arguments[1];
        const t = e => e.textContent.replace(/\\s+/g, ' ').trim();
        const shown = e => e.getClientRects().length > 0;
        let box = null;
        for (const head of Array.from(document.querySelectorAll('body *'))) {
          if (!shown(head) || head.children.length
              || t(head).toLowerCase() !== want) continue;
          let up = head;
          for (let i = 0; i < 6 && up && !box; i++) {
            up = up.parentElement;
            if (up && up.querySelector(css) && up.querySelector('svg')) box = up;
          }
          if (box) break;
        }
    """
    CHART_POPUP = (
        ".modal.in, .modal.show, .modal[style*='display: block'], "
        ".sweet-alert.visible"
    )

    def chart_marks(self, title):
        """Data marks (bars / pie slices) of a card's chart, in DOM order."""
        return self.driver.execute_script(self.CHART_BOX_JS + """
            if (!box) return [];
            const svg = box.querySelector('svg');
            const bad = ['', 'none', '#ffffff', '#fff', 'white', 'transparent'];
            return Array.from(svg.querySelectorAll('rect, path, circle')).filter(e => {
              const fill = (e.getAttribute('fill') || '').toLowerCase();
              if (bad.includes(fill) || fill.startsWith('url')) return false;
              if (e.getAttribute('fill-opacity') === '0') return false;
              const r = e.getBoundingClientRect();
              if (r.width < 3 || r.height < 1.5) return false;   // gridlines
              if (e.tagName !== 'path' && r.width <= 16 && r.height <= 16)
                return false;                                     // legend keys
              if (e.tagName === 'circle' && r.width < 40) return false;
              return true;
            });
        """, title, self.CHART_TABLE)

    def chart_texts(self, title):
        return self.driver.execute_script(self.CHART_BOX_JS + """
            if (!box) return [];
            return Array.from(box.querySelectorAll('svg text')).map(
                e => e.textContent.trim()).filter(Boolean);
        """, title, self.CHART_TABLE)

    def mark_size(self, mark):
        rect = self.driver.execute_script(
            "const r = arguments[0].getBoundingClientRect();"
            "return {tag: arguments[0].tagName.toLowerCase(),"
            " width: r.width, height: r.height,"
            " fill: arguments[0].getAttribute('fill')};", mark)
        return rect

    def hover_mark(self, title, mark):
        """Hover a bar/slice; returns the tooltip text that appeared."""
        before = self.chart_texts(title)
        ActionChains(self.driver).move_to_element(mark).pause(0.6).perform()
        html_tip = [clean(e.text) for e in self.driver.find_elements(
            By.CSS_SELECTOR, ".google-visualization-tooltip") if e.is_displayed()]
        if html_tip:
            return " ".join(html_tip)
        after = self.chart_texts(title)
        rest = list(before)
        new = []
        for text in after:
            if text in rest:
                rest.remove(text)
            else:
                new.append(text)
        return clean(" ".join(new))

    def dashboard_state(self):
        return {
            "url": self.driver.current_url,
            "windows": len(self.driver.window_handles),
            "popup": bool(self.visible(self.CHART_POPUP)),
            "grid": bool(self.visible(self.CA_ROWS)),
            "dashboard": self.chart_table(self.DASHBOARD_CARDS["all"]) is not None,
        }

    def click_mark(self, mark, wait=5):
        """Click a bar/slice and report what the app did:
        'register' (grid opened), 'popup', 'window' (new tab) or 'none'."""
        before = self.dashboard_state()
        ActionChains(self.driver).move_to_element(mark).pause(0.2).click().perform()

        def changed(_):
            now = self.dashboard_state()
            if now["windows"] > before["windows"]:
                return "window"
            if now["popup"] and not before["popup"]:
                return "popup"
            if now["grid"] and not now["dashboard"]:
                return "register"
            if now["url"] != before["url"]:
                return "url"
            return False

        try:
            return WebDriverWait(self.driver, wait, poll_frequency=0.3).until(changed)
        except TimeoutException:
            return "none"

    def close_chart_popup(self):
        """Close a modal / SweetAlert opened from a chart click."""
        if self.visible(self.ALERT_CONFIRM):
            self.alert_answer(confirm=True)
            return
        for css in (".modal.in .close, .modal.show .close, "
                    ".modal[style*='display: block'] .close",
                    ".modal.in [data-dismiss='modal'], "
                    ".modal.show [data-dismiss='modal']"):
            for button in self.visible(css):
                if self.click_element(button):
                    break
        if self.visible(self.CHART_POPUP):
            self.driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
        self.wait.until(lambda _: not self.visible(self.CHART_POPUP),
                        message="Chart popup did not close")

    def popup_rows(self):
        """Table rows shown inside an open chart popup (text cells)."""
        return self.driver.execute_script("""
            const t = e => e.textContent.replace(/\\s+/g, ' ').trim();
            const pop = Array.from(document.querySelectorAll(arguments[0]))
                .find(e => e.getClientRects().length > 0);
            if (!pop) return [];
            return Array.from(pop.querySelectorAll('tbody tr'))
                .filter(tr => tr.getClientRects().length > 0)
                .map(tr => Array.from(tr.querySelectorAll('td')).map(t))
                .filter(cells => cells.length > 1);
        """, self.CHART_POPUP)

    # =====================================================================
    # Pending: Approve / Decline / Cancel and Delete Record
    # =====================================================================
    def pending_decision_open(self):
        return bool(self.visible(self.PENDING_APPROVE))

    def open_pending_decision(self, reference):
        """Click 'Change Status to Close' on a Pending row.
        Returns the popup text and its three buttons."""
        self.row_action(reference, self.ROW_CLOSE)
        self.element(self.PENDING_APPROVE)
        body = clean(self.driver.find_element(By.TAG_NAME, "body").text)
        buttons = [
            clean(self.element(css).get_attribute("value"))
            for css in (self.PENDING_APPROVE, self.PENDING_DECLINE,
                        self.PENDING_CANCEL)
        ]
        return {
            "prompt_shown": self.PENDING_PROMPT.lower() in body.lower(),
            "buttons": buttons,
        }

    def pending_choose(self, decision):
        """decision: 'approve' / 'decline' -> returns the confirm alert;
        'cancel' -> closes the popup."""
        css = {
            "approve": self.PENDING_APPROVE,
            "decline": self.PENDING_DECLINE,
            "cancel": self.PENDING_CANCEL,
        }[decision]
        mark = self.request_mark()
        self.click(css)
        if decision == "cancel":
            self.wait.until(lambda _: not self.pending_decision_open(),
                            message="Approve popup did not close")
            self.wait_action(mark)
            return None
        return self.alert()

    def close_pending_decision(self):
        """Leave the Approve/Decline popup if it is still open."""
        if self.pending_decision_open():
            self.pending_choose("cancel")

    def pending_decide(self, reference, decision):
        """Full Approve or Decline: popup -> confirm -> success alert -> OK.
        Returns the success alert."""
        self.open_pending_decision(reference)
        self.pending_choose(decision)
        mark = self.request_mark()
        self.click(self.ALERT_CONFIRM)
        self.wait_action(mark)
        success = self.alert()
        self.alert_answer(confirm=True)
        self.close_pending_decision()
        self.wait_ca_grid()
        return success

    def start_delete(self, reference):
        self.row_action(reference, self.ROW_DELETE)
        return self.alert()

    def delete_record(self, reference):
        """Permanent delete: confirm -> success alert -> OK."""
        self.start_delete(reference)
        mark = self.request_mark()
        self.click(self.ALERT_CONFIRM)
        self.wait_action(mark)
        success = self.alert()
        self.alert_answer(confirm=True)
        self.wait_ca_grid()
        return success

    def close_record(self, reference, values, image):
        """Open register: close a record with the given form values and image.
        Reloads first, because old form errors stay until reload (CA-02).
        Returns the success alert (already answered with OK)."""
        self.reload_register()
        self.open_close_form(reference)
        self.fill_close_form(values)
        self.upload_close_image(image)
        success = self.submit_close_form()
        self.alert_answer(confirm=True)
        self.wait_ca_grid()
        return success

    # =====================================================================
    # Details modal
    # =====================================================================
    def details_modal(self):
        return self.wait.until(
            lambda d: next(
                (
                    m for m in d.find_elements(By.CSS_SELECTOR, ".modal")
                    if m.is_displayed() and self.DETAILS_TITLE in m.text
                ),
                False,
            ),
            message="Corrective Action Details modal did not open",
        )

    def open_details(self, reference):
        self.row_action(reference, self.ROW_DETAILS)
        return self.details_modal()

    def details(self):
        """{fields: {label: {value, readonly}}, images, buttons}."""
        modal = self.details_modal()
        return self.driver.execute_script(
            """
            const modal = arguments[0], labels = arguments[1];
            const t = e => e.textContent.replace(/\\s+/g, ' ').trim();
            const shown = e => e.getClientRects().length > 0;
            const fields = {};
            const inputs = Array.from(
                modal.querySelectorAll('input, textarea, select')
            ).filter(shown);

            // The label is the nearest earlier sibling (or ancestor's sibling)
            // whose text is one of the known labels.
            for (const input of inputs) {
              let node = input, label = '';
              for (let i = 0; i < 4 && node && !label; i++) {
                let prev = node.previousElementSibling;
                while (prev && !label) {
                  const text = t(prev);
                  if (labels.includes(text)) label = text;
                  prev = prev.previousElementSibling;
                }
                node = node.parentElement;
              }
              if (label && !(label in fields)) {
                fields[label] = {
                  value: (input.value || '').replace(/\\s+/g, ' ').trim(),
                  readonly: input.disabled || input.readOnly,
                };
              }
            }

            const images = Array.from(modal.querySelectorAll('img'))
              .filter(shown).map(i => i.getAttribute('src'));
            const buttons = Array.from(
                modal.querySelectorAll('.modal-footer button')
            ).filter(shown).map(t);
            return {fields, images, buttons};
            """,
            modal, self.DETAILS_LABELS,
        )

    def close_details(self):
        self.click(self.DETAILS_CLOSE)
        self.wait.until(
            lambda d: not any(
                m.is_displayed() and self.DETAILS_TITLE in m.text
                for m in d.find_elements(By.CSS_SELECTOR, ".modal")
            ),
            message="Details modal did not close",
        )

    @staticmethod
    def description(row):
        """Grid Height/Weight as shown in Details and the PDF."""
        parts = []
        for label, key in (("Height", "height"), ("Weight", "weight")):
            value = row.get(key) or ""
            if value and value not in ("0", "0.0"):
                unit = row.get(key + "_unit") or ""
                parts.append(f"{label} : {value}{(' ' + unit) if unit else ''}")
        return " - ".join(parts)

    def expected_details(self, row):
        return {
            "Reference #": row["reference"],
            "Item Type": row["item_type"],
            "Recommended Action": row["recommended"],
            "Severity": row["severity"],
            "Description": self.description(row),
            "Observation": row["observation"],
            "Status": row["status"],
        }

    # =====================================================================
    # SweetAlert
    # =====================================================================
    def alert(self):
        box = self.element(self.ALERT)
        return {
            "title": clean(box.find_element(By.CSS_SELECTOR, "h2").text),
            "text": clean(box.find_element(By.CSS_SELECTOR, "p").text),
            "buttons": [
                clean(b.text)
                for b in box.find_elements(By.CSS_SELECTOR, "button")
                if b.is_displayed()
            ],
        }

    def alert_answer(self, confirm=True):
        mark = self.request_mark()
        self.click(self.ALERT_CONFIRM if confirm else self.ALERT_CANCEL)
        self.wait.until(
            lambda _: not self.visible(self.ALERT),
            message="SweetAlert did not close",
        )
        self.wait_action(mark)

    # =====================================================================
    # Close corrective action form
    # =====================================================================
    def start_close(self, reference=None, from_details=False):
        """Grid icon (reference) or Details button; returns the confirm alert."""
        if from_details:
            self.click(self.DETAILS_CLOSE_ACTION)
        else:
            self.row_action(reference, self.ROW_CLOSE)
        return self.alert()

    def open_close_form(self, reference=None, from_details=False):
        self.start_close(reference, from_details)
        self.alert_answer(confirm=True)
        self.element(self.CLOSE_FORM["updater"])

    def close_form_open(self):
        return bool(self.visible(self.CLOSE_FORM["updater"]))

    def close_modal(self):
        # Exact class "modal" (not modal-body / modal-content).
        return self.element(self.CLOSE_FORM["updater"]).find_element(
            By.XPATH,
            "./ancestor::div[contains(concat(' ',normalize-space(@class),' '),"
            "' modal ')][1]",
        )

    def close_field(self, key):
        return self.element(self.CLOSE_FORM[key])

    def close_form_state(self):
        state = {}
        for key, css in self.CLOSE_FORM.items():
            field = self.element(css)
            state[key] = {
                "value": field.get_attribute("value"),
                "editable": field.is_enabled()
                and not field.get_dom_attribute("readonly"),
                "maxlength": field.get_dom_attribute("maxlength"),
            }
        return state

    def fill_close_form(self, values):
        for key, value in values.items():
            field = self.close_field(key)
            field.send_keys(Keys.CONTROL, "a", Keys.BACKSPACE)
            if value:
                field.send_keys(value)

    def close_model_values(self):
        """Value the app (Angular model) holds for each Close-form field."""
        values = {}
        for key, css in self.CLOSE_FORM.items():
            field = self.close_field(key)
            values[key] = self.driver.execute_script(
                """
                const e = arguments[0];
                if (!window.angular) return null;
                const scope = angular.element(e).scope();
                const model = e.getAttribute('ng-model');
                return scope && model ? (scope.$eval(model) ?? '') : null;
                """,
                field,
            )
        return values

    def clear_close_form(self):
        self.fill_close_form({k: "" for k in self.CLOSE_FORM if k != "logged_by"})

    def close_form_errors(self):
        """Visible '... is required' messages inside the Close form."""
        modal = self.close_modal()
        return sorted({
            clean(e.text)
            for e in modal.find_elements(
                By.XPATH, ".//*[contains(normalize-space(text()),'is required')]"
            )
            if e.is_displayed() and clean(e.text)
        })

    def close_images(self):
        """Uploaded thumbnails in the Close form (the '+' add icon excluded)."""
        return self.driver.execute_script(
            """
            const modal = arguments[0], add = arguments[1];
            return Array.from(modal.querySelectorAll('img')).filter(img =>
                img.getClientRects().length > 0
                && !img.matches(add)
                && img.naturalWidth > 0
                && img.getBoundingClientRect().width >= 40
            ).length;
            """,
            self.close_modal(), self.CLOSE_IMAGE_ADD,
        )

    def close_image_attached(self):
        return self.close_images() > 0

    def upload_close_image(self, path):
        path = Path(path).resolve()
        assert path.is_file(), f"Image missing: {path}"
        before = self.close_images()
        field = self.driver.find_element(By.CSS_SELECTOR, self.CLOSE_IMAGE_INPUT)
        self.driver.execute_script("arguments[0].style.visibility='visible';", field)
        mark = self.request_mark()
        field.send_keys(str(path))
        self.driver.execute_script("arguments[0].style.visibility='hidden';", field)
        self.wait_action(mark)
        # A thumbnail (with a red x) appears; the '+' icon stays for more images.
        self.wait.until(
            lambda _: self.close_images() > before,
            message="Close form image thumbnail did not appear",
        )

    def cancel_close_form(self, use_x=False):
        if use_x:
            button = self.close_modal().find_element(By.CSS_SELECTOR, "button.close")
            reachable = self.click_element(button)
            if not self.close_x_checked:
                self.known_bug("CA-04",
                               "Close form x reachable (not hidden behind top bar)",
                               True, reachable)
                self.close_x_checked = True
            if not reachable:
                self.driver.execute_script("arguments[0].click();", button)
        else:
            self.click(self.CLOSE_CANCEL)
        self.wait.until(
            lambda _: not self.close_form_open(),
            message="Close form did not close",
        )
        if self.visible(self.DETAILS_CLOSE):
            self.close_details()

    def submit_close_form(self, expect_success=True):
        """Click 'Close Corrective Action'. Returns the alert or the errors."""
        mark = self.request_mark()
        self.click(self.CLOSE_SUBMIT)
        self.wait_action(mark)
        if expect_success:
            return self.alert()
        return self.close_form_errors()

    # =====================================================================
    # Notes (reuses the tested Notes helpers of the Inventory pages)
    # =====================================================================
    def ca_open_notes(self, reference):
        self.row_action(reference, self.ROW_NOTES)
        self.notes_list()

    def ca_close_notes(self):
        """Close the Notes list with its top-right x and return to the grid.

        On this page the x sits behind the site's top bar. That is recorded
        once as a failed check, then the x is clicked by script so the test
        can continue.
        """
        root = self.modal_scope(self.notes_list)
        buttons = [
            b for b in root.find_elements(
                By.CSS_SELECTOR, "button.close[data-dismiss='modal']")
            if b.is_displayed()
        ]
        assert buttons, "Notes list x button not found"
        button = buttons[0]

        reachable = self.click_element(button)
        if not self.notes_x_checked:
            self.known_bug("CA-04", "Notes x reachable (not hidden behind top bar)",
                           True, reachable)
            self.notes_x_checked = True
        if not reachable:
            self.driver.execute_script("arguments[0].click();", button)

        self.wait.until(
            lambda _: not self.visible(self.NOTE_ADD),
            message="Notes list did not close",
        )
        self.wait_ca_grid()

    def remove_leftover_notes(self, prefixes=("QA CA Note ", "QA CA Cancel ")):
        """Delete notes left by earlier failed runs (Notes list must be open)."""
        removed = []
        for note in self.note_data():
            if note["subject"].startswith(prefixes):
                self.owned_notes.add(note["subject"])
                self.delete_note(note["subject"], confirm=True)
                removed.append(note["subject"])
        if removed:
            print("[CA] Removed leftover notes:", removed)
        return removed

    def note_created_on_for(self, subject):
        """CreatedOn text of one note in the Notes list."""
        row = self.find_note(subject)
        return clean(
            row.find_element(By.CSS_SELECTOR, "[ng-bind^='n.CreatedOn']").text
        )

    def note_created_on(self):
        """CreatedOn column of the Notes list (dd-MMM-yy)."""
        return [
            clean(r.find_element(By.CSS_SELECTOR, "[ng-bind^='n.CreatedOn']").text)
            for r in self.note_rows()
        ]

    def open_add_note(self):
        self.modal_click(self.notes_list, self.NOTE_ADD)
        self.note_form()

    def open_view_note(self, subject):
        self.wait.until(
            lambda _: self.click_element(
                self.find_note(subject).find_element(By.CSS_SELECTOR, "[title='View']")
            )
        )
        self.note_form()

    def note_field(self, css):
        return self.note_form().find_element(By.CSS_SELECTOR, css)

    def note_buttons(self):
        return sorted(
            clean(button.text)
            for button in self.modal_scope(self.note_form).find_elements(
                By.CSS_SELECTOR, "button.modern-btn"
            )
            if button.is_displayed() and clean(button.text)
        )

    def set_note_status(self, value):
        Select(self.note_field(self.NOTE_STATUS)).select_by_value(value)

    def note_form_state(self):
        def read(css):
            field = self.note_field(css)
            return {
                "value": clean(field.get_attribute("value")),
                "editable": field.is_enabled(),
                "maxlength": field.get_dom_attribute("maxlength"),
            }

        return {
            "subject": read(self.NOTE_SUBJECT),
            "description": read(self.NOTE_DESCRIPTION),
            "status": read(self.NOTE_STATUS),
            "created_on": read(self.NOTE_CREATED_ON),
        }

    @staticmethod
    def today(long_year=True):
        return date.today().strftime("%d-%b-%Y" if long_year else "%d-%b-%y")

    @staticmethod
    def yesterday(long_year=False):
        day = date.today() - timedelta(days=1)
        return day.strftime("%d-%b-%Y" if long_year else "%d-%b-%y")

    # =====================================================================
    # exports
    # =====================================================================
    @staticmethod
    def match_line(row, candidates, pairs, used, compare=norm):
        """Pick the export line that belongs to this grid row.
        Ref No is not unique, so every candidate is scored on several
        fields (pairs = [(get value from line, grid key), ...]) and the best
        unused one wins. Returns None when nothing is left."""
        best, best_score = None, -1
        for line in candidates:
            if id(line) in used:
                continue
            score = sum(
                compare(get(line)) == compare(row.get(key)) for get, key in pairs
            )
            if score > best_score:
                best, best_score = line, score
        if best is not None:
            used.add(id(best))
        return best

    def download(self, kind):
        """Export from the Corrective Actions buttons (the parent Checklist
        page has its own download() for the Checklist buttons)."""
        return InventoryExtensions.download(self, kind)

    def export_no_records(self, kind):
        """Click an export button while the grid is empty: alert, no file."""
        import os

        folder = Path(os.environ["DROPS_DOWNLOAD_DIR"])
        before = {p.name for p in folder.iterdir()}
        self.click(self.EXPORT_PDF if kind == "pdf" else self.EXPORT_EXCEL)
        popup = self.popup()
        self.close_popup()
        after = {p.name for p in folder.iterdir()}
        return popup, sorted(after - before)

    def verify_ca_excel(self, path, rows):
        from openpyxl import load_workbook

        book = load_workbook(path)
        sheet = book.worksheets[0]
        values = [
            ["" if v is None else str(v) for v in row]
            for row in sheet.iter_rows(values_only=True)
        ]
        images = sorted(img.anchor._from.row for img in sheet._images)
        book.close()

        name = Path(path).name
        self.check(f"Excel {name} / headers", self.EXCEL_HEADERS,
                   [clean(v) for v in values[0][:8]])
        data = [v for v in values[1:] if any(clean(c) for c in v)]
        self.check(f"Excel {name} / row count", len(rows), len(data))

        used = set()
        pairs = [(lambda v: v[1], "item_type"), (lambda v: v[4], "observation"),
                 (lambda v: v[5], "recommended")]
        for row in rows:
            ref = row["reference"]
            line = self.match_line(
                row, [v for v in data if clean(v[2]) == ref], pairs, used)
            if line is None:
                self.check(f"Excel {name} / ref {ref} present", True, False)
                continue
            for column, key in ((1, "item_type"), (3, "location"),
                                (4, "observation"), (5, "recommended"),
                                (6, "severity"), (7, "status")):
                self.check(
                    f"Excel {name} / ref {ref} / {self.EXCEL_HEADERS[column]}",
                    norm(row[key]), norm(line[column]),
                )
        self.check(
            f"Excel {name} / one photo per row in column A",
            list(range(1, len(data) + 1)),
            images,
        )

    def verify_ca_pdf(self, path, rows):
        import pymupdf

        name = Path(path).name
        table_rows, header_cells, photos, text = [], {}, 0, ""
        with pymupdf.open(path) as document:
            for page in document:
                text += page.get_text()
                image_boxes = [
                    pymupdf.Rect(info["bbox"]) for info in page.get_image_info()
                ]
                for table in page.find_tables().tables:
                    data = table.extract()
                    for index, cells in enumerate(data):
                        cells = [clean(c or "") for c in cells]
                        if cells[:2] == ["Photo", "Item Type"]:
                            header = cells
                            for line in data[index + 1:]:
                                table_rows.append(
                                    dict(zip(header, [c or "" for c in line]))
                                )
                            for row_obj in table.rows[index + 1:]:
                                cell = row_obj.cells[0]
                                if cell and any(
                                    pymupdf.Rect(cell).contains(
                                        pymupdf.Point(
                                            (b.x0 + b.x1) / 2,
                                            (b.y0 + b.y1) / 2,
                                        )
                                    )
                                    for b in image_boxes
                                ):
                                    photos += 1
                        elif cells and cells[0] in ("Client", "RigName", "Location"):
                            header_cells[cells[0]] = next(
                                (c for c in cells[1:] if c), "")
                            for key, value in zip(cells, cells[1:]):
                                if key in ("Job No", "Report Issue Date"):
                                    header_cells[key] = value

        self.check(f"PDF {name} / title", True, self.PDF_TITLE in clean(text))
        for label, key, value in (("Client", "Client", happy.CLIENT),
                                  ("Rig", "RigName", happy.RIG),
                                  ("Job No", "Job No", happy.JOB)):
            self.check(f"PDF {name} / {label}", pdf_norm(value),
                       pdf_norm(header_cells.get(key)))
        self.check(f"PDF {name} / row count", len(rows), len(table_rows))

        used = set()
        pairs = [(lambda r: r.get("Item Type"), "item_type"),
                 (lambda r: r.get("Observation"), "observation"),
                 (lambda r: r.get("Recommended Actions"), "recommended")]
        for row in rows:
            ref = row["reference"]
            wanted = {pdf_norm(ref + (row.get("drawing") or "")), pdf_norm(ref)}
            line = self.match_line(
                row,
                [r for r in table_rows
                 if pdf_norm(r.get("Item Ref ID / Drawing No.")) in wanted],
                pairs, used, compare=pdf_norm)
            if line is None:
                self.check(f"PDF {name} / ref {ref} present", True, False)
                continue
            for header, key in (("Item Type", "item_type"), ("Location", "location"),
                                ("Observation", "observation"),
                                ("Recommended Actions", "recommended"),
                                ("Severity", "severity"), ("Status", "status")):
                self.check(f"PDF {name} / ref {ref} / {header}",
                           pdf_norm(row[key]), pdf_norm(line.get(header)))
            self.check(f"PDF {name} / ref {ref} / Description",
                       pdf_norm(self.description(row)),
                       pdf_norm(line.get("Description")))

        self.check(f"PDF {name} / one photo per row", len(table_rows), photos)
        counts = Counter(row["severity"] for row in rows)
        self.check(
            f"PDF {name} / severity summary",
            {k: True for k in counts},
            {k: f"{k}:{n}" in compact(text) for k, n in counts.items()},
        )

    # =====================================================================
    # Pending exports
    # =====================================================================
    def verify_pending_excel(self, path, rows, orders=None, expect_name="pending"):
        """Pending and Close out Excel (same layout).
        orders: {order_key(row): order number} for records the test closed.
        expect_name: word the file name must contain (Pending: CA-08)."""
        from openpyxl import load_workbook

        orders = orders or {}
        book = load_workbook(path)
        sheet = book.worksheets[0]
        values = [
            ["" if v is None else str(v) for v in row]
            for row in sheet.iter_rows(values_only=True)
        ]
        images = sorted(img.anchor._from.row for img in sheet._images
                        if img.anchor._from.col == 0)
        book.close()

        name = Path(path).name
        head = self.PENDING_EXCEL_HEADERS
        self.check(f"Excel {name} / headers", head,
                   [clean(v) for v in values[0][:len(head)]])
        data = [v for v in values[1:] if any(clean(c) for c in v)]
        self.check(f"Excel {name} / row count", len(rows), len(data))
        self.check(f"Excel {name} / one photo per row in column A",
                   list(range(1, len(data) + 1)), images)

        if expect_name == "pending":
            self.known_bug("CA-08", f"Excel {name} / file name says Pending", True,
                           "pending" in name.lower())
        elif expect_name:
            self.check(f"Excel {name} / file name says {expect_name}", True,
                       expect_name in name.lower())
        col = {h: i for i, h in enumerate(head)}
        used = set()
        pairs = [(lambda v: v[col["Item Type"]], "item_type"),
                 (lambda v: v[col["Observation"]], "observation"),
                 (lambda v: v[col["Recommended Actions"]], "recommended")]
        for row in rows:
            ref = row["reference"]
            # No Ref No column. Location holds the ref (CA-05); if that is
            # ever fixed, every line is a candidate and the fields decide.
            same_ref = [v for v in data if clean(v[col["Location"]]) == ref]
            line = self.match_line(row, same_ref or data, pairs, used)
            if line is None:
                self.check(f"Excel {name} / ref {ref} present", True, False)
                continue
            for header, key in (("Item Type", "item_type"),
                                ("Observation", "observation"),
                                ("Recommended Actions", "recommended"),
                                ("Severity", "severity"), ("status", "status")):
                self.check(f"Excel {name} / ref {ref} / {header}",
                           norm(row[key]), norm(line[col[header]]))
            self.known_bug("CA-05", f"Excel {name} / ref {ref} / Location",
                           norm(row["location"]), norm(line[col["Location"]]))
            after = line[col["AfterImage"]]
            if clean(after):
                self.known_bug("CA-06", f"Excel {name} / ref {ref} / AfterImage "
                               "has no server path", False,
                               bool(re.search(r"[A-Za-z]:\\|\\\\|/close_caimages", after)))
            self.check(f"Excel {name} / ref {ref} / OrderNumber only on "
                       "portal-closed records", self.from_portal(row),
                       bool(clean(line[col["OrderNumber"]])))
            if self.order_key(row) in orders:
                self.check(f"Excel {name} / ref {ref} / OrderNumber",
                           orders[self.order_key(row)],
                           clean(line[col["OrderNumber"]]))

    def verify_pending_pdf(self, path, rows, orders=None, title=None,
                           expect_name="pending"):
        """Pending and Close out PDF (same layout).
        orders: {order_key(row): order number} for records the test closed.
        title: report title (default: Pending). expect_name: see Excel."""
        import pymupdf

        orders = orders or {}
        name = Path(path).name
        table_rows, photos, text = [], 0, ""
        with pymupdf.open(path) as document:
            for page in document:
                text += page.get_text()
                boxes = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
                for table in page.find_tables().tables:
                    data = table.extract()
                    for index, cells in enumerate(data):
                        cells = [clean(c or "") for c in cells]
                        if cells[:2] != ["Before Image", "Item Type"]:
                            continue
                        header = cells
                        for line in data[index + 1:]:
                            table_rows.append(
                                dict(zip(header, [c or "" for c in line])))
                        for row_obj in table.rows[index + 1:]:
                            cell = row_obj.cells[0]
                            if cell and any(
                                pymupdf.Rect(cell).contains(pymupdf.Point(
                                    (b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2))
                                for b in boxes
                            ):
                                photos += 1

        whole = pdf_norm(text)
        self.check(f"PDF {name} / title", True,
                   pdf_norm(title or self.PENDING_PDF_TITLE) in whole)
        for label, value in (("Client", happy.CLIENT), ("Rig", happy.RIG)):
            self.check(f"PDF {name} / {label} shown", True, pdf_norm(value) in whole)
        self.known_bug("CA-07", f"PDF {name} / Job No shown in full", True,
                       pdf_norm(happy.JOB) in whole)
        self.check(f"PDF {name} / row count", len(rows), len(table_rows))
        self.check(f"PDF {name} / one photo per row", len(table_rows), photos)

        def ref_of(line):
            first = clean(line.get("Item Ref ID / Drawing No.")).split(" ")
            return first[0] if first else ""

        if expect_name == "pending":
            self.known_bug("CA-08", f"PDF {name} / file name says Pending", True,
                           "pending" in name.lower())
        elif expect_name:
            self.check(f"PDF {name} / file name says {expect_name}", True,
                       expect_name in name.lower())
        used = set()
        pairs = [(lambda r: r.get("Item Type"), "item_type"),
                 (lambda r: r.get("Observation"), "observation"),
                 (lambda r: r.get("Recommended Action"), "recommended")]
        for row in rows:
            ref = row["reference"]
            line = self.match_line(
                row, [r for r in table_rows if ref_of(r) == ref], pairs, used,
                compare=pdf_norm)
            if line is None:
                self.check(f"PDF {name} / ref {ref} present", True, False)
                continue
            for header, key in (("Item Type", "item_type"), ("Location", "location"),
                                ("Observation", "observation"),
                                ("Recommended Action", "recommended"),
                                ("Severity", "severity"), ("Status", "status")):
                self.check(f"PDF {name} / ref {ref} / {header}",
                           pdf_norm(row[key]), pdf_norm(line.get(header)))
            if self.description(row):
                self.check(f"PDF {name} / ref {ref} / Description",
                           pdf_norm(self.description(row)),
                           pdf_norm(line.get("Description")))
            self.check(f"PDF {name} / ref {ref} / Order only on portal-closed "
                       "records", self.from_portal(row),
                       bool(clean(line.get("Order"))))
            detail = pdf_norm(line.get("Update Detail"))
            for key in ("updater", "position", "detail"):
                if row["updater"][key]:
                    self.check(f"PDF {name} / ref {ref} / Update Detail has {key}",
                               True, pdf_norm(row["updater"][key]) in detail)
            if self.order_key(row) in orders:
                self.known_bug("CA-07", f"PDF {name} / ref {ref} / Order",
                               pdf_norm(orders[self.order_key(row)]),
                               pdf_norm(line.get("Order")))

        counts = Counter(row["severity"] for row in rows)
        self.check(f"PDF {name} / severity summary",
                   {k: True for k in counts},
                   {k: f"{k}:{n}" in compact(text) for k, n in counts.items()})