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
from pages.secondary_securing_page import SecondarySecuringPage


class SecondaryChecks:
    def __init__(self, driver):
        self.driver = driver
        self.rows = []
        self.saved = False

        self.folder = (
            Path("reports")
            / f"secondary_securing_checks_{uuid4().hex[:12]}"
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
            "\nCollected Secondary Securing checks: "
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
                "Secondary Securing verification failures:\n"
                + "\n".join(
                    f"- {row['check']}: "
                    f"expected={row['expected']!r}; "
                    f"actual={row['actual']!r}"
                    for row in failures
                ),
                pytrace=False,
            )


@pytest.fixture
def secondary_checks(driver):
    checks = SecondaryChecks(driver)
    yield checks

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


def test_secondary_securing_lifecycle(driver, secondary_checks):
    checks = secondary_checks
    page = SecondarySecuringPage(driver)

    login = LoginPage(driver)
    login.open()
    login.login(TEST_USERNAME, TEST_PASSWORD)

    page.open()

    suffix = uuid4().hex[:12]
    name = f"Auto_Secondary_{suffix}"
    edited_name = f"{name}_Edited"

    prompt_one = f"Check secondary securing condition {suffix}"
    prompt_two = f"Check corrosion and loose fittings {suffix}"
    edited_prompt = f"Verify secondary securing connections {suffix}"
    extra_prompt = f"Temporary inspection prompt {suffix}"

    print(f"\nSecondary Securing test record: {name}")

    # Cancel Add without creating a record.
    page.open_add_form()
    page.set_name(name)
    page.close_form(cancel=True)

    page.search(name)

    checks.check(
        "Cancelled Add did not create a record",
        lambda: len(page.matching_rows(name)),
        0,
    )

    # Required Name and boundary validations.
    page.open_add_form()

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

    page.set_name("S")

    checks.check(
        "Name without Prompt enables Save",
        page.save_enabled,
        True,
    )

    for length in (250, 251):
        page.set_name("N" * length, verify=False)

        checks.check(
            f"Name input length {length} / retained value",
            page.read_name,
            "N" * 250,
        )

    page.set_name(name)

    # Required Prompt and boundary validations.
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

    # Add one uniquely named record.
    page.save()
    page.search(name)
    page.claim_created_record(name)

    checks.check(
        "Created record / exact Name",
        lambda: page.grid_details(name)["name"],
        name,
    )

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

    # Edit the same record.
    page.set_name(edited_name)

    first_index = page.prompt_values().index(prompt_one)
    page.set_prompt(first_index, edited_prompt)

    page.add_prompt()
    page.set_prompt(
        len(page.prompt_rows()) - 1,
        extra_prompt,
    )

    # Prompt deletion: Cancel.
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

    # Prompt deletion: Confirm and acknowledge result.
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

    # Close an unsaved edit.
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

    # Duplicate Name rejection.
    page.open_add_form()
    page.set_name(edited_name)
    page.submit()

    # Wait for the actual duplicate popup, including delayed responses.
    checks.check(
        "Duplicate Name / exact rejection message",
        lambda: (
            page.popup_now()["message"]
            if page.popup_now()
            else None
        ),
        page.DUPLICATE_MESSAGE,
    )

    if page.popup_now():
        page.dismiss_popup()

    if page.form_visible():
        page.close_form()

    page.search(edited_name)

    checks.check(
        "Duplicate attempt / one exact matching record",
        lambda: len(page.matching_rows(edited_name)),
        1,
    )

    # Stop if duplicate behavior leaves an ambiguous target.
    assert len(page.matching_rows(edited_name)) == 1, (
        "Multiple records match after duplicate attempt. "
        "Edit/Delete stopped."
    )

    verify_reopened(
        page,
        checks,
        edited_name,
        [edited_prompt, prompt_two],
        "Duplicate attempt / existing data preserved",
    )
    page.close_form()

    # Search using Enter and check no-match behavior.
    page.search(f"NoMatch_{suffix}", enter=True)

    checks.check(
        "Nonmatching Search / no visible records",
        lambda: len(page.visible_elements(page.ROWS)),
        0,
    )

    # Reset Search using the supplied search controls.
    page.search("")

    checks.check(
        "Reset Search / input empty",
        lambda: page.visible_field(
            page.SEARCH
        ).get_property("value"),
        "",
    )

    page.search(edited_name)
    page.wait_for_row(edited_name)

    # Grid deletion: Cancel.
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

    # Grid deletion: Confirm and acknowledge result.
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

    # Verify deletion persists after reopening.
    page.open()
    page.search(edited_name)

    checks.check(
        "Deleted record absent after reopening",
        lambda: len(page.matching_rows(edited_name)),
        0,
    )

    print(
        "\nSecondary Securing lifecycle completed: "
        "Add → Edit → Duplicate rejection → Delete."
    )

    checks.finish()