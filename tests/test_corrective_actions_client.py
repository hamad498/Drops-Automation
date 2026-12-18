"""Client Close out Corrective Actions.

Records here are only added from the desktop app, so every row must have an
empty Update Detail, no Order No and no photo ("NO IMAGE FOUND").

Default run keeps the data as it was: it adds one note (deleted again at the
end) and cancels the Delete.
Opt-in (permanent):
    $env:CA_DELETE="<Ref No>"   Permanently delete that Client Close out record
Optional:
    $env:CA_REFERENCE="10"      Use this Ref No for the Notes checks
"""

import os
import traceback
from uuid import uuid4

from config.settings import TEST_PASSWORD, TEST_USERNAME
from pages.corrective_actions_page import CorrectiveActionsPage
from pages.inspection_checklist_page import happy
from pages.login_page import LoginPage


def thumb_of(image):
    """/close_caimages/2068/photo.jpg -> /close_caimages/2068/photothumb.jpg"""
    stem, dot, ext = image.rpartition(".")
    return f"{stem}thumb.{ext}" if dot else image


def test_corrective_actions_client(driver):
    page = CorrectiveActionsPage(driver)
    delete_ref = os.environ.get("CA_DELETE", "").strip()
    token = uuid4().hex[:8]
    subject = f"QA CA Note {token}"
    description = "Client Close out note created by automation."

    target = None
    original_notes = None
    note_armed = False

    def remove_test_note():
        """Delete only our note and check the record is back as it was."""
        if page.visible("input[ng-model='NotesObj.Subject']"):
            page.dismiss_note_form()
        if page.visible(page.NOTE_ADD):
            page.ca_close_notes()
        if page.register != "Client":
            page.open_register("Client", enter_rig=False)
        page.reset_view()
        rec = page.record(target)
        page.ca_open_notes(rec)
        if any(n["subject"] == subject for n in page.note_data()):
            page.delete_note(subject, confirm=True)
        page.check("Cleanup / original notes preserved",
                   sorted(n["subject"] for n in original_notes),
                   sorted(n["subject"] for n in page.note_data()))
        page.ca_close_notes()
        page.check("Cleanup / grid badge back to original",
                   target["notes"], page.ca_row(rec)["notes"])

    try:
        # ===== 1. Login and open Client Close out =====
        login = LoginPage(driver)
        login.open()
        login.login(TEST_USERNAME, TEST_PASSWORD)
        page.open_register("Client")
        page.reset_view()

        baseline = page.all_ca_rows()
        assert baseline, (
            "Client Close out Corrective Actions has no records to test")
        badge = page.badge_count("Client")
        pager = page.pager()

        # ===== 2. Header, badge, pager, grid and the app-only rule =====
        header = page.header_info()
        page.check("Header / Job Number", happy.JOB, header["job"])
        page.check("Pager Total Records = sidebar badge", badge, pager["total"])
        page.check("Pager Total Records = grid rows", len(baseline), pager["total"])
        page.check("All rows have status Close by client", [],
                   [r["reference"] for r in baseline
                    if r["status"] != "Close by client"])
        page.check("Every row has Notes and Delete icons", [],
                   [r["reference"] for r in baseline
                    if not (r["actions"]["notes"] and r["actions"]["delete"])])
        page.check("No Change Status icon on Client Close out", [],
                   [r["reference"] for r in baseline if r["actions"]["close"]])
        page.check("Photo thumbnail matches its full image", [],
                   [r["reference"] for r in baseline
                    if r["image"] and page.NO_IMAGE not in r["image"].lower()
                    and r["thumb"] != thumb_of(r["image"])])
        page.check("Rows uncoloured when Proofreading is off", [],
                   [r["reference"] for r in baseline if r["colour"] != "none"])
        for row in baseline:
            page.check_portal_rule(row)
        # Only the desktop app adds records here: none may look portal-closed.
        page.check("All records added from the app (no Update Detail)", [],
                   [r["reference"] for r in baseline if page.from_portal(r)])
        page.check("All records without photo (NO IMAGE FOUND)", [],
                   [r["reference"] for r in baseline
                    if r["image"] and page.NO_IMAGE not in r["image"].lower()])

        # One item can have several CAs (same Ref No): a record is identified
        # by Ref No + Observation + Item Type (page.record).
        requested = os.environ.get("CA_REFERENCE")
        if requested:
            target = next(r for r in baseline if r["reference"] == requested)
        else:
            # Prefer a record without notes, so the colour change is visible.
            target = next((r for r in baseline if r["notes"] == 0), baseline[0])
        ref = target["reference"]
        rec = page.record(target)
        print("[Client] Target reference:", ref, target["id"])

        # ===== 3. Search =====
        def search():
            page.check("Search maxlength", "250",
                       page.element(page.CA_SEARCH).get_dom_attribute("maxlength"))
            for enter in (False, True):
                page.ca_search(ref, enter=enter)
                found = any(r["id"] == target["id"] for r in page.ca_rows())
                page.check(f"Search ({'Enter' if enter else 'button'}) finds {ref}",
                           True, found)
            page.ca_search(target["observation"], enter=True)
            page.check("Search by observation finds the record", True,
                       any(r["id"] == target["id"] for r in page.ca_rows()))
            page.ca_search("NO_MATCH_" + token, enter=True)
            page.check("Search no match / no rows", [], page.ca_rows())
            page.check("Search no match / 'No record found'", True,
                       page.ca_state()["no_records"])
            page.clear_search()
            page.check("Clear search restores all rows", len(baseline),
                       len(page.all_ca_rows()))

        page.phase("Search", search)

        # ===== 4. Exports, all rows =====
        def exports():
            rows = page.all_ca_rows()
            page.verify_pending_pdf(page.download("pdf"), rows,
                                    title=page.CLIENT_PDF_TITLE,
                                    expect_name="client")
            page.verify_pending_excel(page.download("xlsx"), rows,
                                      expect_name="client")

            page.ca_search("NO_MATCH_" + token, enter=True)
            for kind in ("pdf", "xlsx"):
                popup, files = page.export_no_records(kind)
                page.check(f"Export {kind} with no rows / alert shown", True,
                           bool(popup["title"] or popup["message"]))
                page.check(f"Export {kind} with no rows / no file", [], files)
            page.clear_search()

        page.phase("Exports", exports)

        # ===== 5. Proofreading before any change =====
        def proofreading_baseline():
            page.ca_proofreading(True)
            with_notes = [r for r in baseline if r["notes"] > 0]
            shown = page.all_ca_rows()
            page.check("Proofreading on / only rows with notes",
                       sorted(page.order_key(r) for r in with_notes),
                       sorted(page.order_key(r) for r in shown))
            if not with_notes:
                page.check("Proofreading on, no notes / 'No record found'", True,
                           page.ca_state()["no_records"])
            page.check("Proofreading on / rows coloured", [],
                       [r["reference"] for r in shown if r["colour"] == "none"])
            page.ca_proofreading(False)
            page.check("Proofreading off / all rows back", len(baseline),
                       len(page.all_ca_rows()))

        page.phase("Proofreading baseline", proofreading_baseline)

        # ===== 6. Notes =====
        page.ca_open_notes(rec)
        page.check("Notes list / count = grid badge", target["notes"],
                   len(page.note_data()))
        if page.remove_leftover_notes():
            # Earlier failed runs left notes: start from the cleaned state.
            page.ca_close_notes()
            target = page.ca_row(rec)
            page.ca_open_notes(rec)
        original_notes = page.note_data()

        page.open_add_note()
        form = page.note_form_state()
        page.check("Add note / Subject maxlength", "100",
                   form["subject"]["maxlength"])
        page.check("Add note / Description maxlength", "1000",
                   form["description"]["maxlength"])
        page.check("Add note / Status default Open", "Open",
                   form["status"]["value"])
        page.check("Add note / Created On read-only", False,
                   form["created_on"]["editable"])
        page.check("Add note / buttons", ["Cancel", "Save"], page.note_buttons())
        page.note_fill("Subject", subject)
        page.note_fill("Description", description)
        page.set_note_status("Open")
        page.owned_notes.add(subject)
        note_armed = True
        page.note_submit()

        added = next(n for n in page.note_data() if n["subject"] == subject)
        page.check("Added note / Description", description, added["description"])
        page.check("Added note / Status", "Open", added["status"])
        page.check("Added note / CreatedBy = user", TEST_USERNAME.lower(),
                   added["creator"].lower())
        created = page.note_created_on_for(subject)
        allowed = [page.today(long_year=False), page.yesterday()]
        page.check("Added note / CreatedOn = today or yesterday (server time)",
                   created if created in allowed else allowed, created)
        page.ca_close_notes()

        row = page.ca_row(rec)
        page.check("Grid / note badge +1", target["notes"] + 1, row["notes"])
        page.check("Grid / comment icon coloured", True, row["note_icon_coloured"])

        # ===== 7. Proofreading with notes + exports of the filtered grid =====
        def proofreading_with_note():
            page.ca_proofreading(True)
            shown = page.all_ca_rows()
            page.check("Proofreading / our record shown", True,
                       any(page.is_record(r, rec) for r in shown))
            page.check("Proofreading / only rows with notes", [],
                       [r["reference"] for r in shown if r["notes"] == 0])
            if target["notes"] == 0:
                page.check("Proofreading / Open note colour", "red",
                           page.ca_row(rec)["colour"])

            # Reports with the box ticked contain only the rows shown.
            page.verify_pending_pdf(page.download("pdf"), shown,
                                    title=page.CLIENT_PDF_TITLE,
                                    expect_name="client")
            page.verify_pending_excel(page.download("xlsx"), shown,
                                      expect_name="client")
            page.ca_proofreading(False)

        page.phase("Proofreading with note", proofreading_with_note)

        # Note status Open -> Close turns the row green.
        page.ca_open_notes(rec)
        page.open_view_note(subject)
        form = page.note_form_state()
        page.check("View note / Subject read-only", False,
                   form["subject"]["editable"])
        page.check("View note / Status editable", True, form["status"]["editable"])
        page.check("View note / buttons", ["Cancel", "Update"], page.note_buttons())
        page.set_note_status("Close")
        page.note_submit(update=True)
        note = next(n for n in page.note_data() if n["subject"] == subject)
        page.check("Update note / status Close", "Close", note["status"])
        page.ca_close_notes()

        def proofreading_closed_note():
            page.ca_proofreading(True)
            if target["notes"] == 0:
                page.check("Proofreading / Closed note colour", "green",
                           page.ca_row(rec)["colour"])
            page.ca_proofreading(False)
            page.check("Proofreading off / colour removed", "none",
                       page.ca_row(rec)["colour"])

        page.phase("Proofreading closed note", proofreading_closed_note)

        # ===== 8. Delete: Cancel keeps the record =====
        def delete_cancel():
            alert = page.start_delete(rec)
            page.check("Delete alert / title", "Are you sure?", alert["title"])
            page.check("Delete alert / text", page.DELETE_TEXT, alert["text"])
            page.check("Delete alert / buttons", ["Cancel", "Yes, delete it!"],
                       alert["buttons"])
            page.alert_answer(confirm=False)
            page.check("Delete Cancel / record kept", True, page.has_row(rec))
            page.check("Delete Cancel / badge unchanged", badge,
                       page.badge_count("Client"))

        page.phase("Delete cancel", delete_cancel)

        # ===== 9. Delete (opt-in, permanent) =====
        def delete():
            nonlocal note_armed
            # Our note sits on the target record: remove it first if needed.
            if note_armed and page.is_record(target, delete_ref):
                remove_test_note()
                note_armed = False
            assert page.has_row(delete_ref), (
                f"Ref {delete_ref} not in Client Close out")
            close_now = page.badge_count("Client")
            success = page.delete_record(delete_ref)
            page.check("Delete / success title", "Success", success["title"])
            print("[Client] Delete message:", success)
            page.check("Delete / Client Close out badge -1", close_now - 1,
                       page.badge_count("Client"))

        if delete_ref:
            page.phase("Delete", delete)
        else:
            print("[Client] Delete skipped. Set CA_DELETE=<Ref No> to run it.")

    except Exception as error:
        page.capture_error("corrective_actions_client", error,
                           traceback.format_exc())
        page.check("Client Close out Corrective Actions test completed",
                   True, False)

    finally:
        # ===== 10. Cleanup: delete only our note =====
        if note_armed and original_notes is not None:
            try:
                remove_test_note()
            except Exception as error:
                page.capture_error("corrective_actions_client_cleanup", error,
                                   traceback.format_exc())
                page.check("Note cleanup completed", True, False)
                print("Note left for investigation:", subject)

        page.save_report()
        print("\nReport folder:", page.report.resolve())

    page.finish()