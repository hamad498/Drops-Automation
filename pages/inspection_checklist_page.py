import json
import os
import re
from collections import Counter
from pathlib import Path
from uuid import uuid4

from selenium.common.exceptions import (
    NoSuchWindowException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select, WebDriverWait

from pages.item_inventory_page import ItemInventoryPage, happy


def clean(value):
    return " ".join(("" if value is None else str(value)).split())


def compact(value):
    return re.sub(r"\s+", "", "" if value is None else str(value))


class InspectionChecklistPage(ItemInventoryPage):
    MENU = (
        "a[ng-click=\"LoadInspectionSurveyGrid("
        "'','Inspection Items Checklist')\"]"
    )
    ZONE = "select[ng-model='SurveyFormControls.ZoneId']"
    SEARCH = "input[ng-model='SurveyFormControls.GenericSearch']"
    ROWS = "tr[ng-repeat='item in InspectionSurveyList']"
    FILTERS = {"zone": ZONE}

    def __init__(self, driver):
        super().__init__(driver)
        self._inventory_navigation = False
        self.target_reference = None
        self.target_id = None
        self._photo_cache = {}

    def add(self):
        raise AssertionError("Checklist does not add items")

    def edit(self, reference):
        raise AssertionError(
            "Checklist test does not edit existing items"
        )

    def delete(self, reference, confirm):
        raise AssertionError(
            "Checklist test never deletes existing items"
        )

    def open_checklist(self):
        client_css = "#txtClient"
        rig_css = "#txtRig"
        view_css = (
            "button[ng-click="
            "'RedirectToAdminOrClient(ClientId,RigId)']"
        )
        wait = WebDriverWait(
            self.driver, 120, poll_frequency=0.5
        )

        def form_visible():
            return (
                self.visible(client_css)
                and self.visible(rig_css)
            )

        def expected_rig_visible():
            if not self.visible(self.MENU):
                return False

            body = self.driver.find_element(
                By.TAG_NAME, "body"
            ).text

            return (
                happy.CLIENT in body
                and happy.RIG in body
            )

        def landing(_):
            if form_visible():
                return "form"

            if expected_rig_visible():
                return "rig"

            if self.visible("a[ng-click='Dashboard()']"):
                return "dashboard"

            return False

        try:
            state = wait.until(
                landing,
                message=(
                    "Login did not reach Client/Rig selection"
                ),
            )

            if state == "dashboard":
                self.click("a[ng-click='Dashboard()']")
                wait.until(
                    lambda _: form_visible(),
                    message="Client/Rig form did not appear",
                )
                state = "form"

            if state == "form":
                mark = self.request_mark()
                self.choose(client_css, happy.CLIENT)
                self.wait_action(mark)

                mark = self.request_mark()
                self.choose(rig_css, happy.RIG)
                self.wait_action(mark)

                assert clean(
                    Select(
                        self.element(client_css)
                    ).first_selected_option.text
                ) == happy.CLIENT

                assert clean(
                    Select(
                        self.element(rig_css)
                    ).first_selected_option.text
                ) == happy.RIG

                wait.until(
                    lambda _: not self.visible(
                        ".splash-loading"
                    ),
                    message=(
                        "Dashboard loading overlay "
                        "remained visible"
                    ),
                )

                original = (
                    self.driver.current_window_handle
                )
                before = set(
                    self.driver.window_handles
                )

                self.click(view_css)

                # The rig opens in a new tab. Switch to it once and wait
                # there (switching every poll made the tabs flicker and
                # crashed when a tab closed).
                def rig_tab(driver):
                    new = [
                        h for h in driver.window_handles
                        if h not in before
                    ]
                    return new[-1] if new else False

                try:
                    handle = WebDriverWait(
                        self.driver, 15, poll_frequency=0.5
                    ).until(rig_tab)
                except TimeoutException:
                    handle = original  # opened in the same tab

                self.driver.switch_to.window(handle)

                def rig_ready(_):
                    nonlocal handle
                    try:
                        if self.driver.current_window_handle != handle:
                            self.driver.switch_to.window(handle)
                        return expected_rig_visible()
                    except StaleElementReferenceException:
                        return False
                    except NoSuchWindowException:
                        # That tab closed: carry on in the newest open tab.
                        handles = self.driver.window_handles
                        if not handles:
                            raise
                        handle = handles[-1]
                        self.driver.switch_to.window(handle)
                        return False

                wait.until(
                    rig_ready,
                    message=(
                        "Selected Client/Rig Checklist "
                        "menu did not appear within "
                        "120 seconds"
                    ),
                )

            mark = self.request_mark()
            self.click(self.MENU)
            self.wait_action(mark)
            self.wait_grid()

            body = self.driver.find_element(
                By.TAG_NAME, "body"
            ).text

            assert happy.JOB in body, (
                "Wrong job opened; existing notes "
                "will not be modified"
            )

        except Exception as error:
            import traceback

            self.capture_error(
                "checklist_navigation",
                error,
                traceback.format_exc(),
            )
            raise

    def state(self):
        return self.driver.execute_script(
            """
            const visible = e =>
                e &&
                e.getClientRects().length &&
                getComputedStyle(e).visibility !== 'hidden';

            const zone = Array.from(
                document.querySelectorAll(arguments[0])
            ).find(visible);

            if (
                !zone ||
                Array.from(
                    document.querySelectorAll(
                        '.splash-loading'
                    )
                ).some(visible)
            ) {
                return null;
            }

            let scope = window.angular
                ? angular.element(zone).scope()
                : null;

            while (
                scope &&
                scope.TotalRecordsInspectionSurvey ===
                    undefined
            ) {
                scope = scope.$parent;
            }

            if (
                !scope ||
                !Array.isArray(
                    scope.InspectionSurveyList
                )
            ) {
                return null;
            }

            const rows = Array.from(
                document.querySelectorAll(arguments[1])
            ).filter(visible);

            const text = (row, bind) =>
                row.querySelector(
                    '[ng-bind="' + bind + '"]'
                )?.innerText.trim() || '';

            const records = rows.map(row => {
                const rowScope =
                    angular.element(row).scope();

                const badge = Array.from(
                    row.querySelectorAll(
                        "a[title='View Notes'] .badge"
                    )
                ).find(visible);

                return {
                    id: rowScope?.item?.ItemId,

                    reference: text(
                        row, 'item.ReferenceNo'
                    ),

                    drawing: text(
                        row, 'item.DrawingRefNo'
                    ),

                    description: text(
                        row, 'item.Description'
                    ),

                    height: text(
                        row, 'item.Height'
                    ),

                    height_unit: text(
                        row, 'item.HeightUnit'
                    ),

                    weight: text(
                        row, 'item.Weight'
                    ),

                    weight_unit: text(
                        row, 'item.WeightUnit'
                    ),

                    location: text(
                        row, 'item.Location'
                    ),

                    primary: text(
                        row, 'item.PrimaryRetention'
                    ),

                    secondary: text(
                        row, 'item.SecondaryRetention'
                    ),

                    safety: text(
                        row, 'item.Saftey'
                    ),

                    condition_control: text(
                        row, 'item.ConditionAndControl'
                    ),

                    inspect: Array.from(
                        row.querySelectorAll(
                            "li[ng-repeat='inspect in item.InspectionResults']"
                        )
                    )
                        .filter(visible)
                        .map(li => li.innerText.trim())
                        .join(' '),

                    excel_inspect: Array.from(
                        row.querySelectorAll(
                            "li[ng-repeat='inspect in item.InspectionResults']"
                        )
                    )
                        .filter(visible)
                        .map(li => {
                            const point =
                                angular.element(li)
                                    .scope()?.inspect;

                            const result =
                                point?.Result;

                            if (
                                result == null ||
                                String(result).trim() === ''
                            ) {
                                return '';
                            }

                            const prompt =
                                li.querySelector(
                                    "[ng-bind='inspect.Prompt']"
                                )?.innerText ||
                                point?.Prompt ||
                                '';

                            return (
                                prompt.trim() +
                                ' ' +
                                String(result).trim()
                            );
                        })
                        .filter(Boolean)
                        .join(' '),

                    photo:
                        row.querySelector(
                            'img.grid-Image'
                        )?.src || '',

                    photo_loaded:
                        !!row.querySelector(
                            'img.grid-Image'
                        )?.naturalWidth,

                    notes: badge
                        ? Number(badge.innerText.trim())
                        : 0
                };
            });

            return {
                TotalRecords: Number(
                    scope.TotalRecordsInspectionSurvey
                ),

                CurrentPage: Number(
                    scope.CurrentPageInspectionSurvey
                ),

                TotalPages: Number(
                    scope.TotalPagesInspectionSurvey
                ),

                model_rows:
                    scope.InspectionSurveyList.length,

                rows: records
            };
            """,
            self.ZONE,
            self.ROWS,
        )

    def wait_grid(self):
        if self._inventory_navigation:
            return super().wait_grid()

        last = None
        repeats = 0

        def ready(_):
            nonlocal last, repeats

            try:
                state = self.state()

                if (
                    not state
                    or len(state["rows"])
                    != state["model_rows"]
                ):
                    repeats = 0
                    return False

                if (
                    state["TotalRecords"] > 0
                    and not state["rows"]
                ):
                    return False

                if (
                    state["TotalRecords"] == 0
                    and state["rows"]
                ):
                    return False

                signature = json.dumps(
                    state, sort_keys=True
                )

                repeats = (
                    repeats + 1
                    if signature == last
                    else 1
                )

                last = signature

                return (
                    state
                    if repeats >= 3
                    else False
                )

            except StaleElementReferenceException:
                repeats = 0
                return False

        return WebDriverWait(
            self.driver,
            120,
            poll_frequency=0.5,
        ).until(
            ready,
            message=(
                "Checklist grid did not finish loading"
            ),
        )

    def turn_page(self, direction):
        before = self.wait_grid()["CurrentPage"]

        function = (
            "NextPageInspectionSurvey"
            if direction == 1
            else "PreviousPageInspectionSurvey"
        )

        mark = self.request_mark()

        self.click(
            "[ng-click^='" + function + "(']"
        )

        self.wait_action(mark)

        self.wait.until(
            lambda _: (
                self.state()
                and self.state()["CurrentPage"]
                == before + direction
            )
        )

        self.wait_grid()

    def sort_state(self):
        return self.driver.execute_script(
            """
            let scope =
                angular.element(arguments[0]).scope();

            while (
                scope &&
                !scope.SurveyFormControls
            ) {
                scope = scope.$parent;
            }

            return scope
                ? {
                    field:
                        scope.SurveyFormControls.orderBy,

                    direction:
                        scope.SurveyFormControls.sortingMethod
                }
                : null;
            """,
            self.element(self.ZONE),
        )

    def reference_order(self):
        state = self.wait_grid()

        # Pagination resets the portal sort direction
        # to ASC, so start with ReferenceNo ASC.
        if state["TotalRecords"]:
            for _ in range(2):
                order = self.sort_state()

                if (
                    order
                    and order["field"] == "ReferenceNo"
                    and order["direction"] == "ASC"
                ):
                    break

                mark = self.request_mark()

                self.click(
                    'th[ng-click*="'
                    "SearchInspectionSurvey('ReferenceNo')"
                    '"]'
                )

                self.wait_action(mark)
                state = self.wait_grid()

            order = self.sort_state()

            assert (
                order
                and order["field"] == "ReferenceNo"
                and order["direction"] == "ASC"
            ), (
                "Checklist reference sorting "
                "did not settle: " + str(order)
            )

        return self.wait_grid()

    def all_rows(self):
        state = self.reference_order()

        while state["CurrentPage"] > 1:
            self.turn_page(-1)
            state = self.wait_grid()

        records = []
        seen = set()
        pages = []

        while True:
            state = self.wait_grid()

            assert state["CurrentPage"] not in seen, (
                "Checklist pagination repeated a page"
            )

            seen.add(state["CurrentPage"])

            pages.append(
                {
                    "page": state["CurrentPage"],
                    "sort": self.sort_state(),
                    "items": [
                        {
                            "id": row["id"],
                            "reference": row["reference"],
                        }
                        for row in state["rows"]
                    ],
                }
            )

            records.extend(state["rows"])

            if (
                state["CurrentPage"]
                >= state["TotalPages"]
            ):
                break

            self.turn_page(1)

        evidence = self.report / (
            "checklist_pagination_"
            + uuid4().hex[:8]
            + ".json"
        )

        evidence.write_text(
            json.dumps(pages, indent=2),
            encoding="utf-8",
        )

        assert len(records) == state["TotalRecords"], (
            "Checklist pagination count mismatch"
        )

        ids = [row["id"] for row in records]

        duplicates = {
            str(value): count
            for value, count in Counter(ids).items()
            if count > 1
        }

        assert (
            all(value is not None for value in ids)
            and not duplicates
        ), (
            "Duplicate/missing item IDs across pages: "
            + str(duplicates)
            + "; see "
            + str(evidence)
        )

        return records

    def find_row(self, reference):
        state = self.reference_order()

        while state["CurrentPage"] > 1:
            self.turn_page(-1)
            state = self.wait_grid()

        while True:
            matches = [
                row
                for row in self.visible(self.ROWS)
                if clean(
                    row.find_element(
                        By.CSS_SELECTOR,
                        "[ng-bind='item.ReferenceNo']",
                    ).text
                ) == reference
            ]

            assert len(matches) <= 1, (
                "Ambiguous reference on Checklist page"
            )

            if matches:
                return matches[0]

            if (
                state["CurrentPage"]
                >= state["TotalPages"]
            ):
                raise AssertionError(
                    "Checklist item not found: "
                    + reference
                )

            self.turn_page(1)
            state = self.wait_grid()

    @staticmethod
    def fingerprints(rows, notes=True):
        keys = (
            "id",
            "reference",
            "drawing",
            "description",
            "height",
            "height_unit",
            "weight",
            "weight_unit",
            "location",
            "primary",
            "secondary",
            "safety",
            "condition_control",
            "inspect",
            "excel_inspect",
            "photo",
        )

        if notes:
            keys += ("notes",)

        return Counter(
            tuple(clean(row.get(key)) for key in keys)
            for row in rows
        )

    def checked_snapshot(self, name, expected=None):
        rows = self.all_rows()

        self.check(
            name + " / pagination count",
            self.wait_grid()["TotalRecords"],
            len(rows),
        )

        if expected is not None:
            self.check(
                name + " / exact records",
                self.fingerprints(expected),
                self.fingerprints(rows),
            )

        return rows

    def grid_select(self, key, value):
        assert key == "zone", (
            "Checklist only has a Zone dropdown"
        )

        element = self.element(self.ZONE)

        if element.get_attribute("value") != value:
            mark = self.request_mark()

            Select(element).select_by_value(value)

            self.wait_action(mark)

        self.wait_grid()

    def search(self, text, enter=False):
        mark = self.request_mark()

        field = self.element(self.SEARCH)

        field.send_keys(
            Keys.CONTROL,
            "a",
            Keys.BACKSPACE,
        )

        if text:
            self.element(self.SEARCH).send_keys(text)

        if enter:
            self.element(self.SEARCH).send_keys(
                Keys.ENTER
            )
        else:
            self.click(
                "button[ng-click="
                "'GetLoadInpectionSurvey()']"
            )

        self.wait_action(mark)
        self.wait_grid()

    def reset_filters(self):
        self.wait_grid()

        if self.element(
            "#CheckProfTech"
        ).is_selected():
            self.notes_only(False)

        if self.element(
            self.SEARCH
        ).get_attribute("value"):
            self.search("", enter=True)

        self.grid_select("zone", "")

    def open_notes(self, reference):
        assert (
            reference == self.target_reference
            and self.target_id is not None
        ), "Unselected Checklist item"

        self.reset_filters()
        row = self.find_row(reference)

        actual_id = self.driver.execute_script(
            """
            return angular.element(arguments[0])
                .scope().item.ItemId;
            """,
            row,
        )

        assert actual_id == self.target_id, (
            "Selected item identity changed"
        )

        self.wait.until(
            lambda _: self.click_element(
                row.find_element(
                    By.CSS_SELECTOR,
                    "a[title='View Notes']",
                )
            )
        )

        self.notes_list()

    def cleanup_note(self, subject, original):
        self.open_notes(self.target_reference)

        if any(
            note["subject"] == subject
            for note in self.note_data()
        ):
            self.delete_note(subject, True)

        def key(note):
            return (
                note["subject"],
                note["description"],
                note["creator"],
                note["status"],
            )

        self.check(
            "Cleanup / original notes preserved",
            sorted(original, key=key),
            sorted(self.note_data(), key=key),
        )

        self.close_notes()

    def close_notes(self):
        from selenium.common.exceptions import (
            ElementNotInteractableException,
        )

        mark = self.request_mark()
        activated = False

        def close(_):
            nonlocal activated

            try:
                dialogs = self.visible("#notesDialogue")

                if not dialogs:
                    return True

                assert len(dialogs) == 1, (
                    "Multiple visible Notes list dialogs"
                )

                if activated:
                    return False

                buttons = [
                    button
                    for button in dialogs[0].find_elements(
                        By.CSS_SELECTOR,
                        "button.close[aria-label='Close']",
                    )
                    if (
                        button.is_displayed()
                        and button.is_enabled()
                    )
                ]

                assert len(buttons) <= 1, (
                    "Ambiguous Notes list Close button"
                )

                if not buttons:
                    return False

                buttons[0].send_keys(Keys.ENTER)
                activated = True

                return not self.visible(
                    "#notesDialogue"
                )

            except (
                StaleElementReferenceException,
                ElementNotInteractableException,
            ):
                return False

        try:
            WebDriverWait(
                self.driver,
                30,
                poll_frequency=0.25,
            ).until(
                close,
                message=(
                    "Checklist Notes list Close button "
                    "did not dismiss the dialog"
                ),
            )

            self.wait_action(mark)
            self.wait_grid()

        except Exception as error:
            import traceback

            self.capture_error(
                "checklist_notes_close",
                error,
                traceback.format_exc(),
            )
            raise

    def download(self, kind):
        directory = Path(
            os.environ["DROPS_DOWNLOAD_DIR"]
        )

        before = {
            path.name: (
                path.stat().st_size,
                path.stat().st_mtime_ns,
            )
            for path in directory.iterdir()
            if path.is_file()
        }

        function = (
            "ExportToPDF"
            if kind == "pdf"
            else "ExportToExcel"
        )

        self.click(
            "button[ng-click="
            "'InspectionSurveyList.length != 0 ? "
            + function
            + "() : NoRecordAlert()']"
        )

        last = None
        repeats = 0

        def complete(_):
            nonlocal last, repeats

            candidates = [
                path
                for path in directory.iterdir()
                if (
                    path.is_file()
                    and path.suffix.lower()
                    == "." + kind
                    and before.get(path.name)
                    != (
                        path.stat().st_size,
                        path.stat().st_mtime_ns,
                    )
                )
            ]

            if len(candidates) != 1:
                return False

            path = candidates[0]

            state = (
                path.name,
                path.stat().st_size,
                path.stat().st_mtime_ns,
            )

            repeats = (
                repeats + 1
                if state == last
                else 1
            )
            last = state

            return (
                path
                if repeats >= 3 and state[1]
                else False
            )

        path = WebDriverWait(
            self.driver, 120
        ).until(
            complete,
            message=(
                "Checklist download incomplete: "
                + kind
            ),
        )

        import shutil

        folder = self.report / "exports"
        folder.mkdir(exist_ok=True)

        saved = folder / (
            uuid4().hex[:6] + "_" + path.name
        )

        shutil.copy2(path, saved)

        return saved

    @staticmethod
    def description(row):
        value = row["description"]

        for key in ("height", "weight"):
            try:
                present = float(row[key]) > 0
            except (TypeError, ValueError):
                present = False

            if present:
                value += (
                    ","
                    + key.title()
                    + ":"
                    + row[key]
                    + row[key + "_unit"]
                )

        return value

    @staticmethod
    def fastening(row):
        return "".join(
            label + ":" + row[key]
            for label, key in (
                ("Primary Retention", "primary"),
                ("Secondary Retention", "secondary"),
                ("Safety Securing", "safety"),
            )
        )

    def check_photo(self, label, row, data):
        import base64
        from io import BytesIO

        from PIL import (
            Image,
            ImageChops,
            ImageOps,
            ImageStat,
        )

        try:
            url = row["photo"]

            if url not in self._photo_cache:
                response = (
                    self.driver.execute_async_script(
                        """
                        const done =
                            arguments[arguments.length - 1];

                        fetch(
                            arguments[0],
                            {credentials: 'same-origin'}
                        )
                            .then(response => {
                                if (!response.ok) {
                                    throw new Error(
                                        'HTTP ' +
                                        response.status
                                    );
                                }
                                return response.blob();
                            })
                            .then(blob => {
                                const reader =
                                    new FileReader();

                                reader.onload = () =>
                                    done({
                                        data:
                                            reader.result
                                                .split(',')[1]
                                    });

                                reader.onerror = () =>
                                    done({
                                        error:
                                            'Could not read image'
                                    });

                                reader.readAsDataURL(blob);
                            })
                            .catch(error =>
                                done({
                                    error: String(error)
                                })
                            );
                        """,
                        url,
                    )
                )

                assert response.get("data"), response

                self._photo_cache[url] = (
                    base64.b64decode(response["data"])
                )

            def pixels(raw):
                with Image.open(BytesIO(raw)) as image:
                    return (
                        ImageOps.exif_transpose(image)
                        .convert("RGB")
                        .resize((64, 64))
                    )

            difference = sum(
                ImageStat.Stat(
                    ImageChops.difference(
                        pixels(self._photo_cache[url]),
                        pixels(data),
                    )
                ).mean
            ) / 3

            self.check(
                label
                + " / photo matches grid "
                "(mean RGB <= 15)",
                True,
                difference <= 15,
            )

            path = (
                self.report
                / "photo_comparisons.json"
            )

            entries = (
                json.loads(path.read_text())
                if path.exists()
                else []
            )

            entries.append(
                {
                    "check": label,
                    "reference": row["reference"],
                    "source": url,
                    "mean_rgb_difference": difference,
                    "limit": 15,
                }
            )

            path.write_text(
                json.dumps(entries, indent=2),
                encoding="utf-8",
            )

        except Exception as error:
            self.check(
                label
                + " / photo comparison completed",
                True,
                False,
            )

            (
                self.report
                / (
                    "photo_error_"
                    + uuid4().hex[:8]
                    + ".txt"
                )
            ).write_text(
                str(error),
                encoding="utf-8",
            )

    def verify_excel(self, path, rows):
        from openpyxl import load_workbook

        workbook = load_workbook(
            path, data_only=True
        )

        try:
            headers = [
                "Photo",
                "Ref No",
                "Description",
                "Location",
                "Condition",
                "FasteningMethod",
                "HowToInspect",
            ]

            exported = []
            images = {}

            for sheet in workbook:
                self.check(
                    "Excel / headers",
                    headers,
                    list(next(sheet.values)),
                )

                for image in sheet._images:
                    if hasattr(image.anchor, "_from"):
                        images[
                            (
                                sheet.title,
                                image.anchor._from.row + 1,
                            )
                        ] = image

                for index, cells in enumerate(
                    list(sheet.values)[1:],
                    start=2,
                ):
                    if any(
                        value is not None
                        for value in cells
                    ):
                        exported.append(
                            (
                                sheet.title,
                                index,
                                list(cells),
                            )
                        )

            self.check(
                "Excel / item count",
                len(rows),
                len(exported),
            )

            refs = Counter(
                clean(record[2][1])
                for record in exported
            )

            self.check(
                "Excel / reference multiset",
                Counter(
                    row["reference"]
                    for row in rows
                ),
                refs,
            )

            for row in rows:
                matches = [
                    record
                    for record in exported
                    if clean(record[2][1])
                    == row["reference"]
                ]

                if len(matches) != 1:
                    continue

                sheet_name, index, cells = matches[0]

                expected = [
                    self.description(row),
                    row["location"],
                    re.sub(
                        r"\s*-\s*\d+\s*Days?\s*$",
                        "",
                        row["condition_control"],
                    ),
                    self.fastening(row),
                    row["excel_inspect"],
                ]

                for label, wanted, got in zip(
                    (
                        "Description",
                        "Location",
                        "Condition",
                        "Fastening",
                        "HowToInspect",
                    ),
                    expected,
                    cells[2:],
                ):
                    self.check(
                        "Excel / "
                        + row["reference"]
                        + " / "
                        + label,
                        compact(wanted),
                        compact(got),
                    )

                self.check(
                    "Excel / "
                    + row["reference"]
                    + " / photo anchored",
                    True,
                    (sheet_name, index) in images,
                )

                if (sheet_name, index) in images:
                    self.check_photo(
                        "Excel / " + row["reference"],
                        row,
                        images[
                            (sheet_name, index)
                        ]._data(),
                    )

        finally:
            workbook.close()

    def verify_pdf(self, path, rows):
        import pymupdf

        exported = []

        with pymupdf.open(path) as document:
            text = "\n".join(
                page.get_text()
                for page in document
            )

            (
                self.report
                / "checklist_pdf_text.txt"
            ).write_text(
                text,
                encoding="utf-8",
            )

            document[0].get_pixmap().save(
                str(
                    self.report
                    / "checklist_pdf.png"
                )
            )

            for label, value in (
                ("Client", happy.CLIENT),
                ("Rig", happy.RIG),
                ("Job", happy.JOB),
            ):
                self.check(
                    "PDF / " + label,
                    True,
                    compact(value) in compact(text),
                )

            for page in document:
                for table in page.find_tables().tables:
                    for index, header in enumerate(
                        table.extract()
                    ):
                        if not any(
                            "Item Ref ID" in (
                                value or ""
                            )
                            for value in header
                        ):
                            continue

                        keep = [
                            column
                            for column, value in enumerate(
                                header
                            )
                            if value is not None
                        ]

                        for table_row in (
                            table.rows[index + 1:]
                        ):
                            cells = [
                                page.get_text(
                                    clip=pymupdf.Rect(
                                        table_row.cells[column]
                                    )
                                ).strip()
                                if table_row.cells[column]
                                else ""
                                for column in keep
                            ]

                            if (
                                len(cells) == 7
                                and cells[1]
                                and cells[2]
                            ):
                                photo_box = pymupdf.Rect(
                                    table_row.cells[
                                        keep[0]
                                    ]
                                )

                                found = [
                                    image
                                    for image in (
                                        page.get_image_info(
                                            xrefs=True
                                        )
                                    )
                                    if photo_box.contains(
                                        pymupdf.Rect(
                                            image["bbox"]
                                        )
                                    )
                                ]

                                data = (
                                    document.extract_image(
                                        found[0]["xref"]
                                    )["image"]
                                    if (
                                        found
                                        and found[0]["xref"]
                                    )
                                    else None
                                )

                                exported.append(
                                    (cells, data)
                                )

            self.check(
                "PDF / item count",
                len(rows),
                len(exported),
            )

            remaining = list(exported)

            for row in rows:
                reference = compact(
                    row["reference"]
                    + row["drawing"]
                )

                matches = [
                    pair
                    for pair in remaining
                    if compact(pair[0][1])
                    == reference
                ]

                self.check(
                    "PDF / "
                    + row["reference"]
                    + " / unique item",
                    1,
                    len(matches),
                )

                if len(matches) != 1:
                    continue

                pair = matches[0]
                remaining.remove(pair)

                cells, image = pair

                for label, wanted, got in zip(
                    (
                        "Description",
                        "Location",
                        "Fastening",
                        "Condition-Control",
                        "HowToInspect",
                    ),
                    (
                        self.description(row),
                        row["location"],
                        self.fastening(row),
                        row["condition_control"],
                        row["inspect"],
                    ),
                    cells[2:],
                ):
                    normal = compact

                    if label == "HowToInspect":
                        normal = lambda value: compact(
                            re.sub(
                                r"(?m)^\s*[*•]\s*",
                                "",
                                value,
                            )
                        )

                    if label == "Condition-Control":
                        normal = lambda value: (
                            compact(value).replace(
                                "-", ""
                            )
                        )

                    self.check(
                        "PDF / "
                        + row["reference"]
                        + " / "
                        + label,
                        normal(wanted),
                        normal(got),
                    )

                real_photo = (
                    row["photo"]
                    and "noimagefound"
                    not in row["photo"].lower()
                )

                if real_photo:
                    self.check(
                        "PDF / "
                        + row["reference"]
                        + " / photo present",
                        True,
                        bool(image),
                    )

                if image and real_photo:
                    self.check_photo(
                        "PDF / " + row["reference"],
                        row,
                        image,
                    )