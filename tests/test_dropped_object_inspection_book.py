import os
import traceback
from collections import Counter
from datetime import date
from uuid import uuid4

from config.settings import TEST_PASSWORD, TEST_USERNAME
from pages.dropped_object_inspection_book_page import (
    DroppedObjectInspectionBookPage,
    clean,
)
from pages.login_page import LoginPage


def test_dropped_object_inspection_book(driver):
    page = DroppedObjectInspectionBookPage(driver)

    token = uuid4().hex[:10]
    subject = f"QA Book Note {token}"
    description = "Inspection Book note created by automation."
    cancel_subject = f"QA Book Cancel {token}"

    baseline = None
    original_notes = None
    note_armed = False

    try:
        # ===== 1. Login and open the section =====
        login = LoginPage(driver)
        login.open()
        login.login(TEST_USERNAME, TEST_PASSWORD)

        page.open_book()
        page.reset_filters()

        # ===== 2. Title, badge and full grid =====
        page.check("Section title", page.TITLE, page.section_title())

        baseline = page.checked_snapshot("Initial grid")
        assert baseline, "Inspection Book has no items to test"

        page.check(
            "Sidebar badge = grid total",
            page.wait_grid()["TotalRecords"],
            page.badge_count(),
        )

        # ===== 3. Pass / Fail / N/A checkboxes (first page) =====
        page.verify_book_rows("Checkboxes")

        # ===== 4. Zone filter =====
        def zone_filter():
            for zone in page.grid_options("zone"):
                page.grid_select("zone", zone["value"])
                expected = [
                    row for row in baseline
                    if clean(row["location"]).startswith(zone["label"] + " - ")
                ]
                page.checked_snapshot("Zone " + zone["label"], expected)
            page.reset_filters()

        page.phase("Zone filter", zone_filter)

        # ===== 5. Search =====
        def search():
            target = baseline[0]
            page.check(
                "Search maxlength",
                "250",
                page.element(page.SEARCH).get_dom_attribute("maxlength"),
            )
            for enter in (False, True):
                page.search(target["reference"], enter=enter)
                found = page.checked_snapshot(
                    "Search " + ("Enter" if enter else "button")
                )
                page.check(
                    "Search finds item " + target["reference"],
                    True,
                    any(row["id"] == target["id"] for row in found),
                )
            page.search("NO_MATCH_" + uuid4().hex, enter=True)
            page.checked_snapshot("Search no result", [])
            page.reset_filters()

        page.phase("Search", search)

        # ===== 6. Normal exports (all items) =====
        rows = page.checked_snapshot("Before exports", baseline)
        page.phase(
            "PDF export",
            lambda: page.verify_book_pdf(page.download("pdf"), rows),
        )
        page.phase(
            "Excel export",
            lambda: page.verify_book_excel(page.download("xlsx"), rows),
        )

        # ===== 7. Pick one existing item for Notes =====
        counts = Counter(row["reference"] for row in baseline)
        requested = os.environ.get("BOOK_REFERENCE")
        candidates = [
            row for row in baseline
            if row["reference"]
            and counts[row["reference"]] == 1
            and (not requested or row["reference"] == requested)
        ]
        assert candidates, "No uniquely identifiable item for Notes"

        # Prefer an item without notes, so the icon colour change is visible.
        target = next(
            (row for row in candidates if row["notes"] == 0),
            candidates[0],
        )
        page.target_reference = target["reference"]
        page.target_id = target["id"]
        print("[BOOK] Notes item:", target["reference"], target["id"])

        # ===== 8. Notes list =====
        page.open_notes(page.target_reference)
        original_notes = page.note_data()

        page.check(
            "Notes list / badge = rows in modal",
            target["notes"],
            len(original_notes),
        )

        # ===== 9. Add Note form: fields and defaults =====
        page.open_add_note()

        page.check(
            "Add form / Subject maxlength",
            "100",
            page.note_field("#txtSubject").get_dom_attribute("maxlength"),
        )
        page.check(
            "Add form / Description maxlength",
            "1000",
            page.note_field("#textareaDescription").get_dom_attribute("maxlength"),
        )
        page.check(
            "Add form / Subject editable",
            True,
            page.note_field("#txtSubject").is_enabled(),
        )
        page.check(
            "Add form / Status default Open",
            "Open",
            page.note_field("#ddlStatus").get_attribute("value"),
        )
        page.check(
            "Add form / Created On read-only",
            False,
            page.note_field("#txtPosition").is_enabled(),
        )
        page.check(
            "Add form / Created On = today",
            date.today().strftime("%d-%b-%Y"),
            page.note_field("#txtPosition").get_attribute("value"),
        )
        page.check(
            "Add form / buttons",
            ["Cancel", "Save"],
            page.note_buttons(),
        )

        # ===== 10. Cancel does not create a note =====
        page.note_fill("Subject", cancel_subject)
        page.dismiss_note_form()        # Cancel -> back to Notes list
        page.check(
            "Cancel / note not created",
            False,
            any(n["subject"] == cancel_subject for n in page.note_data()),
        )

        # ===== 11. Add note =====
        page.open_add_note()
        page.note_fill("Subject", subject)
        page.note_fill("Description", description)
        page.set_note_status("Open")

        page.owned_notes.add(subject)
        note_armed = True
        page.note_submit()              # Save -> back to Notes list

        added = next(
            n for n in page.note_data() if n["subject"] == subject
        )
        page.check("Added note / Description", description, added["description"])
        page.check("Added note / Status", "Open", added["status"])
        page.check("Added note / CreatedBy filled", True, bool(added["creator"]))
        page.check(
            "Added note / list count +1",
            len(original_notes) + 1,
            len(page.note_data()),
        )

        page.close_notes()              # top-right X -> grid

        page.check(
            "Grid / note badge +1",
            target["notes"] + 1,
            page.badge(page.target_reference),
        )
        page.check(
            "Grid / comment icon highlighted",
            True,
            page.note_icon_highlighted(page.target_reference),
        )

        page.reset_filters()
        with_note = page.checked_snapshot("After adding note")

        # ===== 12. Proofreading/Technical Comments + report =====
        def proofreading_report():
            page.notes_only(True)
            page.check("Proofreading / checked", True, page.proofreading_checked())

            with_notes = [row for row in with_note if row["notes"] > 0]
            without_notes = [row for row in with_note if row["notes"] == 0]

            # Grid shows only items that have notes (including ours)
            shown = page.checked_snapshot("Proofreading grid", with_notes)
            page.check(
                "Proofreading / our item listed",
                True,
                any(row["id"] == page.target_id for row in shown),
            )

            # Excel: exactly the items with notes (count + references)
            xlsx = page.download("xlsx")
            page.verify_book_excel(xlsx, shown)

            # PDF: items with notes present
            pdf = page.download("pdf")
            page.verify_book_pdf(pdf, shown)

            # PDF: items without notes absent
            # (only descriptions not shared with a shown item can be tested)
            shown_text = {clean(row["description"]) for row in shown}
            leaked = [
                row["reference"]
                for row in without_notes
                if clean(row["description"]) not in shown_text
                and page.export_contains(pdf, "pdf", row["description"])
            ]
            page.check("Proofreading PDF / items without notes excluded", [], leaked)

            # Untick: all items return
            page.notes_only(False)
            page.check("Proofreading / unchecked", False, page.proofreading_checked())
            page.checked_snapshot("Proofreading off = all items", with_note)

        page.phase("Proofreading report", proofreading_report)

        # ===== 13. View note: only Status can change =====
        page.open_notes(page.target_reference)
        page.open_view_note(subject)

        page.check(
            "View / Subject read-only",
            False,
            page.note_field("#txtSubject").is_enabled(),
        )
        page.check(
            "View / Description read-only",
            False,
            page.note_field("#textareaDescription").is_enabled(),
        )
        page.check(
            "View / Subject saved",
            subject,
            page.note_field("#txtSubject").get_attribute("value"),
        )
        page.check(
            "View / Description saved",
            description,
            page.note_field("#textareaDescription").get_attribute("value"),
        )
        page.check(
            "View / Status editable",
            True,
            page.note_field("#ddlStatus").is_enabled(),
        )
        page.check(
            "View / buttons (no Save)",
            ["Cancel", "Update"],
            page.note_buttons(),
        )

        page.set_note_status("Close")
        page.note_submit(update=True)   # Update -> back to Notes list

        updated = next(
            n for n in page.note_data() if n["subject"] == subject
        )
        page.check("Update / Status Close", "Close", updated["status"])
        page.check("Update / Description unchanged", description, updated["description"])

        # ===== 14. Cancel delete keeps the note =====
        page.delete_note(subject, False)
        page.check(
            "Cancel delete / note kept",
            1,
            sum(n["subject"] == subject for n in page.note_data()),
        )

        page.close_notes()

    except Exception as error:
        page.capture_error("inspection_book", error, traceback.format_exc())
        page.check("Inspection Book test completed", True, False)

    finally:
        # ===== 15. Cleanup: delete only our note =====
        if note_armed and original_notes is not None:
            try:
                if page.visible("input[ng-model='NotesObj.Subject']"):
                    page.dismiss_note_form()
                if page.visible("[title='Add Note'][ng-click='ViewNotes()']"):
                    page.close_notes()

                page.cleanup_note(subject, original_notes)

                page.check(
                    "Cleanup / badge back to original",
                    target["notes"],
                    page.badge(page.target_reference),
                )
                page.checked_snapshot("Final grid", baseline)

            except Exception as error:
                page.capture_error(
                    "inspection_book_cleanup", error, traceback.format_exc()
                )
                page.check("Note cleanup completed", True, False)
                print("Note left for investigation:", subject)

        page.save_report()

    page.finish()