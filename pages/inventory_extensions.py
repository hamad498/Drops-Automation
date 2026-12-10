import json
import os
import re
import shutil
import traceback
from collections import Counter
from datetime import datetime
from pathlib import Path
from time import monotonic

from selenium.common.exceptions import (
    StaleElementReferenceException, ElementClickInterceptedException,
    ElementNotInteractableException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select


STABILITY_VERSION = "2026-12-08-grid-reset-v1"


class InventoryExtensions:
    FILTERS = {
        "zone": "select[ng-model='ZoneId']",
        "area": "select[ng-model='AreaId']",
        "status": "select[ng-model='Status']",
    }

    def block(self, text):
        if text not in self.extra_blocked:
            self.extra_blocked.append(text)
            print("[BLOCKED] " + text)

    def recover_grid(self):
        if getattr(self, "browser_unavailable", False):
            self.block("Browser connection unavailable; UI recovery not attempted")
            return False
        try:
            if self.visible(".sweet-alert.visible"):
                if self.visible(
                    ".sweet-alert.visible button.cancel"
                ):
                    self.click(
                        ".sweet-alert.visible button.cancel"
                    )
                else:
                    self.close_popup()

            if self.visible(
                "input[ng-model='NotesObj.Subject']"
            ):
                self.dismiss_note_form(use_x=False)

            if self.visible(
                "[title='Add Note'][ng-click='ViewNotes()']"
            ):
                self.close_notes()

            if self.visible(self.NAME):
                self.show_grid()

            self.reset_filters()
            return True

        except Exception:
            (
                self.report / "recovery_error.txt"
            ).write_text(
                traceback.format_exc(),
                encoding="utf-8",
            )
            return False

    def phase(self, name, action):
        try:
            action()
            self.checkpoint()
            return True
        except Exception as error:
            detail = traceback.format_exc()
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", name)
            self.capture_error(slug, error, detail)
            self.check(name + " / execution completed", True, False)
            self.block(name + ": dependent checks stopped; see " + slug + "_error.txt")
            return False


    def request_mark(self):
        return self.driver.execute_script(
            """
            if (!window.__inventoryQA) {
                const q = window.__inventoryQA = {
                    n: 0,
                    calls: []
                };

                const send = XMLHttpRequest.prototype.send;

                XMLHttpRequest.prototype.send = function() {
                    const r = {
                        id: ++q.n,
                        done: false
                    };

                    q.calls.push(r);

                    this.addEventListener(
                        'loadend',
                        () => { r.done = true; },
                        {once: true}
                    );

                    try {
                        return send.apply(this, arguments);
                    } catch (e) {
                        r.done = true;
                        throw e;
                    }
                };

                if (window.fetch) {
                    const originalFetch = window.fetch;

                    window.fetch = function() {
                        const r = {
                            id: ++q.n,
                            done: false
                        };

                        q.calls.push(r);

                        return originalFetch
                            .apply(this, arguments)
                            .finally(() => {
                                r.done = true;
                            });
                    };
                }
            }

            return window.__inventoryQA.n;
            """
        )

    def wait_action(self, mark):
        started = monotonic()
        last = None
        repeats = 0

        def done(_):
            nonlocal last, repeats

            state = self.driver.execute_script(
                """
                const q = window.__inventoryQA;

                if (!q) return [0, 0];

                const calls = q.calls.filter(
                    r => r.id > arguments[0]
                );

                return [
                    calls.length,
                    calls.filter(r => !r.done).length
                ];
                """,
                mark,
            )

            if state[1]:
                repeats = 0
                return False

            repeats = (
                repeats + 1
                if state == last
                else 1
            )
            last = state

            return (
                repeats >= 4
                and monotonic() - started >= 1.5
            )

        self.wait.until(
            done,
            message=(
                "Requests triggered by inventory action "
                "did not settle"
            ),
        )

    def status(self, value):
        self.grid_select("status", value)

    def grid_select(self, key, value):
        element = self.element(self.FILTERS[key])
        if element.get_attribute("value") == value:
            self.wait_grid()
            return
        mark = self.request_mark()
        Select(element).select_by_value(value)
        self.wait_action(mark)
        self.wait_grid()


    def grid_options(self, key):
        return self.driver.execute_script(
            """
            return Array.from(arguments[0].options)
                .filter(
                    o => o.value
                    && o.value !== '?'
                    && !o.disabled
                )
                .map(o => ({
                    value: o.value,
                    label: o.textContent.trim()
                }));
            """,
            self.element(self.FILTERS[key]),
        )

    def notes_only(self, value):
        element = self.element("#CheckProfTech")

        if element.is_selected() != value:
            mark = self.request_mark()
            self.click("#CheckProfTech")
            self.wait_action(mark)

        self.wait_grid()

    def search(self, text, enter=False):
        # Explicit search tests still exercise the requested button/Enter action.
        self.wait_grid()
        mark = self.request_mark()
        element = self.element("input[ng-model='searchval']")
        element.send_keys(Keys.CONTROL, "a", Keys.BACKSPACE)
        if text:
            self.element("input[ng-model='searchval']").send_keys(text)
        # OnChangeOfSearch may replace the input; locate it again for Enter.
        if enter:
            self.element("input[ng-model='searchval']").send_keys(Keys.ENTER)
        else:
            self.click("button[ng-click='GetInventorySearch()']")
        self.wait_action(mark)
        self.wait_grid()


    def reset_filters(self):
        self.wait_grid()
        if self.element("#CheckProfTech").is_selected():
            self.notes_only(False)
        # An already blank search needs no button click or request.
        if self.element("input[ng-model='searchval']").get_attribute("value"):
            self.search("", enter=True)
        for key in ("zone", "area", "status"):
            if self.element(self.FILTERS[key]).get_attribute("value") != "":
                self.grid_select(key, "")
        self.wait_grid()


    @staticmethod
    def fingerprints(rows):
        return Counter(
            (
                row["reference"],
                row["item_type"],
                tuple(row["cells"]),
                row["photo"],
                row.get("notes", 0),
            )
            for row in rows
        )

    def checked_snapshot(self, name, expected=None):
        rows = self.all_rows()

        self.check(
            name + " / all pages vs pagination",
            self.wait_grid()["TotalRecords"],
            len(rows),
        )

        if expected is not None:
            self.check(
                name + " / exact record multiset",
                self.fingerprints(expected),
                self.fingerprints(rows),
            )

        return rows

    def verify_filters(self, reference):
        self.reset_filters()
        both = self.checked_snapshot("Both baseline")

        self.check(
            "Unfiltered Both / sidebar count",
            self.sidebar_count(),
            len(both),
        )
        self.check(
            "No Zone / no selectable Area",
            [],
            self.grid_options("area"),
        )

        partition = {}

        for status in ("Existing", "Client Added", ""):
            self.status(status)
            base = self.checked_snapshot(
                status or "Both"
            )
            partition[status] = base

            self.notes_only(True)
            self.checked_snapshot(
                (status or "Both") + " / notes only",
                [
                    row
                    for row in base
                    if row["notes"] > 0
                ],
            )

            self.notes_only(False)
            self.checked_snapshot(
                (status or "Both") + " / notes off",
                base,
            )

            for zone in self.grid_options("zone"):
                self.grid_select(
                    "zone",
                    zone["value"],
                )

                self.check(
                    "Zone change / Area selection reset",
                    "",
                    self.element(
                        self.FILTERS["area"]
                    ).get_attribute("value"),
                )

                prefix = zone["label"] + " - "

                zone_rows = [
                    row
                    for row in base
                    if row["cells"][3].startswith(prefix)
                ]

                label = (
                    (status or "Both")
                    + " / "
                    + zone["label"]
                )

                self.checked_snapshot(label, zone_rows)

                self.notes_only(True)
                self.checked_snapshot(
                    label + " / notes",
                    [
                        row
                        for row in zone_rows
                        if row["notes"] > 0
                    ],
                )
                self.notes_only(False)

                for area in self.grid_options("area"):
                    self.grid_select(
                        "area",
                        area["value"],
                    )

                    expected = [
                        row
                        for row in zone_rows
                        if row["cells"][3].startswith(
                            prefix
                            + area["label"]
                            + " - "
                        )
                    ]

                    name = label + " / " + area["label"]

                    self.checked_snapshot(name, expected)

                    self.notes_only(True)
                    self.checked_snapshot(
                        name + " / notes",
                        [
                            row
                            for row in expected
                            if row["notes"] > 0
                        ],
                    )
                    self.notes_only(False)

                    self.search(reference)
                    self.checked_snapshot(
                        name + " / exact own reference search",
                        [
                            row
                            for row in expected
                            if row["reference"] == reference
                        ],
                    )
                    self.search("")

                self.grid_select("area", "")
                self.checked_snapshot(
                    label + " / Area cleared",
                    zone_rows,
                )

            self.grid_select("zone", "")

            self.check(
                "Zone cleared / Area options empty",
                [],
                self.grid_options("area"),
            )

            self.checked_snapshot(
                (status or "Both") + " / Zone cleared",
                base,
            )

        self.check(
            "Both = Existing + Client Added",
            self.fingerprints(both),
            self.fingerprints(
                partition["Existing"]
                + partition["Client Added"]
            ),
        )

        self.status("")

        own = [
            row
            for row in both
            if row["reference"] == reference
        ]

        for enter in (False, True):
            self.search(reference, enter=enter)
            self.checked_snapshot(
                "Reference search / "
                + ("Enter" if enter else "button"),
                own,
            )

        self.search("QA_NO_MATCH_" + reference)
        self.checked_snapshot("No-match search", [])

        self.verify_empty_exports()

        self.check(
            "Search / maxlength",
            "250",
            self.element(
                "input[ng-model='searchval']"
            ).get_dom_attribute("maxlength"),
        )

        self.search("X" * 251)

        self.check(
            "Search / 251 characters limited to 250",
            250,
            len(
                self.element(
                    "input[ng-model='searchval']"
                ).get_attribute("value")
            ),
        )

        self.search("")
        self.checked_snapshot(
            "Search clear restores all records",
            both,
        )

        self.block(
            "Search semantics for item name, drawing, "
            "partial text, case and whitespace: "
            "business rule not confirmed"
        )
        self.reset_filters()

    def notes_list(self):
        def find(_):
            for add in self.visible(
                "[ng-click='ViewNotes()'][title='Add Note']"
            ):
                return add.find_element(
                    By.XPATH,
                    "./ancestor::*[contains("
                    "concat(' ',normalize-space(@class),' '),"
                    "' modal-content ')][1]",
                )
            return False

        return self.wait.until(
            find,
            message="Notes list modal did not appear",
        )

    def note_form(self):
        return self.element(
            "input[ng-model='NotesObj.Subject']"
        ).find_element(
            By.XPATH,
            "./ancestor::*[contains("
            "concat(' ',normalize-space(@class),' '),"
            "' modal-content ')][1]",
        )

    def modal_scope(self, container):
        root = container()

        ancestors = root.find_elements(
            By.XPATH,
            "./ancestor::*[contains("
            "concat(' ',normalize-space(@class),' '),"
            "' modal ')][1]",
        )

        return ancestors[0] if ancestors else root

    def dismiss_note_form(self, use_x=False):
        root = self.modal_scope(self.note_form)

        if use_x:
            selectors = (
                "button.close,"
                "button[aria-label='Close'],"
                "[data-dismiss='modal'].close",
                "button[ng-click^='OpenNotes']:not(.close)",
            )
        else:
            selectors = (
                "button[ng-click^='OpenNotes']:not(.close)",
            )

        button = None

        for index, css in enumerate(selectors):
            candidates = [
                element
                for element in root.find_elements(
                    By.CSS_SELECTOR,
                    css,
                )
                if element.is_displayed()
                and element.is_enabled()
            ]

            if candidates:
                button = candidates[0]

                if use_x and index > 0:
                    self.block(
                        "Notes form X: visible header close "
                        "control unavailable; returned through "
                        "Cancel instead"
                    )
                break

        if button is None:
            candidates = [
                element
                for element in root.find_elements(
                    By.CSS_SELECTOR,
                    "button",
                )
                if element.is_displayed()
                and element.is_enabled()
                and " ".join(element.text.split()) == "Cancel"
            ]

            if candidates:
                button = candidates[0]

                if use_x:
                    self.block(
                        "Notes form X: control unavailable; "
                        "used Cancel"
                    )

        assert button is not None, (
            "No visible Notes Cancel/close control; "
            "modal retained for diagnosis"
        )

        mark = self.request_mark()

        def dismiss(_):
            if self.click_element(button):
                return True

            button.send_keys(Keys.ENTER)
            return True

        self.wait.until(
            dismiss,
            message="Could not dismiss Notes form",
        )

        self.wait_action(mark)

        self.wait.until(
            lambda _: not self.visible(
                "input[ng-model='NotesObj.Subject']"
            ),
            message=(
                "Notes form remained visible after dismissal"
            ),
        )

        self.notes_list()

    def modal_click(self, container, css=None, text=None):
        def click(_):
            elements = self.modal_scope(
                container
            ).find_elements(
                By.CSS_SELECTOR,
                css or "button",
            )

            for element in elements:
                if (
                    element.is_displayed()
                    and element.is_enabled()
                    and (
                        text is None
                        or " ".join(element.text.split()) == text
                    )
                ):
                    return self.click_element(element)

            return False

        self.wait.until(
            click,
            message=(
                "Modal control unavailable: "
                + str(css or text)
            ),
        )

    def note_rows(self):
        return [
            row
            for row in self.notes_list().find_elements(
                By.CSS_SELECTOR,
                "tr[ng-repeat='n in Notes']",
            )
            if row.is_displayed()
        ]

    def note_data(self):
        return [
            {
                key: row.find_element(
                    By.CSS_SELECTOR,
                    "[ng-bind='n." + field + "']",
                ).text
                for key, field in (
                    ("subject", "Subject"),
                    ("description", "Description"),
                    ("creator", "CreatedBy"),
                    ("status", "Status"),
                )
            }
            for row in self.note_rows()
        ]

    def open_notes(self, reference):
        assert reference in self.owned, (
            "Notes mutation requires owned item"
        )

        self.reset_filters()

        def click(_):
            row = self.find_row(reference)

            return self.click_element(
                row.find_element(
                    By.CSS_SELECTOR,
                    "a[title='View Notes']",
                )
            )

        self.wait.until(click)
        self.notes_list()

    def close_notes(self):
        self.modal_click(
            self.notes_list,
            "button.close[data-dismiss='modal']",
        )

        self.wait.until(
            lambda _: not self.visible(
                "[title='Add Note'][ng-click='ViewNotes()']"
            )
        )

        self.wait_grid()

    def find_note(self, subject):
        matches = [
            row
            for row in self.note_rows()
            if row.find_element(
                By.CSS_SELECTOR,
                "[ng-bind='n.Subject']",
            ).text == subject
        ]

        assert len(matches) == 1, (
            "Expected exactly one owned note: " + subject
        )

        return matches[0]

    def note_fill(self, model, value):
        element = self.note_form().find_element(
            By.CSS_SELECTOR,
            "[ng-model='NotesObj." + model + "']",
        )

        element.send_keys(
            Keys.CONTROL,
            "a",
            Keys.BACKSPACE,
        )
        element.send_keys(value)

        return element.get_attribute("value")

    def note_submit(self, update=False):
        mark = self.request_mark()

        self.modal_click(
            self.note_form,
            text="Update" if update else "Save",
        )

        self.wait_action(mark)

        if self.visible(".sweet-alert.visible"):
            popup = self.popup()

            assert not self.visible(
                ".sweet-alert.visible button.cancel"
            ), str(popup)

            (
                self.report / "notes_response.json"
            ).write_text(
                json.dumps(popup),
                encoding="utf-8",
            )

            self.close_popup()

        self.notes_list()

    def delete_note(self, subject, confirm):
        assert subject in self.owned_notes, (
            "Refusing to delete an unowned note"
        )

        button = self.find_note(subject).find_element(
            By.CSS_SELECTOR,
            "[title='Delete Notes']",
        )

        self.wait.until(
            lambda _: self.click_element(button)
        )

        popup = self.popup()

        expected = (
            "Are you sure you want to Delete this Notes"
        )

        self.check(
            "Notes delete / confirmation",
            expected,
            popup["message"],
        )

        assert popup["message"] == expected, str(popup)

        mark = self.request_mark()

        self.click(
            ".sweet-alert.visible button."
            + ("confirm" if confirm else "cancel")
        )

        self.wait_action(mark)

        self.wait.until(
            lambda _: not self.visible(
                ".sweet-alert.visible button.cancel"
            )
        )

        if self.visible(".sweet-alert.visible"):
            self.popup()
            self.close_popup()

        self.notes_list()

    def badge(self, reference):
        return self.row_notes(
            self.find_row(reference)
        )

    @staticmethod
    def row_notes(row):
        badges = row.find_elements(
            By.CSS_SELECTOR,
            "a[title='View Notes'] .badge",
        )

        values = [
            int(element.text.strip())
            for element in badges
            if element.is_displayed()
            and element.text.strip().isdigit()
        ]

        assert len(values) <= 1, "Ambiguous note badge"

        return values[0] if values else 0

    def verify_notes(self, reference):
        self.open_notes(reference)
        original = self.note_data()

        assert not original, (
            "New test item unexpectedly has pre-existing "
            "notes; mutation stopped"
        )

        self.owned_notes = set()

        subjects = [
            "QA Note " + reference + " A",
            "QA Note " + reference + " B",
        ]

        descriptions = [
            "Inspection observation A\nSecond line",
            "Inspection observation B",
        ]

        for use_x in (False, True):
            self.modal_click(
                self.notes_list,
                "[title='Add Note']",
            )

            self.note_fill(
                "Subject",
                "UNSAVED " + reference,
            )
            self.note_fill(
                "Description",
                "This note must not be saved",
            )

            self.dismiss_note_form(use_x=use_x)

            self.check(
                "Notes draft dismissal / no new record",
                original,
                self.note_data(),
            )

        for index, (subject, description) in enumerate(
            zip(subjects, descriptions)
        ):
            self.modal_click(
                self.notes_list,
                "[title='Add Note']",
            )

            for field, limit in (
                ("Subject", 100),
                ("Description", 1000),
            ):
                element = self.note_form().find_element(
                    By.CSS_SELECTOR,
                    "[ng-model='NotesObj." + field + "']",
                )

                self.check(
                    "Notes " + field + " / maxlength",
                    str(limit),
                    element.get_dom_attribute("maxlength"),
                )

                for length in (
                    limit - 1,
                    limit,
                    limit + 1,
                ):
                    self.check(
                        "Notes " + field + " / length " + str(length),
                        "X" * min(length, limit),
                        self.note_fill(field, "X" * length),
                    )

            self.note_fill("Subject", subject)
            self.note_fill("Description", description)

            form = self.note_form()

            date = form.find_element(
                By.CSS_SELECTOR,
                "#txtPosition",
            )

            self.check(
                "Note Created On / disabled",
                False,
                date.is_enabled(),
            )

            created = datetime.strptime(
                date.get_attribute("value"),
                "%d-%b-%Y",
            ).date()

            status = form.find_element(
                By.CSS_SELECTOR,
                "select[ng-model='NotesObj.Status']",
            )

            self.check(
                "Notes / status options",
                ["Open", "Close"],
                [
                    option.get_attribute("value")
                    for option in Select(status).options
                ],
            )

            Select(status).select_by_value(
                "Open" if index == 0 else "Close"
            )

            self.note_submit()
            self.owned_notes.add(subject)

            actual = next(
                (
                    note
                    for note in self.note_data()
                    if note["subject"] == subject
                ),
                {},
            )

            self.check(
                "Saved note / description",
                " ".join(description.split()),
                " ".join(
                    actual.get("description", "").split()
                ),
            )
            self.check(
                "Saved note / status",
                "Open" if index == 0 else "Close",
                actual.get("status"),
            )
            self.check(
                "Saved note / CreatedBy populated",
                True,
                bool(actual.get("creator")),
            )

            date_cell = self.find_note(
                subject
            ).find_element(
                By.CSS_SELECTOR,
                "span[ng-bind^='n.CreatedOn']",
            ).text.strip()

            self.check(
                "Saved note / Created On matches form",
                created.isoformat(),
                datetime.strptime(
                    date_cell,
                    "%d-%b-%y",
                ).date().isoformat(),
            )

            self.close_notes()

            self.check(
                "Notes badge after add",
                index + 1,
                self.badge(reference),
            )

            notes_baseline = self.all_rows()
            self.notes_only(True)
            self.checked_snapshot(
                "Notes-only includes owned item / add "
                + str(index + 1),
                [
                    row
                    for row in notes_baseline
                    if row["notes"] > 0
                ],
            )

            self.notes_only(False)
            self.open_notes(reference)

        for new_status in ("Close", "Open"):
            subject = subjects[0]

            self.wait.until(
                lambda _: self.click_element(
                    self.find_note(subject).find_element(
                        By.CSS_SELECTOR,
                        "[title='View']",
                    )
                )
            )

            form = self.note_form()

            for model in ("Subject", "Description"):
                element = form.find_element(
                    By.CSS_SELECTOR,
                    "[ng-model='NotesObj." + model + "']",
                )

                self.check(
                    "View note / " + model + " disabled",
                    False,
                    element.is_enabled(),
                )

                expected_value = (
                    subject
                    if model == "Subject"
                    else descriptions[0]
                )

                self.check(
                    "View note / " + model + " persisted",
                    expected_value,
                    element.get_attribute("value"),
                )

            self.check(
                "View note / Created On disabled",
                False,
                form.find_element(
                    By.CSS_SELECTOR,
                    "#txtPosition",
                ).is_enabled(),
            )

            Select(
                form.find_element(
                    By.CSS_SELECTOR,
                    "[ng-model='NotesObj.Status']",
                )
            ).select_by_value(new_status)

            self.note_submit(update=True)

            note = next(
                note
                for note in self.note_data()
                if note["subject"] == subject
            )

            self.check(
                "Note status persisted / " + new_status,
                new_status,
                note["status"],
            )
            self.check(
                "Status update / subject unchanged",
                subject,
                note["subject"],
            )
            self.check(
                "Status update / description unchanged",
                " ".join(descriptions[0].split()),
                " ".join(note["description"].split()),
            )

        self.delete_note(subjects[0], False)

        self.check(
            "Cancel note deletion / retained",
            2,
            len(self.note_rows()),
        )

        self.close_notes()

        self.check(
            "Status update / badge unchanged",
            2,
            self.badge(reference),
        )

    def _notes_baseline(self):
        self.notes_only(False)
        rows = self.all_rows()
        self.notes_only(True)
        return rows

    def remove_owned_notes(self, reference):
        self.open_notes(reference)

        for subject in sorted(self.owned_notes):
            self.delete_note(subject, True)

            self.check(
                "Deleted note absent / " + subject,
                False,
                any(
                    note["subject"] == subject
                    for note in self.note_data()
                ),
            )

            remaining = len(self.note_rows())

            self.close_notes()

            self.check(
                "Note badge after deletion / " + subject,
                remaining,
                self.badge(reference),
            )

            self.open_notes(reference)

        self.close_notes()

        self.check(
            "All own notes deleted / badge zero",
            0,
            self.badge(reference),
        )

        self.notes_only(True)

        self.check(
            "Last note deleted / item excluded from notes-only",
            0,
            sum(
                row["reference"] == reference
                for row in self.all_rows()
            ),
        )

        self.reset_filters()

    def download(self, kind):
        directory = Path(
            os.environ["DROPS_DOWNLOAD_DIR"]
        )

        before = {
            path.name: (
                path.stat().st_mtime_ns,
                path.stat().st_size,
            )
            for path in directory.iterdir()
            if path.is_file()
        }

        self.click(
            "button[ng-click*='ExportTo"
            + ("PDF" if kind == "pdf" else "Excel")
            + "()']"
        )

        previous = None
        repeats = 0

        def complete(_):
            nonlocal previous, repeats

            files = [
                path
                for path in directory.iterdir()
                if path.is_file()
                and path.suffix.lower()
                == (".pdf" if kind == "pdf" else ".xlsx")
                and before.get(path.name)
                != (
                    path.stat().st_mtime_ns,
                    path.stat().st_size,
                )
            ]

            if len(files) != 1:
                return False

            path = files[0]

            state = (
                path.name,
                path.stat().st_size,
                path.stat().st_mtime_ns,
            )

            repeats = (
                repeats + 1
                if previous == state
                else 1
            )
            previous = state

            return (
                path
                if repeats >= 3 and state[1] > 0
                else False
            )

        downloaded = self.wait.until(
            complete,
            message="Export download incomplete: " + kind,
        )
        exports = self.report / "exports"
        exports.mkdir(exist_ok=True)
        index = len(list(exports.iterdir())) + 1
        saved = exports / f"{index:02d}_{downloaded.name}"
        shutil.copy2(downloaded, saved)
        manifest_path = self.report / "download_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else []
        manifest.append({"kind": kind, "download": str(downloaded), "report_copy": str(saved)})
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return saved

    def verify_empty_exports(self):
        assert self.wait_grid()["TotalRecords"] == 0

        for kind in ("PDF", "Excel"):
            directory = Path(
                os.environ["DROPS_DOWNLOAD_DIR"]
            )
            before = set(directory.iterdir())

            self.click(
                "button[ng-click*='ExportTo"
                + kind
                + "()']"
            )

            popup = self.popup()

            self.check(
                "Empty export / " + kind + " / no-record feedback",
                True,
                bool(
                    re.search(
                        r"no\s+records?|no\s+data",
                        popup["title"] + " " + popup["message"],
                        re.I,
                    )
                ),
            )

            self.close_popup()

            self.check(
                "Empty export / " + kind + " / no download",
                before,
                set(directory.iterdir()),
            )

    def verify_exports(self, reference, expected, stage):
        self.reset_filters()
        rows = self.all_rows()

        self.phase(
            stage + " Excel",
            lambda: self.verify_excel(
                self.download("xlsx"),
                rows,
                reference,
                expected,
                stage,
            ),
        )
        self.phase(
            stage + " PDF",
            lambda: self.verify_pdf(
                self.download("pdf"),
                rows,
                expected,
                stage,
            ),
        )

        self.block(
            "Report No, header Date, header Location, "
            "Inspector/signature: independent saved "
            "Job/Rig/Inspector source selectors required"
        )
        self.block(
            "Filtered PDF/Excel comparison pending: expected "
            "records must match active grid filters across all pages"
        )
        self.block(
            "Excel Comments / PDF Comments and Corrective "
            "Action mapping, closed-note inclusion: "
            "business mapping required"
        )

    def verify_excel(
        self,
        path,
        rows,
        reference,
        expected,
        stage,
    ):
        from openpyxl import load_workbook

        workbook = load_workbook(
            path,
            data_only=True,
        )

        try:
            headers = [
                "Photo",
                "ItemType",
                "Ref No",
                "Location",
                "Fastening Method",
                "Condition",
                "Control",
                "Inspection Date",
                "Comments",
            ]

            exported = []

            for sheet in workbook:
                first = list(
                    next(
                        sheet.iter_rows(
                            min_row=1,
                            max_row=1,
                            values_only=True,
                        )
                    )
                )

                self.check(
                    stage + " Excel / headings / " + sheet.title,
                    headers,
                    first[:9],
                )

                for number, row in enumerate(
                    sheet.iter_rows(
                        min_row=2,
                        values_only=True,
                    ),
                    2,
                ):
                    if len(row) >= 9 and row[2] is not None:
                        exported.append(
                            (sheet, number, row)
                        )

            self.check(
                stage + " Excel / total records",
                len(rows),
                len(exported),
            )

            def clean(value):
                return " ".join(str(value or "").split())

            actual = Counter(
                (
                    clean(row[2]),
                    clean(row[1]),
                    clean(row[3]).rstrip(" -"),
                    clean(row[5]),
                    clean(row[6]),
                )
                for _, _, row in exported
            )

            grid = Counter(
                (
                    row["reference"],
                    row["item_type"],
                    row["cells"][3].rstrip(" -"),
                    row["cells"][4],
                    row["cells"][5],
                )
                for row in rows
            )

            self.check(
                stage + " Excel / all grid values",
                grid,
                actual,
            )

            own = [
                item
                for item in exported
                if clean(item[2][2]) == reference
            ]

            self.check(
                stage + " Excel / own reference exactly once",
                1,
                len(own),
            )

            if len(own) != 1:
                return

            sheet, number, row = own[0]

            for key in ("primary", "secondary"):
                self.check(
                    stage + " Excel / " + key,
                    True,
                    clean(expected[key]) in clean(row[4]),
                )

            grid_own = next(
                row
                for row in rows
                if row["reference"] == reference
            )

            from pages.item_inventory_page import happy

            self.check(
                stage + " Excel / Inspection Date",
                happy.normalized_date(
                    grid_own["cells"][6]
                ),
                happy.normalized_date(row[7]),
            )

            images = [
                image
                for image in sheet._images
                if getattr(image.anchor, "_from", None)
                is not None
                and image.anchor._from.row == number - 1
                and image.anchor._from.col == 0
            ]

            self.check(
                stage + " Excel / own photo object anchored to row",
                expected["photos"] > 0,
                bool(images),
            )

            if expected["photos"] > 0 and images:
                assert getattr(
                    self,
                    "test_photo",
                    None,
                ), "Original test photo path unavailable"

                errors = [
                    self.photo_difference(
                        image._data(),
                        self.test_photo,
                    )
                    for image in images
                ]

                self.check(
                    stage
                    + " Excel / own photo matches uploaded rig photo",
                    True,
                    min(errors) <= 15.0,
                )

                (
                    self.report
                    / f"{stage}_excel_photo_comparison.json"
                ).write_text(
                    json.dumps(
                        {
                            "reference": reference,
                            "mean_RGB_difference": errors,
                            "allowed_mean_difference": 15.0,
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )

            self.block(
                "Excel fields absent from supplied template "
                "(Safety, Serial, Standard, units, access "
                "checkboxes): persistence checked in Edit form; "
                "export inclusion needs requirement"
            )

        finally:
            workbook.close()

    def verify_pdf(self, path, rows, expected, stage):
        import pymupdf

        from pages.item_inventory_page import happy

        def clean(value):
            return " ".join(str(value).split())

        with pymupdf.open(path) as document:
            text = "\n".join(
                page.get_text()
                for page in document
            )

            (
                self.report / f"{stage}_pdf_text.txt"
            ).write_text(
                text,
                encoding="utf-8",
            )

            document[0].get_pixmap(
                matrix=pymupdf.Matrix(1.5, 1.5)
            ).save(
                str(
                    self.report
                    / f"{stage}_pdf_first_page.png"
                )
            )

            headers_present = all(
                clean(value) in clean(text)
                for value in (
                    happy.CLIENT,
                    happy.RIG,
                    happy.JOB,
                )
            )

            blank_template = (
                not headers_present
                and clean(expected["primary"])
                not in clean(text)
            )

            if blank_template:
                self.check(
                    stage
                    + " PDF / populated report content "
                    "(blank template exported)",
                    True,
                    False,
                )

                self.block(
                    stage
                    + " PDF field checks: downloaded PDF "
                    "has no expected Client/Rig/Job or "
                    "owned-item data; inspect saved "
                    "PDF/text/screenshot and reproduce "
                    "export manually"
                )
                return

            self.check(
                stage + " PDF / item entry count",
                len(rows),
                len(
                    re.findall(
                        r"Primary\s+Retention\s*:",
                        text,
                    )
                ),
            )

            for label, value in (
                ("Client", happy.CLIENT),
                ("Rig", happy.RIG),
                ("Job", happy.JOB),
            ):
                self.check(
                    stage + " PDF / " + label,
                    True,
                    clean(value) in clean(text),
                )

            matches = []

            for page in document:
                anchors = page.search_for(
                    "Primary Retention:"
                )

                for index, anchor in enumerate(anchors):
                    bottom = (
                        anchors[index + 1].y0 - 2
                        if index + 1 < len(anchors)
                        else page.rect.height
                    )

                    rectangle = pymupdf.Rect(
                        0,
                        anchor.y0 - 4,
                        page.rect.width,
                        bottom,
                    )

                    content = clean(
                        page.get_text(clip=rectangle)
                    )

                    if clean(
                        expected["primary"]
                    ) in content:
                        matches.append(
                            (page, rectangle, content)
                        )

            self.check(
                stage + " PDF / unique owned item block",
                1,
                len(matches),
            )

            if len(matches) != 1:
                return

            page, rectangle, content = matches[0]

            for key in (
                "item_type",
                "primary",
                "secondary",
                "safety",
                "control",
            ):
                self.check(
                    stage + " PDF / " + key,
                    True,
                    clean(expected[key]) in content,
                )

            page_text = clean(page.get_text())

            for key in ("zone", "area"):
                self.check(
                    stage + " PDF / " + key + " heading",
                    True,
                    clean(expected[key]) in page_text,
                )

            def compact(value):
                return re.sub(r"\s+", "", str(value))

            self.check(
                stage + " PDF / Level",
                True,
                compact(expected["level"])
                in compact(content),
            )

            for key in ("height", "weight"):
                self.check(
                    stage + " PDF / " + key,
                    True,
                    bool(
                        re.search(
                            key
                            + r"\s*:\s*"
                            + re.escape(expected[key])
                            + r"(?![\d.])",
                            content,
                            re.I,
                        )
                    ),
                )

            image_boxes = [
                info
                for info in page.get_image_info()
                if pymupdf.Rect(
                    info["bbox"]
                ).intersects(rectangle)
                and info["bbox"][0]
                < page.rect.width * 0.25
            ]

            self.check(
                stage + " PDF / owned row has photograph",
                expected["photos"] > 0,
                bool(image_boxes),
            )

            if expected["photos"] > 0 and image_boxes:
                images = []

                for image in page.get_images(full=True):
                    xref = image[0]
                    boxes = page.get_image_rects(xref)

                    if any(
                        box.intersects(rectangle)
                        and box.x0 < page.rect.width * 0.25
                        for box in boxes
                    ):
                        images.append(
                            document.extract_image(xref)["image"]
                        )

                if images:
                    errors = [
                        self.photo_difference(
                            data,
                            self.test_photo,
                        )
                        for data in images
                    ]

                    self.check(
                        stage
                        + " PDF / photo matches uploaded rig photo",
                        True,
                        min(errors) <= 15.0,
                    )
                else:
                    self.block(
                        stage
                        + " PDF photo identity: embedded "
                        "image could not be extracted; "
                        "presence only was checked"
                    )

            page.get_pixmap(
                matrix=pymupdf.Matrix(1.5, 1.5)
            ).save(
                str(
                    self.report
                    / f"{stage}_pdf_page.png"
                )
            )

            self.block(
                "PDF Condition tick position, "
                "Acceptable/Need Attention rendering "
                "and full visual layout require "
                "dedicated checks; PDF text alone "
                "is insufficient"
            )

    @staticmethod
    def photo_difference(data, source):
        from io import BytesIO

        from PIL import (
            Image,
            ImageChops,
            ImageOps,
            ImageStat,
        )

        with (
            Image.open(source) as original,
            Image.open(BytesIO(data)) as exported,
        ):
            first = ImageOps.exif_transpose(
                original
            ).convert("RGB").resize((96, 96))

            second = ImageOps.exif_transpose(
                exported
            ).convert("RGB").resize((96, 96))

            difference = ImageChops.difference(
                first,
                second,
            )

            return (
                sum(
                    ImageStat.Stat(difference).mean
                )
                / 3
            )