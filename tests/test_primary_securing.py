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
from pages.primary_securing_page import PrimarySecuringPage


class PrimaryChecks:
    def __init__(self, driver):
        self.driver = driver
        self.rows = []
        self.saved = False

        self.folder = (
            Path("reports")
            / f"primary_securing_checks_{uuid4().hex[:12]}"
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
            "\nCollected Primary Securing checks: "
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
                "Primary Securing verification failures:\n"
                + "\n".join(
                    f"- {row['check']}: "
                    f"expected={row['expected']!r}; "
                    f"actual={row['actual']!r}"
                    for row in failures
                ),
                pytrace=False,
            )


@pytest.fixture
def primary_checks(driver):
    checks = PrimaryChecks(driver)
    yield checks

    # Save evidence only; do not raise failures from teardown.
    if not checks.saved:
        checks.save_report()


def verify_reopened(page, checks, name, prompts, label):
    page.edit(name)

    checks.check(
        label,
        page.form_details,
        {
            "name": name,
            "prompts": sorted(prompts),
        },
    )


def test_primary_securing_lifecycle(driver, primary_checks):
    checks = primary_checks
    page = PrimarySecuringPage(driver)

    login = LoginPage(driver)
    login.open()
    login.login(TEST_USERNAME, TEST_PASSWORD)

    page.open()

    suffix = uuid4().hex[:12]
    name = f"Auto_Primary_{suffix}"
    edited_name = f"{name}_Edited"

    prompt_one = f"Check primary securing condition {suffix}"
    prompt_two = f"Check corrosion and loose fittings {suffix}"
    edited_prompt = f"Verify primary securing connections {suffix}"
    extra_prompt = f"Temporary inspection prompt {suffix}"

    print(f"\nPrimary Securing test record: {name}")

    # Check Add form Cancel and header Add shortcut.
    page.open_add_form()
    page.set_name(name)
    page.close_form(cancel=True)

    page.search(name)
    checks.check(
        "Cancelled Add did not create a record",
        lambda: len(page.matching_rows(name)),
        0,
    )

    page.open_add_form(header=True)

    checks.check(
        "Empty Name disables Save",
        page.save_enabled,
        False,
    )

    page.set_name("   ", verify=False)
    checks.check(
        "Whitespace Name disables Save",
        page.save_enabled,
        False,
    )

    page.set_name("P")
    checks.check(
        "Name without prompt enables Save",
        page.save_enabled,
        True,
    )

    # Name boundary checks without saving boundary data.
    for length in (250, 251):
        page.set_name("N" * length, verify=False)
        checks.check(
            f"Name input length {length} / retained value",
            page.read_name,
            "N" * 250,
        )

    page.set_name(name)

    # First prompt: required and maximum length.
    page.add_prompt()
    checks.check(
        "Empty added Prompt disables Save",
        page.save_enabled,
        False,
    )

    page.set_prompt(0, "   ", verify=False)
    checks.check(
        "Whitespace Prompt disables Save",
        page.save_enabled,
        False,
    )

    for length in (250, 251):
        page.set_prompt(0, "P" * length, verify=False)
        checks.check(
            f"Prompt input length {length} / retained value",
            lambda: page.prompt_values()[0],
            "P" * 250,
        )

    page.set_prompt(0, prompt_one)
    page.add_prompt()
    page.set_prompt(1, prompt_two)

    checks.check(
        "Valid Name and Prompts enable Save",
        page.save_enabled,
        True,
    )

    # Create exactly one test record.
    page.save()
    page.search(name)
    page.claim_created_record(name)

    checks.check(
        "Created record / exact Name",
        lambda: page.grid_details(name)["name"],
        name,
    )

    # Validate grid prompt content without assuming a separator.
    checks.check(
        "Created grid / both Prompts displayed",
        lambda: all(
            text in page.grid_details(name)["prompts"]
            for text in (prompt_one, prompt_two)
        ),
        True,
    )

    verify_reopened(
        page,
        checks,
        name,
        [prompt_one, prompt_two],
        "Created record / reopened values",
    )

    # Edit this same record.
    page.set_name(edited_name)

    first_index = page.prompt_values().index(prompt_one)
    page.set_prompt(first_index, edited_prompt)

    page.add_prompt()
    page.set_prompt(
        len(page.prompt_rows()) - 1,
        extra_prompt,
    )

    # Cancel prompt deletion.
    popup = page.request_prompt_delete(extra_prompt)
    checks.check(
        "Prompt delete / exact confirmation",
        popup["message"],
        page.DELETE_MESSAGE,
    )
    assert popup["confirmation"], popup

    page.dismiss_popup(cancel=True)

    checks.check(
        "Prompt delete Cancel / row retained",
        lambda: extra_prompt in page.prompt_values(),
        True,
    )

    # Confirm prompt deletion.
    popup = page.request_prompt_delete(extra_prompt)
    assert popup["confirmation"], popup

    result = page.confirm_delete()
    print(f"Prompt deletion result: {result['message']}")

    checks.check(
        "Confirmed Prompt deletion / row removed",
        lambda: extra_prompt in page.prompt_values(),
        False,
    )

    page.save()
    page.search(edited_name, enter=True)

    checks.check(
        "Edited record / grid Name",
        lambda: page.grid_details(edited_name)["name"],
        edited_name,
    )

    verify_reopened(
        page,
        checks,
        edited_name,
        [edited_prompt, prompt_two],
        "Edited record / saved values and deleted Prompt",
    )

    # Close without saving a temporary edit.
    page.set_name(f"{edited_name}_Unsaved")
    page.close_form(cancel=False)

    page.search(edited_name)

    verify_reopened(
        page,
        checks,
        edited_name,
        [edited_prompt, prompt_two],
        "Close without Save / persisted values unchanged",
    )
    page.close_form()

    # Duplicate Add must show the supplied exact message.
    page.open_add_form()
    page.set_name(edited_name)

    result = page.submit()

    checks.check(
        "Duplicate Name / rejected",
        result["status"],
        "popup",
    )

    if result["status"] == "popup":
        checks.check(
            "Duplicate Name / exact message",
            result["message"],
            page.DUPLICATE_MESSAGE,
        )
        page.dismiss_popup()

    if page.form_visible():
        page.close_form()

    page.search(edited_name)

    checks.check(
        "Duplicate attempt / one exact matching record",
        lambda: len(page.matching_rows(edited_name)),
        1,
    )

    verify_reopened(
        page,
        checks,
        edited_name,
        [edited_prompt, prompt_two],
        "Duplicate attempt / existing data preserved",
    )
    page.close_form()

    # Search, no-match and Clear checks.
    page.search(f"NoMatch_{suffix}", enter=True)
    checks.check(
        "Nonmatching Search / no visible records",
        lambda: len(page.visible_elements(page.ROWS)),
        0,
    )

    page.clear_search()
    checks.check(
        "Clear Search / input empty",
        lambda: page.visible_field(
            page.SEARCH
        ).get_property("value"),
        "",
    )

    page.search(edited_name)
    page.wait_for_row(edited_name)

    # Grid deletion Cancel.
    popup = page.request_record_delete(edited_name)
    checks.check(
        "Grid delete / exact confirmation",
        popup["message"],
        page.DELETE_MESSAGE,
    )
    assert popup["confirmation"], popup

    page.dismiss_popup(cancel=True)

    checks.check(
        "Grid delete Cancel / record retained",
        lambda: len(page.matching_rows(edited_name)),
        1,
    )

    # Grid deletion Confirm.
    popup = page.request_record_delete(edited_name)
    assert popup["confirmation"], popup

    result = page.confirm_delete()
    print(f"Record deletion result: {result['message']}")

    page.search(edited_name)
    page.wait_absent(edited_name)

    checks.check(
        "Confirmed grid deletion / record absent",
        lambda: len(page.matching_rows(edited_name)),
        0,
    )

    # Verify deletion after reopening the section.
    page.open()
    page.search(edited_name)

    checks.check(
        "Deleted record absent after reopening",
        lambda: len(page.matching_rows(edited_name)),
        0,
    )

    print(
        "\nPrimary Securing lifecycle completed: "
        "Add → Edit → Duplicate rejection → Delete."
    )

    checks.finish()