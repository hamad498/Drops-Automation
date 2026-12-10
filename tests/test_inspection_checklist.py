import os
import traceback
from collections import Counter
from uuid import uuid4

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from pages.inspection_checklist_page import (
    InspectionChecklistPage,
    clean,
    happy,
)


def test_inspection_checklist(driver):
    page = InspectionChecklistPage(driver)
    subject = "QA Checklist " + uuid4().hex[:12]
    description = "Checklist observation created by automation."

    original_notes = None
    note_armed = False
    baseline = None

    try:
        login = happy.LoginPage(driver)
        login.open()
        login.login(
            os.environ["TEST_USERNAME"],
            os.environ["TEST_PASSWORD"],
        )

        page.open_checklist()
        page.reset_filters()

        baseline = page.checked_snapshot("Initial Checklist")

        assert baseline, (
            "Checklist has no existing item to test"
        )

        counts = Counter(
            row["reference"] for row in baseline
        )

        requested = os.environ.get("CHECKLIST_REFERENCE")

        candidates = [
            row
            for row in baseline
            if row["reference"]
            and counts[row["reference"]] == 1
            and (
                not requested
                or row["reference"] == requested
            )
        ]

        assert candidates, (
            "No uniquely identifiable existing Checklist item"
        )

        target = candidates[0]
        page.target_reference = target["reference"]
        page.target_id = target["id"]

        print(
            "[CHECKLIST] Selected existing item:",
            page.target_reference,
            "ID:",
            page.target_id,
            flush=True,
        )

        page.open_notes(page.target_reference)
        original_notes = page.note_data()

        assert not any(
            note["subject"] == subject
            for note in original_notes
        )

        page.check(
            "Existing Notes / badge vs modal count",
            target["notes"],
            len(original_notes),
        )

        page.modal_click(
            page.notes_list,
            "[title='Add Note']",
        )

        page.note_fill("Subject", subject)
        page.note_fill("Description", description)

        page.check(
            "New note / date disabled",
            False,
            page.note_form().find_element(
                By.CSS_SELECTOR,
                "#txtPosition",
            ).is_enabled(),
        )

        Select(
            page.note_form().find_element(
                By.CSS_SELECTOR,
                "select[ng-model='NotesObj.Status']",
            )
        ).select_by_value("Open")

        page.owned_notes.add(subject)
        note_armed = True
        page.note_submit()

        actual = next(
            note
            for note in page.note_data()
            if note["subject"] == subject
        )

        page.check(
            "Added note / description",
            description,
            actual["description"],
        )

        page.check(
            "Added note / status",
            "Open",
            actual["status"],
        )

        page.check(
            "Added note / creator populated",
            True,
            bool(actual["creator"]),
        )

        page.close_notes()

        page.check(
            "Added note / badge increased",
            target["notes"] + 1,
            page.badge(page.target_reference),
        )

        page.open_notes(page.target_reference)

        page.wait.until(
            lambda _: page.click_element(
                page.find_note(subject).find_element(
                    By.CSS_SELECTOR,
                    "[title='View']",
                )
            )
        )

        for model, value in (
            ("Subject", subject),
            ("Description", description),
        ):
            field = page.note_form().find_element(
                By.CSS_SELECTOR,
                "[ng-model='NotesObj." + model + "']",
            )

            page.check(
                "View note / " + model + " disabled",
                False,
                field.is_enabled(),
            )

            page.check(
                "View note / " + model + " persisted",
                value,
                field.get_attribute("value"),
            )

        page.check(
            "View note / date disabled",
            False,
            page.note_form().find_element(
                By.CSS_SELECTOR,
                "#txtPosition",
            ).is_enabled(),
        )

        Select(
            page.note_form().find_element(
                By.CSS_SELECTOR,
                "select[ng-model='NotesObj.Status']",
            )
        ).select_by_value("Close")

        page.note_submit(update=True)

        updated = next(
            note
            for note in page.note_data()
            if note["subject"] == subject
        )

        page.check(
            "Note status / Close persisted",
            "Close",
            updated["status"],
        )

        page.check(
            "Status change / description preserved",
            description,
            updated["description"],
        )

        page.delete_note(subject, False)

        page.check(
            "Cancel delete / own note retained",
            1,
            sum(
                note["subject"] == subject
                for note in page.note_data()
            ),
        )

        page.close_notes()
        page.reset_filters()

        with_note = page.checked_snapshot("After own note")

        for zone in page.grid_options("zone"):
            page.grid_select("zone", zone["value"])

            expected = [
                row
                for row in with_note
                if clean(row["location"]).startswith(
                    zone["label"] + " - "
                )
            ]

            page.checked_snapshot(
                "Zone / " + zone["label"],
                expected,
            )

        page.reset_filters()
        page.notes_only(True)

        page.checked_snapshot(
            "Notes-only filter",
            [
                row
                for row in with_note
                if row["notes"] > 0
            ],
        )

        page.reset_filters()

        page.check(
            "Search maxlength",
            "250",
            page.element(
                page.SEARCH
            ).get_dom_attribute("maxlength"),
        )

        for enter in (False, True):
            page.search(
                page.target_reference,
                enter=enter,
            )

            found = page.checked_snapshot(
                "Search / "
                + ("Enter" if enter else "button")
            )

            page.check(
                "Search includes selected existing item",
                True,
                any(
                    row["id"] == page.target_id
                    for row in found
                ),
            )

            page.check(
                "Search returns only existing baseline IDs",
                True,
                {
                    row["id"] for row in found
                }.issubset({
                    row["id"] for row in with_note
                }),
            )

        page.search(
            "NO_MATCH_" + uuid4().hex,
            enter=True,
        )

        page.checked_snapshot("Search / no result", [])
        page.reset_filters()

        rows = page.checked_snapshot(
            "Before exports",
            with_note,
        )

        page.phase(
            "Checklist PDF",
            lambda: page.verify_pdf(
                page.download("pdf"),
                rows,
            ),
        )

        page.phase(
            "Checklist Excel",
            lambda: page.verify_excel(
                page.download("xlsx"),
                rows,
            ),
        )

        page.block(
            "Notes text has no dedicated column in supplied "
            "PDF/Excel; notes content export mapping requires "
            "confirmation. Notes filtering and modal "
            "persistence are tested."
        )

    except Exception as error:
        detail = traceback.format_exc()

        (
            page.report / "execution_error.txt"
        ).write_text(
            detail,
            encoding="utf-8",
        )

        page.capture_error(
            "checklist",
            error,
            detail,
        )

        page.check(
            "Checklist lifecycle completed",
            True,
            False,
        )

    finally:
        if note_armed and original_notes is not None:
            try:
                if page.visible(
                    "input[ng-model='NotesObj.Subject']"
                ):
                    page.dismiss_note_form()

                if page.visible(
                    "[title='Add Note'][ng-click='ViewNotes()']"
                ):
                    page.close_notes()

                page.cleanup_note(
                    subject,
                    original_notes,
                )

                final = page.checked_snapshot(
                    "Final Checklist",
                    baseline,
                )

                page.check(
                    "Existing item preserved",
                    True,
                    any(
                        row["id"] == page.target_id
                        for row in final
                    ),
                )

            except Exception as error:
                detail = traceback.format_exc()

                page.capture_error(
                    "checklist_cleanup",
                    error,
                    detail,
                )

                page.check(
                    "Own note cleanup completed",
                    True,
                    False,
                )

                print(
                    "Own note retained for investigation:",
                    subject,
                )

        page.save_report()

    page.finish()