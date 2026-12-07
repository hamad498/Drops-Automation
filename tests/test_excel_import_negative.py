import importlib.util
import json
import os
from collections import Counter
from pathlib import Path
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By


# Reuse the currently passing happy-flow file.
BASE_FILE = Path(__file__).with_name("test_excel_import.py")
spec = importlib.util.spec_from_file_location(
    "import_happy_helpers", BASE_FILE
)
happy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(happy)


class NegativeImportPage(happy.ExcelImportFlow):
    def finish(self):
        # Collect failures during scenarios; fail once at the end.
        pass

    def return_to_import(self):
        if self.admin_handle in self.driver.window_handles:
            self.driver.switch_to.window(self.admin_handle)

        self.driver.get(self.admin_url)
        self.open_import()
        self.context()

    def upload_file(self, path):
        self.return_to_import()
        self.element("#excelImportFile").send_keys(
            str(path.resolve())
        )
        self.click("button[ng-click='ReadExcel()']")

        self.wait.until(
            lambda _: (
                self.visible("button[ng-click='BuildPreview()']")
                or self.visible(".sweet-alert.visible")
                or self.visible(".excel-error-dialog")
            ),
            message="Read Excel returned no supported response.",
        )

    def actual_response(self):
        def read(_):
            if self.visible(".excel-error-dialog"):
                errors = []

                for row in self.visible(
                    ".excel-error-table tbody tr"
                ):
                    cells = row.find_elements(By.TAG_NAME, "td")
                    if len(cells) >= 4:
                        errors.append({
                            "row": happy.clean(cells[1].text),
                            "field": happy.clean(cells[2].text),
                            "message": happy.clean(cells[3].text),
                        })

                return {
                    "status": "errors",
                    "errors": errors,
                }

            if self.visible(".sweet-alert.visible"):
                return {
                    "status": "popup",
                    **self.popup(),
                }

            if self.visible(self.PREVIEW_ROWS):
                return {"status": "preview"}

            return False

        return self.wait.until(
            read,
            message="No preview or validation response appeared.",
        )

    def evidence(self, label, details):
        name = "".join(
            character if character.isalnum() else "_"
            for character in label
        )

        (self.report / f"{name}.json").write_text(
            json.dumps(details, indent=2, default=str),
            encoding="utf-8",
        )
        self.driver.save_screenshot(
            str(self.report / f"{name}.png")
        )

    def reject_file(
        self, label, path, field=None, row_number=None,
        message_part=None,
    ):
        self.upload_file(path)

        if (
            not self.visible(".sweet-alert.visible")
            and not self.visible(".excel-error-dialog")
        ):
            self.click("button[ng-click='BuildPreview()']")

        actual = self.actual_response()
        self.evidence(label, actual)

        rejected = actual["status"] in {"errors", "popup"}
        self.check(
            f"{label} / rejected",
            True,
            rejected,
        )

        if field:
            matching = [
                error
                for error in actual.get("errors", [])
                if error["field"].casefold() == field.casefold()
                and error["row"] == str(row_number)
            ]

            self.check(
                f"{label} / correct row and field",
                True,
                bool(matching),
            )

            if message_part:
                self.check(
                    f"{label} / relevant error message",
                    True,
                    any(
                        message_part.casefold()
                        in error["message"].casefold()
                        for error in matching
                    ),
                )
        else:
            explanation = actual.get("message", "") or " ".join(
                error["message"]
                for error in actual.get("errors", [])
            )
            self.check(
                f"{label} / error explanation",
                True,
                bool(explanation.strip()),
            )

        # Never click Confirm for negative files.

    def import_valid_file(self, label, path, source):
        start = len(self.results)
        self.upload_file(path)

        if (
            self.visible(".sweet-alert.visible")
            or self.visible(".excel-error-dialog")
        ):
            actual = self.actual_response()
            self.evidence(label, actual)
            raise RuntimeError(
                f"{label}: valid file was rejected: {actual}"
            )

        mappings = self.mapping()
        self.preview(source, mappings)

        if any(
            result["result"] == "FAIL"
            for result in self.results[start:]
        ):
            raise RuntimeError(
                f"{label}: preview failed; import stopped."
            )

        self.confirm_import()

    def saved_records(self, source):
        # Reload admin screen to clear transient error dialogs.
        self.return_to_import()
        self.open_inventory()
        self.verify_inventory(source)

        return json.loads(
            (self.report / "inventory_records.json").read_text(
                encoding="utf-8"
            )
        )


def fingerprint(records):
    fields = (
        "ReferenceNo",
        "ItemName",
        "Location",
        "Condition",
        "Control",
        "date",
    )
    return Counter(
        tuple(record.get(field, "") for field in fields)
        for record in records
    )


def source_from(path):
    original = happy.EXCEL_FILE

    try:
        happy.EXCEL_FILE = path
        return happy.read_source()
    finally:
        happy.EXCEL_FILE = original


def make_file(template, target, mutation):
    workbook = load_workbook(template)

    try:
        sheet = workbook.active
        headers = None
        rows = []

        for row in sheet.iter_rows(
            min_row=1,
            max_row=min(30, sheet.max_row),
        ):
            candidate = {
                happy.clean(cell.value): cell.column
                for cell in row
                if cell.value is not None
            }

            if {
                "Reference No", "Item Type", "Condition", "Control"
            }.issubset(candidate):
                headers = candidate
                rows = [
                    number
                    for number in range(
                        row[0].row + 1, sheet.max_row + 1
                    )
                    if happy.clean(
                        sheet.cell(
                            number, headers["Reference No"]
                        ).value
                    )
                ]
                break

        assert headers and rows, "Excel headers/data missing."
        mutation(sheet, headers, rows)
        workbook.save(target)

    finally:
        workbook.close()

    return target


def test_excel_import_negative_and_override(driver):
    happy.read_source()

    page = NegativeImportPage(driver)
    token = uuid4().hex[:8]
    folder = page.report / "generated_files"
    folder.mkdir()

    scenarios = []
    baseline = None
    current_source = None

    def scenario_result(label, start):
        failed = any(
            result["result"] == "FAIL"
            for result in page.results[start:]
        )
        status = "FAIL" if failed else "PASS"
        scenarios.append({
            "scenario": label,
            "status": status,
        })
        print(f"[{status}] SCENARIO: {label}")

    def verify_no_change(label):
        records = page.saved_records(current_source)
        unchanged = fingerprint(records) == fingerprint(baseline)

        page.check(
            f"{label} / saved data unchanged",
            True,
            unchanged,
        )

        if not unchanged:
            raise RuntimeError(
                "Unexpected saved-data change. "
                "Remaining dependent scenarios stopped."
            )

    try:
        # Unique references protect existing records.
        def unique_references(sheet, headers, rows):
            for index, number in enumerate(rows, 1):
                sheet.cell(
                    number,
                    headers["Reference No"],
                    f"QA{token}-{index:03d}",
                )

        baseline_file = make_file(
            happy.EXCEL_FILE,
            folder / "baseline.xlsx",
            unique_references,
        )
        current_source = source_from(baseline_file)

        assert len(current_source) >= 2, (
            "At least two Excel rows are required."
        )

        login = happy.LoginPage(driver)
        login.open()
        login.login(
            os.environ["TEST_USERNAME"],
            os.environ["TEST_PASSWORD"],
        )

        page.admin_handle = driver.current_window_handle
        page.admin_url = driver.current_url

        page.open_import()
        page.context()
        page.assert_test_context()

        # No DeleteImported call anywhere in this suite.
        start = len(page.results)
        page.import_valid_file(
            "Baseline",
            baseline_file,
            current_source,
        )
        baseline = page.saved_records(current_source)
        scenario_result("Baseline import", start)

        if any(
            result["result"] == "FAIL"
            for result in page.results
        ):
            raise RuntimeError(
                "Baseline verification failed; dependent cases stopped."
            )

        first_row = next(iter(current_source))

        invalid_cases = [
            (
                "Invalid Condition",
                "Condition",
                "INVALID_QA",
                "must be",
            ),
            (
                "Invalid Control",
                "Control",
                "Tomorrow",
                "format",
            ),
            (
                "Control above 50 characters",
                "Control",
                "X" * 51,
                "50",
            ),
            (
                "Invalid Inspection Date",
                "Inspection Date",
                "NOT_A_DATE",
                None,
            ),
            (
                "Missing required Zone",
                "Zone",
                None,
                None,
            ),
        ]

        for index, (
            label, field, value, message_part
        ) in enumerate(invalid_cases, 1):
            start = len(page.results)

            def mutation(
                sheet, headers, rows,
                field=field, value=value,
            ):
                assert field in headers, (
                    f"Excel column missing: {field}"
                )
                sheet.cell(
                    rows[0], headers[field]
                ).value = value

            path = make_file(
                baseline_file,
                folder / f"invalid_{index}.xlsx",
                mutation,
            )

            try:
                page.reject_file(
                    label,
                    path,
                    field,
                    first_row,
                    message_part,
                )
            except TimeoutException as error:
                page.check(
                    f"{label} / validation response",
                    True,
                    False,
                )
                page.evidence(
                    label, {"exception": str(error)}
                )

            # Other rows remain valid: also checks no partial import.
            verify_no_change(label)
            scenario_result(label, start)

        def missing_column(sheet, headers, rows):
            sheet.cell(
                rows[0] - 1,
                headers["Zone"],
                "Unknown_QA_Column",
            )

        def empty_data(sheet, headers, rows):
            for row in sheet.iter_rows(min_row=rows[0]):
                for cell in row:
                    cell.value = None
            sheet._images = []

        missing_file = make_file(
            baseline_file,
            folder / "missing_zone_column.xlsx",
            missing_column,
        )
        empty_file = make_file(
            baseline_file,
            folder / "empty_data.xlsx",
            empty_data,
        )

        corrupt_file = folder / "corrupt.xlsx"
        corrupt_file.write_bytes(b"QA invalid Excel content")

        wrong_file = folder / "wrong_format.txt"
        wrong_file.write_text(
            "QA wrong file format",
            encoding="utf-8",
        )

        for label, path in (
            ("Missing required Zone column", missing_file),
            ("Empty Excel data", empty_file),
            ("Corrupt Excel file", corrupt_file),
            ("Wrong file format", wrong_file),
        ):
            start = len(page.results)

            try:
                page.reject_file(label, path)
            except TimeoutException as error:
                page.check(
                    f"{label} / validation response",
                    True,
                    False,
                )
                page.evidence(
                    label, {"exception": str(error)}
                )

            verify_no_change(label)
            scenario_result(label, start)

        # Identical re-import: no additional records.
        start = len(page.results)

        page.import_valid_file(
            "Identical re-import",
            baseline_file,
            current_source,
        )
        records = page.saved_records(current_source)

        page.check(
            "Identical re-import / count unchanged",
            len(baseline),
            len(records),
        )
        page.check(
            "Identical re-import / values unchanged",
            True,
            fingerprint(records) == fingerprint(baseline),
        )

        scenario_result("Identical re-import", start)

        if fingerprint(records) != fingerprint(baseline):
            raise RuntimeError(
                "Repeat import changed baseline unexpectedly; "
                "dependent cases stopped."
            )

        # Existing Reference Nos with changed values.
        def override_values(sheet, headers, rows):
            for number in rows:
                old_condition = happy.clean(
                    sheet.cell(
                        number, headers["Condition"]
                    ).value
                )
                old_control = happy.clean(
                    sheet.cell(
                        number, headers["Control"]
                    ).value
                )

                sheet.cell(
                    number,
                    headers["Condition"],
                    "Fail" if old_condition != "Fail" else "Pass",
                )
                sheet.cell(
                    number,
                    headers["Control"],
                    "1 Day" if old_control != "1 Day" else "2 Days",
                )

        override_file = make_file(
            baseline_file,
            folder / "override.xlsx",
            override_values,
        )
        override_source = source_from(override_file)

        start = len(page.results)
        page.import_valid_file(
            "Reference No override",
            override_file,
            override_source,
        )
        records = page.saved_records(override_source)

        page.check(
            "Override / count unchanged",
            len(baseline),
            len(records),
        )

        owned_refs = {
            entry["values"]["Reference No"]
            for entry in current_source.values()
        }

        page.check(
            "Override / unrelated records unchanged",
            True,
            fingerprint([
                record for record in baseline
                if record["ReferenceNo"] not in owned_refs
            ]) == fingerprint([
                record for record in records
                if record["ReferenceNo"] not in owned_refs
            ]),
        )

        scenario_result("Reference No override", start)

        if any(
            result["result"] == "FAIL"
            for result in page.results[start:]
        ):
            raise RuntimeError(
                "Override verification failed; dependent mixed-import "
                "scenario stopped."
            )

        baseline = records
        current_source = override_source

        # Existing references update; one new reference adds one record.
        def existing_plus_new(sheet, headers, rows):
            sheet.cell(
                rows[-1],
                headers["Reference No"],
                f"QA{token}-NEW",
            )

            for number in rows[:-1]:
                old = happy.clean(
                    sheet.cell(
                        number, headers["Control"]
                    ).value
                )
                sheet.cell(
                    number,
                    headers["Control"],
                    "2 Days" if old != "2 Days" else "1 Day",
                )

        mixed_file = make_file(
            override_file,
            folder / "existing_plus_new.xlsx",
            existing_plus_new,
        )
        mixed_source = source_from(mixed_file)

        start = len(page.results)
        page.import_valid_file(
            "Existing plus new references",
            mixed_file,
            mixed_source,
        )
        records = page.saved_records(mixed_source)

        page.check(
            "Mixed import / exactly one new record",
            len(baseline) + 1,
            len(records),
        )

        mixed_refs = {
            entry["values"]["Reference No"]
            for entry in mixed_source.values()
        }

        page.check(
            "Mixed import / other records unchanged",
            True,
            fingerprint([
                record for record in baseline
                if record["ReferenceNo"] not in mixed_refs
            ]) == fingerprint([
                record for record in records
                if record["ReferenceNo"] not in mixed_refs
            ]),
        )

        scenario_result(
            "Existing plus new references", start
        )

    except Exception as error:
        page.check(
            "Suite execution / completed",
            True,
            False,
        )
        page.evidence(
            "suite_interrupted",
            {"exception": repr(error)},
        )
        scenarios.append({
            "scenario": "Remaining dependent scenarios",
            "status": "BLOCKED",
            "reason": str(error),
        })

    finally:
        (page.report / "scenario_summary.json").write_text(
            json.dumps(scenarios, indent=2),
            encoding="utf-8",
        )

        page.save_report()

        print("\nSCENARIO SUMMARY")
        for scenario in scenarios:
            print(
                f"[{scenario['status']}] "
                f"{scenario['scenario']} "
                f"{scenario.get('reason', '')}"
            )

        print(
            "\nUnique QA test records retained. "
            "No deletion was performed."
        )

    # One final failure containing the collected check failures.
    happy.ExcelImportFlow.finish(page)