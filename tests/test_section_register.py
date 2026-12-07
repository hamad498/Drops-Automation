import csv
import json
from pathlib import Path
from uuid import uuid4

import pytest

from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.support.ui import WebDriverWait

from config.settings import (
    TEST_PASSWORD,
    TEST_USERNAME,
    TIMEOUT,
)
from pages.login_page import LoginPage
from pages.section_register_page import SectionRegisterPage


CATEGORY = "Items Inventory"


class SchemaChecks:
    def __init__(self, driver):
        self.driver = driver
        self.rows = []
        self.saved = False

        self.folder = (
            Path("reports")
            / f"section_register_checks_{uuid4().hex[:12]}"
        ).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)

    def check(self, label, reader, expected):
        actual = None
        error = ""

        def attempt(driver):
            nonlocal actual

            try:
                actual = reader() if callable(reader) else reader
                return actual == expected

            except (
                NoSuchElementException,
                StaleElementReferenceException,
            ):
                return False

        try:
            if callable(reader):
                WebDriverWait(
                    self.driver,
                    TIMEOUT,
                ).until(attempt)
                passed = True

            else:
                actual = reader
                passed = actual == expected

        except (TimeoutException, AssertionError) as exc:
            passed = False
            error = str(exc)

        screenshot = ""

        if not passed:
            target = self.folder / (
                f"failure_{len(self.rows) + 1:03d}.png"
            )

            try:
                if self.driver.save_screenshot(str(target)):
                    screenshot = str(target)

            except Exception as exc:
                error += f"\nScreenshot unavailable: {exc}"

        self.rows.append(
            {
                "check": label,
                "expected": expected,
                "actual": actual,
                "result": "PASS" if passed else "FAIL",
                "error": error,
                "screenshot": screenshot,
            }
        )
        self.saved = False

        print(
            f"[{'PASS' if passed else 'FAIL'}] {label}: "
            f"expected={expected!r}; actual={actual!r}"
        )

    def save_report(self):
        csv_path = self.folder / "field_results.csv"

        with csv_path.open(
            "w",
            newline="",
            encoding="utf-8-sig",
        ) as output:
            writer = csv.DictWriter(
                output,
                fieldnames=[
                    "check",
                    "expected",
                    "actual",
                    "result",
                    "error",
                    "screenshot",
                ],
            )
            writer.writeheader()
            writer.writerows(self.rows)

        (self.folder / "field_results.json").write_text(
            json.dumps(
                self.rows,
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        failed = sum(
            row["result"] == "FAIL"
            for row in self.rows
        )

        print(
            "\nCollected Section Register checks: "
            f"{len(self.rows) - failed} passed; "
            f"{failed} failed."
        )
        print(f"Detailed results: {csv_path}")
        self.saved = True

    def finish(self):
        self.save_report()

        failures = [
            row
            for row in self.rows
            if row["result"] == "FAIL"
        ]

        if failures:
            pytest.fail(
                "Section Register verification failures:\n"
                + "\n".join(
                    f"- {row['check']}: "
                    f"expected={row['expected']!r}; "
                    f"actual={row['actual']!r}"
                    for row in failures
                ),
                pytrace=False,
            )


@pytest.fixture
def schema_checks(driver):
    checks = SchemaChecks(driver)
    yield checks

    # Preserve evidence; do not perform automatic Save/restore.
    if not checks.saved:
        checks.save_report()


def reopen_schema(page):
    page.open()
    page.search(CATEGORY)
    page.wait_schema_row(CATEGORY)
    page.edit_schema(CATEGORY)


def test_section_register_lifecycle(driver, schema_checks):
    checks = schema_checks
    page = SectionRegisterPage(driver)

    login = LoginPage(driver)
    login.open()
    login.login(TEST_USERNAME, TEST_PASSWORD)

    page.open()
    page.search(CATEGORY)
    page.wait_schema_row(CATEGORY)

    # Capture the existing schema before any changes.
    page.edit_schema(CATEGORY)
    baseline = page.capture_baseline()

    (checks.folder / "original_schema.json").write_text(
        json.dumps(
            {
                "category": CATEGORY,
                "columns": baseline,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print(f"\nOriginal columns captured: {len(baseline)}")

    checks.check(
        "Edit / correct readonly schema Name",
        page.schema_name,
        CATEGORY,
    )

    page.cancel()

    # Reopen the existing schema through Edit.
    # The Add dropdown currently excludes Items Inventory.
    page.search(CATEGORY)
    page.wait_schema_row(CATEGORY)
    page.edit_schema(CATEGORY)

    checks.check(
        "Edit / existing schema populated",
        page.columns,
        baseline,
    )

    page.assert_originals_unchanged()

    suffix = uuid4().hex[:12]
    column_name = f"Auto_Column_{suffix}"
    edited_name = f"{column_name}_Edited"

    page.register_test_name(column_name)
    page.register_test_name(edited_name)

    aliases = [
        f"Alias_{suffix}",
        f"Alternative_{suffix}",
    ]
    edited_aliases = [
        f"Updated_{suffix}",
        f"Second_{suffix}",
    ]

    # Blank Name validation on our temporary row.
    index = page.add_column()
    result = page.submit_validation(page.BLANK_ERROR)

    checks.check(
        "Blank column Name / exact validation",
        result,
        {
            "status": "validation",
            "message": page.BLANK_ERROR,
        },
    )

    assert page.form_visible(), (
        "Blank column was unexpectedly saved. "
        "Test stopped; review original_schema.json."
    )

    # Duplicate Name validation on our temporary row.
    page.set_column_text(
        index,
        "name",
        baseline[0]["name"],
    )

    result = page.submit_validation(page.DUPLICATE_ERROR)

    checks.check(
        "Duplicate column Name / exact validation",
        result,
        {
            "status": "validation",
            "message": page.DUPLICATE_ERROR,
        },
    )

    assert page.form_visible(), (
        "Duplicate column was unexpectedly saved. "
        "Test stopped; review original_schema.json."
    )

    # Cancel adding a valid temporary column.
    page.set_column_text(index, "name", column_name)
    page.set_column_text(
        index,
        "aliases",
        ", ".join(aliases),
    )
    page.set_required(index, True)

    page.cancel()
    reopen_schema(page)

    checks.check(
        "Cancel Add / original schema unchanged",
        page.columns,
        baseline,
    )

    page.assert_originals_unchanged()

    assert len(page.columns()) == len(baseline), (
        "Cancelled temporary column unexpectedly persisted."
    )

    # Add and save our temporary column.
    index = page.add_column()
    page.set_column_text(index, "name", column_name)
    page.set_column_text(
        index,
        "aliases",
        ", ".join(aliases),
    )
    page.set_required(index, True)

    created = {
        "name": column_name,
        "aliases": aliases,
        "required": True,
    }

    checks.check(
        "New temporary column / entered values",
        lambda: page.columns()[index],
        created,
    )

    page.save_schema()
    reopen_schema(page)

    checks.check(
        "Saved column / reopened complete schema",
        page.columns,
        baseline + [created],
    )

    page.assert_originals_unchanged()

    # Cancel unsaved edits to our own column.
    index = page.find_test_column_index(column_name)
    page.set_column_text(index, "name", edited_name)
    page.set_column_text(
        index,
        "aliases",
        ", ".join(edited_aliases),
    )
    page.set_required(index, False)

    page.cancel()
    reopen_schema(page)

    checks.check(
        "Cancel Edit / saved column unchanged",
        page.columns,
        baseline + [created],
    )

    # Edit and save our own column.
    index = page.find_test_column_index(column_name)
    page.set_column_text(index, "name", edited_name)
    page.set_column_text(
        index,
        "aliases",
        ", ".join(edited_aliases),
    )
    page.set_required(index, False)

    edited = {
        "name": edited_name,
        "aliases": edited_aliases,
        "required": False,
    }

    page.save_schema()
    reopen_schema(page)

    checks.check(
        "Edited column / Name aliases and Required persisted",
        page.columns,
        baseline + [edited],
    )

    page.assert_originals_unchanged()

    # Remove our column without saving, then Cancel.
    page.remove_test_column(edited_name)

    checks.check(
        "Remove column / row disappears immediately",
        page.columns,
        baseline,
    )

    page.cancel()
    reopen_schema(page)

    checks.check(
        "Remove without Save / column retained after Cancel",
        page.columns,
        baseline + [edited],
    )

    # Permanently remove only our temporary column.
    page.remove_test_column(edited_name)
    page.save_schema()
    reopen_schema(page)

    checks.check(
        "Final schema / originals match baseline exactly",
        page.columns,
        baseline,
    )

    page.assert_originals_unchanged()

    checks.check(
        "Temporary column / absent after saved removal",
        lambda: any(
            column["name"] in page.test_names
            for column in page.columns()
        ),
        False,
    )

    page.cancel()

    # Grid Search by category.
    page.search(CATEGORY)

    checks.check(
        "Search by category / schema found",
        lambda: len(page.matching_schema_rows(CATEGORY)),
        1,
    )

    # Grid Search by an original column Name.
    page.search(baseline[0]["name"])

    checks.check(
        "Search by column / schema found",
        lambda: len(page.matching_schema_rows(CATEGORY)),
        1,
    )

    page.search(f"NoMatch_{suffix}")

    checks.check(
        "Nonmatching Search / no visible schemas",
        lambda: len(page.visible_elements(page.ROWS)),
        0,
    )

    page.search("")

    checks.check(
        "Reset Search / category visible",
        lambda: len(page.matching_schema_rows(CATEGORY)),
        1,
    )

    print(
        "\nSection Register flow completed. "
        "Temporary column removed; original schema verified."
    )

    checks.finish()