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
from pages.safety_securing_page import SafetySecuringPage


class SafetyChecks:
    def __init__(self, driver):
        self.driver = driver
        self.rows = []
        self.saved = False

        self.folder = (
            Path("reports")
            / f"safety_securing_checks_{uuid4().hex[:12]}"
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
            "\nCollected Safety Securing checks: "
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
                "Safety Securing verification failures:\n"
                + "\n".join(
                    f"- {row['check']}: "
                    f"expected={row['expected']!r}; "
                    f"actual={row['actual']!r}"
                    for row in failures
                ),
                pytrace=False,
            )


@pytest.fixture
def safety_checks(driver):
    checks = SafetyChecks(driver)
    yield checks

    # Preserve evidence without raising a teardown failure.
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


def check_grid_prompts(page, checks, name, prompts, label):
    def read_grid_prompts():
        actual = page.grid_details(name)["prompts"]
        return all(prompt in actual for prompt in prompts)

    checks.check(
        label,
        read_grid_prompts,
        True,
    )


def check_duplicate_response(page, checks):
    duplicate_result = page.submit()

    print(
        "\nDuplicate Save result: "
        f"{duplicate_result!r}"
    )

    # Keep the complete observed response in the report.
    checks.check(
        "Duplicate Name / Save response",
        duplicate_result.get("status"),
        "popup",
    )

    if duplicate_result.get("status") == "popup":
        # Use the response already captured by submit().
        checks.check(
            "Duplicate Name / exact rejection message",
            duplicate_result.get("message"),
            page.DUPLICATE_MESSAGE,
        )

    else:
        # Also check whether the rejection popup appears late.
        checks.check(
            "Duplicate Name / delayed rejection message",
            page.duplicate_message_now,
            page.DUPLICATE_MESSAGE,
        )

    (checks.folder / "duplicate_save_result.json").write_text(
        json.dumps(
            duplicate_result,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    if page.popup_now():
        page.dismiss_popup()

    if page.form_visible():
        page.close_form()


def test_safety_securing_lifecycle(driver, safety_checks):
    checks = safety_checks
    page = SafetySecuringPage(driver)

    login = LoginPage(driver)
    login.open()
    login.login(TEST_USERNAME, TEST_PASSWORD)

    page.open()

    suffix = uuid4().hex[:12]

    name = f"Auto_Safety_{suffix}"
    edited_name = f"{name}_Edited"

    prompt_one = f"Check safety securing condition {suffix}"
    prompt_two = f"Check safety sling and connectors {suffix}"
    edited_prompt = f"Verify safety securing connections {suffix}"
    extra_prompt = f"Temporary safety inspection prompt {suffix}"

    print(f"\nSafety Securing test record: {name}")

    # Confirm this unique Name is not already present.
    page.search(name)

    assert not page.matching_rows(name), (
        f"Test Name already exists: {name}"
    )

    # Add form Cancel.
    page.open_add_form()
    page.set_name(name)
    page.close_form(cancel=True)

    page.search(name)

    checks.check(
        "Cancelled Add / no record created",
        lambda: len(page.matching_rows(name)),
        0,
    )

    # Add form X Close.
    page.open_add_form()
    page.set_name(name)
    page.close_form(cancel=False)

    page.search(name)

    checks.check(
        "Closed Add / no record created",
        lambda: len(page.matching_rows(name)),
        0,
    )

    # Name validations.
    page.open_add_form()

    checks.check(
        "Empty Name / Save disabled",
        page.save_enabled,
        False,
    )

    page.set_name("   ", verify=False)

    checks.check(
        "Whitespace Name / Save disabled",
        page.save_enabled,
        False,
    )

    page.set_name("S")

    checks.check(
        "One-character Name without Prompt / Save enabled",
        page.save_enabled,
        True,
    )

    for length in (250, 251):
        page.set_name("N" * length, verify=False)

        checks.check(
            f"Name length {length} / retained value",
            page.read_name,
            "N" * 250,
        )

    page.set_name(name)

    # Prompt validations.
    page.add_prompt()

    checks.check(
        "Empty added Prompt / Save disabled",
        page.save_enabled,
        False,
    )

    page.set_prompt(0, "   ", verify=False)

    checks.check(
        "Whitespace Prompt / Save disabled",
        page.save_enabled,
        False,
    )

    page.set_prompt(0, "P")

    checks.check(
        "One-character Prompt / Save enabled",
        page.save_enabled,
        True,
    )

    for length in (250, 251):
        page.set_prompt(0, "P" * length, verify=False)

        checks.check(
            f"Prompt length {length} / retained value",
            lambda: page.prompt_values()[0],
            "P" * 250,
        )

    page.set_prompt(0, prompt_one)
    page.add_prompt()

    checks.check(
        "Second empty Prompt / Save disabled",
        page.save_enabled,
        False,
    )

    page.set_prompt(1, prompt_two)

    # Name remains required when valid Prompts exist.
    page.set_name("")

    checks.check(
        "Valid Prompts with empty Name / Save disabled",
        page.save_enabled,
        False,
    )

    page.set_name(name)

    checks.check(
        "Valid Name and Prompts / Save enabled",
        page.save_enabled,
        True,
    )

    # Create one record and register its actual SSId.
    page.save()
    page.search(name)
    page.claim_created_record(name)

    checks.check(
        "Created record / one exact matching row",
        lambda: len(page.matching_rows(name)),
        1,
    )

    check_grid_prompts(
        page,
        checks,
        name,
        [prompt_one, prompt_two],
        "Created grid / both Prompts displayed",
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

    index = page.prompt_values().index(prompt_one)
    page.set_prompt(index, edited_prompt)

    page.add_prompt()
    page.set_prompt(
        len(page.prompt_rows()) - 1,
        extra_prompt,
    )

    checks.check(
        "Edit / added Prompt visible",
        lambda: extra_prompt in page.prompt_values(),
        True,
    )

    # Prompt deletion Cancel.
    popup = page.request_prompt_delete(extra_prompt)

    checks.check(
        "Prompt delete / exact confirmation",
        popup["message"],
        page.DELETE_MESSAGE,
    )
    assert popup["confirmation"], popup

    page.dismiss_popup(cancel=True)

    checks.check(
        "Prompt delete Cancel / Prompt retained",
        lambda: extra_prompt in page.prompt_values(),
        True,
    )

    # Prompt deletion Confirm.
    popup = page.request_prompt_delete(extra_prompt)
    assert popup["confirmation"], popup

    result = page.confirm_delete()
    print(f"Prompt deletion result: {result['message']}")

    checks.check(
        "Prompt delete Confirm / Prompt removed",
        lambda: extra_prompt in page.prompt_values(),
        False,
    )

    page.save()
    page.search(edited_name, enter=True)

    checks.check(
        "Edited record / one exact matching row",
        lambda: len(page.matching_rows(edited_name)),
        1,
    )

    check_grid_prompts(
        page,
        checks,
        edited_name,
        [edited_prompt, prompt_two],
        "Edited grid / current Prompts displayed",
    )

    # Verify persisted values after loading the section again.
    page.reopen_grid()
    page.search(edited_name)

    verify_reopened(
        page,
        checks,
        edited_name,
        [edited_prompt, prompt_two],
        "Edited record / persisted Name and Prompts",
    )

    # Cancel unsaved Name and Prompt edits.
    page.set_name(f"{edited_name}_Cancelled")

    index = page.prompt_values().index(edited_prompt)
    page.set_prompt(index, "Unsaved cancelled prompt")
    page.close_form(cancel=True)

    page.search(edited_name)

    verify_reopened(
        page,
        checks,
        edited_name,
        [edited_prompt, prompt_two],
        "Edit Cancel / saved data unchanged",
    )

    # X Close unsaved edits.
    page.set_name(f"{edited_name}_Closed")

    index = page.prompt_values().index(edited_prompt)
    page.set_prompt(index, "Unsaved closed prompt")
    page.close_form(cancel=False)

    page.search(edited_name)

    verify_reopened(
        page,
        checks,
        edited_name,
        [edited_prompt, prompt_two],
        "Edit X Close / saved data unchanged",
    )
    page.close_form()

    # Duplicate Name rejection with captured Save response.
    page.open_add_form()
    page.set_name(edited_name)

    check_duplicate_response(page, checks)

    page.search(edited_name)

    checks.check(
        "Duplicate attempt / one exact matching record",
        lambda: len(page.matching_rows(edited_name)),
        1,
    )

    assert len(page.matching_rows(edited_name)) == 1, (
        "Ambiguous record after duplicate attempt. "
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

    # Search through the button.
    page.search(edited_name)

    checks.check(
        "Search button / exact record found",
        page.visible_names,
        [edited_name],
    )

    # Search through Enter.
    page.search(f"NoMatch_{suffix}", enter=True)

    checks.check(
        "Nonmatching Search / no records",
        page.visible_names,
        [],
    )

    # Reset Search.
    page.search("")

    checks.check(
        "Search reset / input empty",
        lambda: page.visible_field(
            page.SEARCH
        ).get_property("value"),
        "",
    )

    page.search(edited_name, enter=True)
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
        "Grid delete Confirm / record absent",
        lambda: len(page.matching_rows(edited_name)),
        0,
    )

    # Verify deletion persists.
    page.reopen_grid()
    page.search(edited_name)

    checks.check(
        "Deleted record / absent after reopening",
        lambda: len(page.matching_rows(edited_name)),
        0,
    )

    page.search(name)

    checks.check(
        "Original Name / absent after deletion",
        lambda: len(page.matching_rows(name)),
        0,
    )

    print(
        "\nSafety Securing lifecycle completed: "
        "Add → Edit → Duplicate check → Delete."
    )

    checks.finish()