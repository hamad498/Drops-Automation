import csv
import json
import os
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    StaleElementReferenceException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select, WebDriverWait

from pages.login_page import LoginPage


CLIENT = "Test_Auto_Client_5b2150e1f717"
RIG = "Test_Auto_Rig_5b2150e1f717_Edited"
JOB = "Test_Auto_Job_5b2150e1f717"
INSPECTOR = "Test_Auto_Inspector_5b2150e1f717_Edited"
CATEGORY = "Items Inventory"

ROOT = Path(__file__).resolve().parents[1]
EXCEL_FILE = ROOT / "test_data" / "DROPS_Inspection_Report_Updated.xlsx"
TIMEOUT = int(os.getenv("TIMEOUT", "40"))

RETRY_ERRORS = (
    NoSuchElementException,
    StaleElementReferenceException,
    ElementClickInterceptedException,
)


def clean(value):
    return " ".join(
        str(value if value is not None else "").split()
    )


def normalized_date(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()

    value = clean(value)

    for fmt in (
        "%d %b %Y",
        "%d-%b-%y",
        "%d-%b-%Y",
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
        "%d/%m/%Y",
    ):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue

    return value


def read_source():
    assert EXCEL_FILE.is_file(), f"Excel file missing: {EXCEL_FILE}"
    workbook = load_workbook(EXCEL_FILE, data_only=True)

    try:
        sheet = workbook.active
        headers = None
        header_number = None

        for row in sheet.iter_rows(
            min_row=1, max_row=min(30, sheet.max_row)
        ):
            candidate = {
                clean(cell.value): cell.column
                for cell in row
                if cell.value is not None
            }

            if {
                "Item Type", "Reference No", "Condition", "Control"
            }.issubset(candidate):
                headers = candidate
                header_number = row[0].row
                break

        assert headers, "Excel header row was not found."

        image_rows = set()
        for image in getattr(sheet, "_images", []):
            marker = getattr(
                getattr(image, "anchor", None), "_from", None
            )
            if marker is not None:
                image_rows.add(marker.row + 1)

        source = {}

        for number in range(header_number + 1, sheet.max_row + 1):
            values = {
                name: sheet.cell(number, column).value
                for name, column in headers.items()
            }

            if not any(value is not None for value in values.values()):
                continue

            assert clean(values.get("Reference No")), (
                f"Excel row {number}: Reference No is empty."
            )

            source[number] = {
                "values": values,
                "photo": (
                    number in image_rows
                    or bool(values.get("Photo"))
                ),
            }

        assert source, "Excel has no data rows."

        references = [
            clean(entry["values"]["Reference No"])
            for entry in source.values()
        ]

        assert len(references) == len(set(references)), (
            "Use unique Reference No values in the Excel test file."
        )

        print(f"Excel data rows: {len(source)}")
        return source

    finally:
        workbook.close()


class ExcelImportFlow:
    IMPORT_MENU = "a[ng-click='ImportExcelView()']"
    INVENTORY_MENU = (
        "a[ng-click*='LoadInventoryGrid']"
        "[ng-click*='Items Inventory']"
    )
    PREVIEW_ROWS = (
        "tr[ng-repeat='row in PreviewSample track by row.RowNumber']"
    )

    GRID_HEADERS = {
        "photo": "photo",
        "item description": "ItemName",
        "location": "Location",
        "condition": "Condition",
        "control": "Control",
        "frequency date": "date",
    }

    def __init__(self, driver):
        self.driver = driver
        self.wait = WebDriverWait(
            driver, TIMEOUT, ignored_exceptions=RETRY_ERRORS
        )
        self.report = ROOT / "reports" / (
            f"excel_import_checks_{uuid4().hex[:12]}"
        )
        self.report.mkdir(parents=True, exist_ok=True)
        self.results = []
        self.sidebar_before_open = None

    def visible(self, css):
        return [
            element
            for element in self.driver.find_elements(
                By.CSS_SELECTOR, css
            )
            if element.is_displayed()
        ]

    def element(self, css):
        return self.wait.until(
            lambda _: next(iter(self.visible(css)), False),
            message=f"Element did not appear: {css}",
        )

    def click_element(self, element):
        self.driver.execute_script(
            "arguments[0].scrollIntoView("
            "{block:'center',inline:'nearest'});",
            element,
        )

        clear = self.driver.execute_script(
            """
            const e = arguments[0];
            const r = e.getBoundingClientRect();
            const top = document.elementFromPoint(
                r.left + r.width / 2,
                r.top + r.height / 2
            );
            return !!top && (top === e || e.contains(top));
            """,
            element,
        )

        if not clear:
            return False

        element.click()
        return True

    def click(self, css):
        def perform(_):
            for element in self.visible(css):
                if element.is_enabled() and self.click_element(element):
                    return True
            return False

        self.wait.until(
            perform, message=f"Could not click: {css}"
        )

    def choose(self, css, expected):
        def perform(_):
            for element in self.visible(css):
                if not element.is_enabled():
                    continue

                dropdown = Select(element)
                options = [
                    option
                    for option in dropdown.options
                    if clean(option.text) == expected
                ]

                if len(options) != 1:
                    continue

                dropdown.select_by_visible_text(options[0].text)

                return (
                    clean(dropdown.first_selected_option.text)
                    == expected
                )

            return False

        self.wait.until(
            perform, message=f"Option unavailable: {expected}"
        )

    def check(self, label, expected, actual):
        passed = expected == actual
        screenshot = ""

        if not passed:
            screenshot = str(
                self.report / f"failure_{len(self.results) + 1}.png"
            )
            self.driver.save_screenshot(screenshot)

        self.results.append({
            "check": label,
            "expected": expected,
            "actual": actual,
            "result": "PASS" if passed else "FAIL",
            "screenshot": screenshot,
        })

        print(
            f"[{'PASS' if passed else 'FAIL'}] {label}: "
            f"expected={expected!r}; actual={actual!r}"
        )

    def finish(self):
        failures = [
            row for row in self.results
            if row["result"] == "FAIL"
        ]

        if failures:
            pytest.fail(
                "Import verification failures:\n"
                + "\n".join(
                    f"- {row['check']}: "
                    f"expected={row['expected']!r}; "
                    f"actual={row['actual']!r}"
                    for row in failures
                ),
                pytrace=False,
            )

    def save_report(self):
        (self.report / "field_results.json").write_text(
            json.dumps(self.results, indent=2, default=str),
            encoding="utf-8",
        )

        with (self.report / "field_results.csv").open(
            "w", newline="", encoding="utf-8-sig"
        ) as file:
            writer = csv.DictWriter(
                file,
                fieldnames=[
                    "check", "expected", "actual",
                    "result", "screenshot",
                ],
            )
            writer.writeheader()
            writer.writerows(self.results)

        failed = sum(
            row["result"] == "FAIL" for row in self.results
        )
        print(
            f"\nCollected Import checks: "
            f"{len(self.results) - failed} passed; "
            f"{failed} failed."
        )
        print(
            f"Detailed results: "
            f"{self.report / 'field_results.csv'}"
        )

    def popup(self):
        popup = self.element(".sweet-alert.visible")
        return {
            "title": clean(
                popup.find_element(By.TAG_NAME, "h2").text
            ),
            "message": clean(
                popup.find_element(By.TAG_NAME, "p").text
            ),
        }

    def close_popup(self):
        self.click(".sweet-alert.visible button.confirm")
        self.wait.until(
            lambda _: not self.visible(".sweet-alert.visible"),
            message="Popup did not close.",
        )

    def open_import(self):
        if not self.visible(self.IMPORT_MENU):
            self.click("a[ng-click*='activeMenu === 5']")

        self.click(self.IMPORT_MENU)
        self.element("#excelImportFile")

    def context(self):
        for model, value in (
            ("ClientId", CLIENT),
            ("RigId", RIG),
            ("JobNo", JOB),
            ("InspectorId", INSPECTOR),
            ("SubCategoryKey", CATEGORY),
        ):
            self.choose(
                f"select[ng-model='ImportData.{model}']",
                value,
            )

    def assert_test_context(self):
        for model, expected in (
            ("ClientId", CLIENT),
            ("RigId", RIG),
            ("JobNo", JOB),
        ):
            assert expected.startswith("Test_Auto_"), (
                f"Deletion blocked for non-test record: {expected}"
            )

            actual = clean(
                Select(self.element(
                    f"select[ng-model='ImportData.{model}']"
                )).first_selected_option.text
            )

            assert actual == expected, (
                f"Deletion blocked: expected {expected!r}; "
                f"selected {actual!r}"
            )

    def delete_then_upload(self):
        self.assert_test_context()
        self.click("button[ng-click='DeleteImported()']")

        expected = {
            "title": "Delete imported inspections?",
            "message": (
                "This deletes the imported inspection items for "
                "the selected job, and their images."
            ),
        }
        actual = self.popup()
        self.check("Delete confirmation", expected, actual)

        assert actual == expected, (
            "Unexpected delete confirmation; deletion stopped."
        )

        self.assert_test_context()
        self.click(".sweet-alert.visible button.confirm")

        expected = {
            "title": "Deleted",
            "message": (
                "Imported inspections and their images were deleted."
            ),
        }
        self.wait.until(
            lambda _: self.popup() == expected,
            message="Deletion success popup did not appear.",
        )

        self.check("Delete result", expected, self.popup())
        self.close_popup()

        # Upload immediately; remain on the Import page.
        self.context()
        self.element("#excelImportFile").send_keys(
            str(EXCEL_FILE.resolve())
        )
        self.click("button[ng-click='ReadExcel()']")
        self.element("button[ng-click='BuildPreview()']")

    def mapping(self):
        rows = self.wait.until(
            lambda _: self.visible(
                "tr[ng-repeat='map in Suggestions track by $index']"
            ),
            message="Mapping rows did not load.",
        )

        mappings = {}
        for row in rows:
            name = clean(
                row.find_element(By.TAG_NAME, "strong").text
            )
            column = Select(
                row.find_element(By.TAG_NAME, "select")
            ).first_selected_option.get_attribute("value")

            mappings[name] = column
            self.check(
                f"Mapping / {name}", True, bool(column)
            )

        (self.report / "mapping.json").write_text(
            json.dumps(mappings, indent=2),
            encoding="utf-8",
        )
        return mappings

    def image_state(self, container):
        images = container.find_elements(By.TAG_NAME, "img")
        if not images:
            return "missing"

        image = images[0]
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block:'center'});",
            image,
        )

        def loaded(_):
            return self.driver.execute_script(
                """
                const image = arguments[0];
                if (!image.complete) return false;
                return {
                    state: image.naturalWidth > 0
                        ? "loaded" : "broken"
                };
                """,
                image,
            )

        return self.wait.until(
            loaded, message="Image remained loading."
        )["state"]

    def preview(self, source, mappings):
        self.click("button[ng-click='BuildPreview()']")
        self.wait.until(
            lambda _: (
                self.visible(".excel-error-dialog")
                or self.visible(self.PREVIEW_ROWS)
                or self.visible(".sweet-alert.visible")
            ),
            message="Preview did not return a response.",
        )

        if self.visible(".excel-error-dialog"):
            errors = []
            for row in self.visible(
                ".excel-error-table tbody tr"
            ):
                cells = row.find_elements(By.TAG_NAME, "td")
                if len(cells) >= 4:
                    errors.append({
                        "row": clean(cells[1].text),
                        "field": clean(cells[2].text),
                        "message": clean(cells[3].text),
                    })

            (self.report / "preview_errors.json").write_text(
                json.dumps(errors, indent=2),
                encoding="utf-8",
            )
            self.check("Valid Excel / preview errors", [], errors)

            pytest.fail(
                "Preview rejected the Excel:\n"
                + json.dumps(errors, indent=2),
                pytrace=False,
            )

        if self.visible(".sweet-alert.visible"):
            pytest.fail(
                f"Unexpected preview popup: {self.popup()}"
            )

        rows = self.visible(self.PREVIEW_ROWS)
        table = rows[0].find_element(
            By.XPATH, "./ancestor::table[1]"
        )
        headers = [
            clean(header.text)
            for header in table.find_elements(
                By.CSS_SELECTOR, "thead th"
            )
        ]

        for row in rows:
            cells = row.find_elements(By.TAG_NAME, "td")
            number = int(cells[0].text)

            assert number in source, (
                f"Unexpected preview row: {number}"
            )
            assert len(headers) == len(cells), (
                "Preview columns are misaligned."
            )

            entry = source[number]
            self.check(
                f"Preview row {number} / Status",
                "OK", clean(cells[1].text),
            )

            for heading, cell in zip(headers[2:], cells[2:]):
                if heading == "Photo":
                    if entry["photo"]:
                        self.check(
                            f"Preview row {number} / Photo",
                            "loaded", self.image_state(cell),
                        )
                    continue

                excel_header = mappings.get(heading, heading)
                assert excel_header in entry["values"], (
                    f"Excel header unavailable: {excel_header}"
                )

                expected = entry["values"][excel_header]
                actual = clean(cell.text)

                if heading == "Inspection Date":
                    expected = normalized_date(expected)
                    actual = normalized_date(actual)
                else:
                    expected = clean(expected)

                self.check(
                    f"Preview row {number} / {heading}",
                    expected, actual,
                )

        self.finish()

    def confirm_import(self):
        self.click("button[ng-click='ConfirmImport()']")

        expected = {
            "title": "Import Finished",
            "message": "Import completed successfully.",
        }
        actual = self.popup()
        self.check("Import success popup", expected, actual)

        assert actual == expected, (
            f"Import did not report success: {actual}"
        )
        self.close_popup()

    def sidebar_count(self):
        last = None
        repeats = 0

        def read(_):
            nonlocal last, repeats
            values = []

            for menu in self.visible(self.INVENTORY_MENU):
                for badge in menu.find_elements(
                    By.CSS_SELECTOR, ".mbadge"
                ):
                    value = clean(
                        badge.get_attribute("textContent")
                    ).replace(",", "")

                    if badge.is_displayed() and value.isdigit():
                        values.append(int(value))

            if not values or len(set(values)) != 1:
                last = None
                repeats = 0
                return False

            value = values[0]
            repeats = repeats + 1 if value == last else 1
            last = value

            return {"value": value} if repeats >= 3 else False

        return self.wait.until(
            read,
            message="Sidebar inventory count did not settle.",
        )["value"]

    def open_inventory(self):
        self.click("a[ng-click='Dashboard()']")
        self.choose("#txtClient", CLIENT)
        self.choose("#txtRig", RIG)

        original = self.driver.current_window_handle
        previous_handles = set(self.driver.window_handles)

        self.click(
            "button[ng-click="
            "'RedirectToAdminOrClient(ClientId,RigId)']"
        )

        def find_dashboard(_):
            handles = self.driver.window_handles
            candidates = [
                handle for handle in handles
                if handle not in previous_handles
            ] + [original]

            for handle in candidates:
                if handle not in handles:
                    continue

                self.driver.switch_to.window(handle)
                if self.visible(self.INVENTORY_MENU):
                    return True

            return False

        self.wait.until(
            find_dashboard,
            message="Rig Dashboard did not appear.",
        )

        # Capture sidebar count BEFORE opening Items Inventory.
        self.sidebar_before_open = self.sidebar_count()
        print(
            "Sidebar count before opening inventory: "
            f"{self.sidebar_before_open}"
        )

        self.click(self.INVENTORY_MENU)
        self.wait_grid()

    def grid_table(self):
        matches = []

        for table in self.visible("#wrapper table"):
            headings = [
                clean(header.text).lower()
                for header in table.find_elements(
                    By.CSS_SELECTOR, "thead th"
                )
            ]

            if (
                "item description" in headings
                and "location" in headings
                and "condition" in headings
                and any(
                    heading.startswith("item ref id")
                    for heading in headings
                )
            ):
                matches.append(table)

        if len(matches) != 1:
            raise NoSuchElementException(
                "Expected one inventory table; "
                f"found {len(matches)}"
            )

        return matches[0]

    def grid_panel(self):
        return self.grid_table().find_element(
            By.XPATH,
            "./ancestor::*[contains("
            "concat(' ',normalize-space(@class),' '),"
            "' panel-body ')][1]",
        )

    def grid_rows(self):
        return [
            row
            for row in self.grid_table().find_elements(
                By.XPATH, "./tbody/tr"
            )
            if row.is_displayed()
            and len(row.find_elements(By.XPATH, "./td")) >= 5
        ]

    def pager_groups(self):
        # Scope counts to the pagination containing NextPageItem.
        # Avoid unrelated CurrentPage/TotalRecords elsewhere in the panel.
        groups = []

        for button in self.grid_panel().find_elements(
            By.CSS_SELECTOR,
            "button[ng-click='NextPageItem()']",
        ):
            if not button.is_displayed():
                continue

            group = button.find_element(
                By.XPATH,
                "./ancestor::*["
                ".//span[@ng-bind='CurrentPage'] and "
                ".//span[@ng-bind='TotalRecords']"
                "][1]",
            )

            if not any(group == existing for existing in groups):
                groups.append(group)

        if not groups:
            raise NoSuchElementException(
                "Inventory pagination group not found."
            )

        return groups

    def pagination_snapshot(self):
        snapshots = []

        for group in self.pager_groups():
            numbers = {}

            for field in ("CurrentPage", "TotalPages", "TotalRecords"):
                values = [
                    clean(element.get_attribute("textContent"))
                    .replace(",", "")
                    for element in group.find_elements(
                        By.CSS_SELECTOR,
                        f"span[ng-bind='{field}']",
                    )
                    if element.is_displayed()
                ]

                if (
                    not values
                    or not all(value.isdigit() for value in values)
                    or len(set(values)) != 1
                ):
                    return False

                numbers[field] = int(values[0])

            snapshots.append(numbers)

        if any(item != snapshots[0] for item in snapshots):
            return False

        return snapshots[0]

    def wait_grid(self):
        last = None
        repeats = 0

        def ready(_):
            nonlocal last, repeats
            snapshot = self.pagination_snapshot()
            rows = self.grid_rows()

            # Successful import contains records.
            # Do not accept initial 0 counters before grid loading finishes.
            if (
                not snapshot
                or snapshot["TotalRecords"] <= 0
                or snapshot["CurrentPage"] < 1
                or snapshot["TotalPages"] < snapshot["CurrentPage"]
                or not rows
                or snapshot["TotalRecords"] < len(rows)
            ):
                last = None
                repeats = 0
                return False

            state = (
                snapshot["CurrentPage"],
                snapshot["TotalPages"],
                snapshot["TotalRecords"],
                tuple(
                    clean(row.get_attribute("innerText"))
                    for row in rows
                ),
            )
            repeats = repeats + 1 if state == last else 1
            last = state

            return snapshot if repeats >= 3 else False

        return self.wait.until(
            ready,
            message=(
                "Inventory rows and pagination did not finish loading. "
                "See last_screen.png and last_page.html."
            ),
        )

    def page_number(self):
        snapshot = self.pagination_snapshot()
        if not snapshot:
            raise NoSuchElementException(
                "Inventory pagination is updating."
            )
        return snapshot["CurrentPage"]

    def signature(self):
        return tuple(
            clean(row.get_attribute("innerText"))
            for row in self.grid_rows()
        )

    def pagination_buttons(self, function):
        buttons = []

        for group in self.pager_groups():
            for button in group.find_elements(
                By.CSS_SELECTOR,
                f"button[ng-click='{function}()']",
            ):
                if button.is_displayed() and not any(
                    button == existing for existing in buttons
                ):
                    buttons.append(button)

        if not buttons:
            raise NoSuchElementException(
                f"Pagination button not found: {function}"
            )
        return buttons

    def pagination_enabled(self, function):
        return any(
            button.is_enabled()
            for button in self.pagination_buttons(function)
        )

    def change_page(self, function, difference):
        before_page = self.page_number()
        before_rows = self.signature()

        def perform(_):
            for button in self.pagination_buttons(function):
                if button.is_enabled() and self.click_element(button):
                    return True
            return False

        self.wait.until(
            perform,
            message=f"Could not click pagination: {function}",
        )

        self.wait.until(
            lambda _: (
                self.page_number() == before_page + difference
                and self.signature() != before_rows
            ),
            message="Inventory page did not refresh.",
        )
        self.wait_grid()

    def read_grid_page(self, source):
        headings = [
            clean(header.text).lower()
            for header in self.grid_table().find_elements(
                By.CSS_SELECTOR, "thead th"
            )
        ]

        indexes = {}
        for index, heading in enumerate(headings):
            field = self.GRID_HEADERS.get(heading)
            if heading.startswith("item ref id"):
                field = "ReferenceNo"
            if field:
                indexes[field] = index

        required = {
            "ItemName", "ReferenceNo", "Location",
            "Condition", "Control", "date",
        }
        assert required.issubset(indexes), (
            f"Inventory headers changed: {headings}"
        )

        expected_photos = {
            (
                clean(entry["values"]["Reference No"]),
                clean(entry["values"]["Item Type"]),
            )
            for entry in source.values()
            if entry["photo"]
        }

        records = []

        for row in self.grid_rows():
            cells = row.find_elements(By.XPATH, "./td")
            if len(cells) < len(headings):
                continue

            record = {}
            for field, index in indexes.items():
                if field == "photo":
                    continue

                raw = cells[index].get_attribute("innerText") or ""
                lines = [
                    clean(line)
                    for line in raw.splitlines()
                    if clean(line)
                ]

                if field in {"ItemName", "ReferenceNo"}:
                    record[field] = lines[0] if lines else ""
                    record[f"{field}_full"] = clean(raw)
                else:
                    record[field] = clean(raw)

            record["page"] = self.page_number()
            record["photo"] = "not_checked"

            key = (
                record.get("ReferenceNo", ""),
                record.get("ItemName", ""),
            )

            if key in expected_photos:
                record["photo"] = (
                    self.image_state(cells[indexes["photo"]])
                    if "photo" in indexes else "missing"
                )

            print(
                f"Grid row: Reference={record.get('ReferenceNo')!r}; "
                f"Item={record.get('ItemName')!r}"
            )
            records.append(record)

        return records

    def inventory(self, source):
        while self.pagination_enabled("PreviousPageItem"):
            self.change_page("PreviousPageItem", -1)

        records = []
        visited = set()

        while True:
            current = self.page_number()
            assert current not in visited, (
                "Inventory pagination repeated a page."
            )
            visited.add(current)

            page_records = self.read_grid_page(source)
            print(
                f"Inventory page {current}: "
                f"{len(page_records)} records read."
            )
            records.extend(page_records)

            if not self.pagination_enabled("NextPageItem"):
                break

            self.change_page("NextPageItem", 1)

        return records

    def verify_inventory(self, source):
        snapshot = self.wait_grid()
        grid_total = snapshot["TotalRecords"]

        assert self.sidebar_before_open is not None, (
            "Sidebar count was not captured before opening inventory."
        )

        print(
            f"Sidebar before click: {self.sidebar_before_open}; "
            f"Loaded grid pagination total: {grid_total}"
        )

        # Requested comparison: sidebar before click vs loaded grid total.
        self.check(
            "Sidebar count before opening / loaded grid Total Records",
            self.sidebar_before_open,
            grid_total,
        )

        records = self.inventory(source)

        (self.report / "inventory_records.json").write_text(
            json.dumps(records, indent=2),
            encoding="utf-8",
        )

        print(
            f"Excel rows: {len(source)}; "
            f"Inventory rows read across pages: {len(records)}"
        )

        matched = 0

        for entry in source.values():
            values = entry["values"]
            reference = clean(values["Reference No"])
            item_name = clean(values["Item Type"])

            matches = [
                record for record in records
                if record.get("ReferenceNo") == reference
                and record.get("ItemName") == item_name
            ]

            self.check(
                f"{reference} / Matching record count",
                1, len(matches),
            )
            if len(matches) != 1:
                continue

            matched += 1
            actual = matches[0]

            for excel_field, grid_field in (
                ("Item Type", "ItemName"),
                ("Condition", "Condition"),
                ("Control", "Control"),
            ):
                self.check(
                    f"{reference} / {excel_field}",
                    clean(values.get(excel_field)),
                    actual[grid_field],
                )

            location = " - ".join(
                clean(values.get(field))
                for field in ("Zone", "Area", "Level")
                if clean(values.get(field))
            )

            self.check(
                f"{reference} / Location",
                location, actual["Location"],
            )
            self.check(
                f"{reference} / Inspection Date",
                normalized_date(values.get("Inspection Date")),
                normalized_date(actual["date"]),
            )

            if entry["photo"]:
                self.check(
                    f"{reference} / Saved Photo",
                    "loaded", actual["photo"],
                )

        self.check(
            "Excel records uniquely matched in inventory",
            len(source), matched,
        )


def test_excel_import_fresh_flow(driver):
    # Validate Excel before any portal deletion.
    source = read_source()
    page = ExcelImportFlow(driver)

    try:
        login = LoginPage(driver)
        login.open()
        login.login(
            os.environ["TEST_USERNAME"],
            os.environ["TEST_PASSWORD"],
        )

        page.open_import()
        page.context()
        page.delete_then_upload()

        mappings = page.mapping()
        page.preview(source, mappings)
        page.confirm_import()

        page.open_inventory()
        page.verify_inventory(source)
        page.finish()

    except Exception:
        driver.save_screenshot(
            str(page.report / "last_screen.png")
        )
        (page.report / "last_page.html").write_text(
            driver.page_source,
            encoding="utf-8",
        )
        raise

    finally:
        page.save_report()