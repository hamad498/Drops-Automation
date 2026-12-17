"""Open Corrective Actions Register.

Default run is safe: it reads, exports, adds one Notes record (deleted again at
the end) and cancels every close. Nothing else changes.

The real "Close Corrective Action" moves the record to Pending and cannot be
undone (new records come from the desktop app). It runs only when:
    PowerShell:  $env:CA_CLOSE="1"
    cmd:         set CA_CLOSE=1
Optional:  CA_REFERENCE=10  -> use this Reference # instead of the default.
"""

import os
import traceback
from uuid import uuid4

from config.settings import TEST_PASSWORD, TEST_USERNAME
from pages.corrective_actions_page import CorrectiveActionsPage, norm
from pages.inspection_checklist_page import happy
from pages.login_page import LoginPage

# Picture for the real close. Default: test_data/rig_photo_converted.jpg
# Use another one with:  $env:CA_IMAGE="C:\path\to\photo.jpg"
CLOSE_IMAGE = os.environ.get("CA_IMAGE") or (
    happy.ROOT / "test_data" / "rig_photo_converted.jpg"
)
TEXT_FIELDS = ("updater", "position", "order", "detail")


def thumb_of(image):
    """/caimages/9937/10187.png -> /caimages/9937/10187thumb.png"""
    stem, dot, ext = image.rpartition(".")
    return f"{stem}thumb.{ext}" if dot else image


def test_corrective_actions_open(driver):
    page = CorrectiveActionsPage(driver)
    allow_close = os.environ.get("CA_CLOSE") == "1"
    token = uuid4().hex[:8]
    subject = f"QA CA Note {token}"
    description = "Corrective Action note created by automation."
    cancel_subject = f"QA CA Cancel {token}"

    target = None
    original_notes = None
    note_armed = False

    def remove_test_note():
        """Delete only our note and check the record is back as it was."""
        if page.visible("input[ng-model='NotesObj.Subject']"):
            page.dismiss_note_form()
        if page.visible(page.NOTE_ADD):
            page.ca_close_notes()
        if page.register != "Open":
            page.open_register("Open", enter_rig=False)
        page.reset_view()
        if not page.has_row(page.record(target)):
            print("[CA] Record not in Open register; note left on it:", subject)
            return False
        page.ca_open_notes(page.record(target))
        if any(n["subject"] == subject for n in page.note_data()):
            page.delete_note(subject, confirm=True)
        page.check("Cleanup / original notes preserved",
                   sorted(n["subject"] for n in original_notes),
                   sorted(n["subject"] for n in page.note_data()))
        page.ca_close_notes()
        page.check("Cleanup / grid badge back to original",
                   target["notes"], page.ca_row(page.record(target))["notes"])
        return True

    try:
        # ===== 1. Login and open the register =====
        login = LoginPage(driver)
        login.open()
        login.login(TEST_USERNAME, TEST_PASSWORD)
        page.open_register("Open")
        page.reset_view()

        baseline = page.all_ca_rows()
        assert baseline, "Open Corrective Actions Register has no records to test"
        badge = page.badge_count("Open")
        pager = page.pager()

        # ===== 2. Header, badge, pager and grid =====
        header = page.header_info()
        page.check("Header / Job Number", happy.JOB, header["job"])
        page.check("Header / Date of Examination shown", True, bool(header["date"]))
        page.check("Pager Total Records = sidebar badge", badge, pager["total"])
        page.check("Pager Total Records = grid rows", len(baseline), pager["total"])
        page.check("All rows have status Open", [],
                   [r["reference"] for r in baseline if r["status"] != "Open"])
        page.check("Every row has a reference", [],
                   [r["id"] for r in baseline if not r["reference"]])
        page.check("Every row has Close / Details / Notes / Delete icons", [],
                   [r["reference"] for r in baseline if not all(r["actions"].values())])
        page.check("Grid thumbnail matches its full image", [],
                   [r["reference"] for r in baseline
                    if r["image"] and r["thumb"] != thumb_of(r["image"])])
        page.check("Proofreading unchecked by default", False, page.ca_proofreading())
        page.check("Rows uncoloured when Proofreading is off", [],
                   [r["reference"] for r in baseline if r["colour"] != "none"])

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
        print("[CA] Target reference:", ref, target["id"])

        # ===== 3. Search =====
        def search():
            page.check("Search maxlength", "250",
                       page.element(page.CA_SEARCH).get_dom_attribute("maxlength"))
            for enter in (False, True):
                page.ca_search(ref, enter=enter)
                page.check(
                    f"Search ({'Enter' if enter else 'button'}) finds {ref}",
                    True,
                    any(r["id"] == target["id"] for r in page.ca_rows()),
                )
            page.ca_search(target["observation"], enter=True)
            page.check("Search by observation finds the record", True,
                       any(r["id"] == target["id"] for r in page.ca_rows()))
            page.ca_search("NO_MATCH_" + token, enter=True)
            page.check("Search no match / no rows", [], page.ca_rows())
            page.check("Search no match / 'No Records Found'", True,
                       page.ca_state()["no_records"])
            page.clear_search()
            page.check("Clear search restores all rows", len(baseline),
                       len(page.all_ca_rows()))

        page.phase("Search", search)

        # ===== 4. Details modal: every row, read-only, matches the grid =====
        def details():
            for row in page.ca_rows():
                number = row["reference"]
                page.open_details(page.record(row))
                data = page.details()
                page.check(f"Details {number} / all fields found",
                           sorted(page.DETAILS_LABELS), sorted(data["fields"]))
                for label, value in page.expected_details(row).items():
                    page.check(f"Details {number} / {label} = grid",
                               norm(value),
                               norm(data["fields"].get(label, {}).get("value")))
                page.check(f"Details {number} / all fields read-only", [],
                           [k for k, v in data["fields"].items() if not v["readonly"]])
                if row["image"]:
                    page.check(f"Details {number} / inspection image = grid image",
                               True,
                               any(row["image"] in src or row["thumb"] in src
                                   for src in data["images"]))
                page.check(f"Details {number} / buttons",
                           ["Close Corrective Action", "Close"], data["buttons"])
                page.close_details()

        page.phase("Details", details)

        # ===== 5. Export to PDF / Excel =====
        def exports():
            rows = page.all_ca_rows()
            page.verify_ca_pdf(page.download("pdf"), rows)
            page.verify_ca_excel(page.download("xlsx"), rows)

            # Empty grid: alert, no file downloaded.
            page.ca_search("NO_MATCH_" + token, enter=True)
            for kind in ("pdf", "xlsx"):
                popup, files = page.export_no_records(kind)
                page.check(f"Export {kind} with no rows / alert shown", True,
                           bool(popup["title"] or popup["message"]))
                page.check(f"Export {kind} with no rows / no file", [], files)
                print(f"[CA] No-record alert ({kind}):", popup)
            page.clear_search()

        page.phase("Exports", exports)

        # ===== 6. Proofreading before any change =====
        def proofreading_baseline():
            page.ca_proofreading(True)
            with_notes = [r["reference"] for r in baseline if r["notes"] > 0]
            shown = page.all_ca_rows()
            page.check("Proofreading on / only rows with notes",
                       sorted(with_notes), sorted(r["reference"] for r in shown))
            if not with_notes:
                page.check("Proofreading on, no notes / 'No Records Found'", True,
                           page.ca_state()["no_records"])
            page.check("Proofreading on / rows coloured", [],
                       [r["reference"] for r in shown if r["colour"] == "none"])
            page.ca_proofreading(False)
            page.check("Proofreading off / all rows back", len(baseline),
                       len(page.all_ca_rows()))

        page.phase("Proofreading baseline", proofreading_baseline)

        # ===== 7. Notes =====
        page.ca_open_notes(rec)
        page.check("Notes list / count = grid badge", target["notes"],
                   len(page.note_data()))
        if page.remove_leftover_notes():
            # Earlier failed runs left notes: start from the cleaned state.
            page.ca_close_notes()
            target = page.ca_row(rec)
            page.ca_open_notes(rec)
        original_notes = page.note_data()

        # 7a. Add form
        page.open_add_note()
        form = page.note_form_state()
        page.check("Add note / Subject maxlength", "100", form["subject"]["maxlength"])
        page.check("Add note / Description maxlength", "1000",
                   form["description"]["maxlength"])
        page.check("Add note / Subject editable", True, form["subject"]["editable"])
        page.check("Add note / Description editable", True,
                   form["description"]["editable"])
        page.check("Add note / Status default Open", "Open", form["status"]["value"])
        page.check("Add note / Created On read-only", False,
                   form["created_on"]["editable"])
        page.check("Add note / Created On = today", page.today(),
                   form["created_on"]["value"])
        page.check("Add note / buttons", ["Cancel", "Save"], page.note_buttons())

        # 7b. Cancel does not create a note
        page.note_fill("Subject", cancel_subject)
        page.dismiss_note_form()
        page.check("Add note Cancel / not created", False,
                   any(n["subject"] == cancel_subject for n in page.note_data()))

        # 7c. Save
        page.open_add_note()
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
        # Server time can be a day behind local time: accept today or yesterday.
        created = page.note_created_on_for(subject)
        allowed = [page.today(long_year=False), page.yesterday()]
        page.check("Added note / CreatedOn = today or yesterday (server time)",
                   created if created in allowed else allowed, created)
        page.check("Added note / list count +1", len(original_notes) + 1,
                   len(page.note_data()))

        page.ca_close_notes()
        row = page.ca_row(rec)
        page.check("Grid / note badge +1", target["notes"] + 1, row["notes"])
        page.check("Grid / comment icon coloured", True, row["note_icon_coloured"])

        # 7d. Proofreading with an Open note -> red row
        def proofreading_open_note():
            page.ca_proofreading(True)
            shown = page.all_ca_rows()
            page.check("Proofreading / our record shown", True,
                       any(r["id"] == target["id"] for r in shown))
            page.check("Proofreading / only rows with notes", [],
                       [r["reference"] for r in shown if r["notes"] == 0])
            if target["notes"] == 0:
                page.check("Proofreading / Open note colour", "red",
                           page.ca_row(rec)["colour"])
            page.ca_proofreading(False)
            page.check("Proofreading off / colour removed", "none",
                       page.ca_row(rec)["colour"])

        page.phase("Proofreading open note", proofreading_open_note)

        # 7e. View note: only Status can change
        page.ca_open_notes(rec)
        page.open_view_note(subject)
        form = page.note_form_state()
        page.check("View note / Subject read-only", False, form["subject"]["editable"])
        page.check("View note / Description read-only", False,
                   form["description"]["editable"])
        page.check("View note / Created On read-only", False,
                   form["created_on"]["editable"])
        page.check("View note / Status editable", True, form["status"]["editable"])
        page.check("View note / Subject saved", subject, form["subject"]["value"])
        page.check("View note / Description saved", description,
                   form["description"]["value"])
        page.check("View note / buttons", ["Cancel", "Update"], page.note_buttons())

        page.set_note_status("Close")
        page.dismiss_note_form()
        page.check("View note Cancel / status unchanged", "Open",
                   next(n for n in page.note_data() if n["subject"] == subject)["status"])

        page.open_view_note(subject)
        page.set_note_status("Close")
        page.note_submit(update=True)
        page.check("Update note / status Close", "Close",
                   next(n for n in page.note_data() if n["subject"] == subject)["status"])
        page.ca_close_notes()

        # 7f. Proofreading with a Closed note -> green row
        def proofreading_closed_note():
            page.ca_proofreading(True)
            if target["notes"] == 0:
                page.check("Proofreading / Closed note colour", "green",
                           page.ca_row(rec)["colour"])
            page.ca_proofreading(False)

        page.phase("Proofreading closed note", proofreading_closed_note)

        # 7g. Delete note: Cancel keeps it (real delete happens in cleanup)
        page.ca_open_notes(rec)
        page.delete_note(subject, confirm=False)
        page.check("Delete note Cancel / note kept", 1,
                   sum(n["subject"] == subject for n in page.note_data()))
        page.ca_close_notes()

        # ===== 8. Close form: cancel paths and validation (nothing changes) =====
        def close_cancel_paths():
            # 8a. Grid icon -> alert -> Cancel
            alert = page.start_close(rec)
            page.check("Close alert / title", "Are you sure?", alert["title"])
            page.check("Close alert / text", page.CONFIRM_TEXT, alert["text"])
            page.check("Close alert / buttons", ["Cancel", "Yes Close Status!"],
                       alert["buttons"])
            page.alert_answer(confirm=False)
            page.check("Alert Cancel / form not opened", False, page.close_form_open())
            page.check("Alert Cancel / still Open", "Open", page.ca_row(rec)["status"])

            # 8b. Details -> Close Corrective Action -> Yes -> form
            page.open_details(rec)
            page.open_close_form(from_details=True)
            state = page.close_form_state()
            page.check("Close form / Logged By read-only", False,
                       state["logged_by"]["editable"])
            page.check("Close form / Logged By = user", TEST_USERNAME.lower(),
                       (state["logged_by"]["value"] or "").strip().lower())
            for key in TEXT_FIELDS:
                page.check(f"Close form / {key} editable", True, state[key]["editable"])
                page.check(f"Close form / {key} empty", "", state[key]["value"])
                page.check(f"Close form / {key} maxlength",
                           page.CLOSE_MAXLENGTH[key], state[key]["maxlength"])
            page.check("Close form / image add icon shown", True,
                       not page.close_image_attached())
            page.check("Close form / no errors before submit", [],
                       page.close_form_errors())
            page.fill_close_form({"updater": "Cancel test"})
            page.cancel_close_form()
            page.check("Form Cancel / still Open", "Open", page.ca_row(rec)["status"])

            # 8c. Grid icon -> Yes -> form -> X
            page.open_close_form(rec)
            page.known_bug("CA-01", "Reopened form / fields cleared", "",
                           page.close_field("updater").get_attribute("value"))
            page.cancel_close_form(use_x=True)
            page.check("Form X / still Open", "Open", page.ca_row(rec)["status"])
            page.check("Form X / badge unchanged", badge, page.badge_count("Open"))

        page.phase("Close cancel paths", close_cancel_paths)

        def close_validation():
            # No image is attached in this phase, so the form can never submit.
            all_errors = sorted(page.CLOSE_ERRORS.values())
            image_error = page.CLOSE_ERRORS["image"]
            valid = {
                "updater": "QA Validation",
                "position": "QA",
                "order": "PO-VALID",
                "detail": "Validation only.",
            }

            def fresh_form():
                """Every scenario starts on a reloaded page with a new form.
                Cancel does not reset the form (text and error messages stay
                until the page reloads), so the page is reloaded each time."""
                if page.close_form_open():
                    page.cancel_close_form()
                page.reload_register()
                page.open_close_form(rec)

            # Does the app receive what is typed? (field box vs app model)
            fresh_form()
            page.fill_close_form(valid)
            boxes = {k: page.close_field(k).get_attribute("value") for k in TEXT_FIELDS}
            models = page.close_model_values()
            for key in TEXT_FIELDS:
                page.check(f"Typed / {key} shown in box", valid[key], boxes[key])
                page.check(f"Typed / {key} received by app", valid[key],
                           models.get(key))

            # Each scenario in a fresh form.
            fresh_form()
            page.check("Validation / empty form -> all errors", all_errors,
                       page.submit_close_form(expect_success=False))
            page.check("Validation / form stays open", True, page.close_form_open())

            for key in TEXT_FIELDS:
                fresh_form()
                page.fill_close_form(dict(valid, **{key: ""}))
                page.check(f"Validation / only {key} missing",
                           sorted([page.CLOSE_ERRORS[key], image_error]),
                           page.submit_close_form(expect_success=False))

            fresh_form()
            page.fill_close_form({k: "   " for k in TEXT_FIELDS})
            page.known_bug("CA-03", "Validation / spaces only are rejected",
                           all_errors, page.submit_close_form(expect_success=False))

            fresh_form()
            page.fill_close_form(valid)
            page.check("Validation / only image missing", [image_error],
                       page.submit_close_form(expect_success=False))

            # BUG CHECK, same form: errors must clear once fields are filled.
            fresh_form()
            page.submit_close_form(expect_success=False)
            page.fill_close_form(valid)
            page.known_bug("CA-02", "Validation / errors clear after filling the fields",
                           [image_error],
                           page.submit_close_form(expect_success=False))

            page.cancel_close_form()
            page.check("Validation / record still Open", "Open",
                       page.ca_row(rec)["status"])

        page.phase("Close validation", close_validation)

        # ===== 9. Real close (opt-in) =====
        def real_close():
            values = {
                "updater": f"QA Updater {token}",
                "position": "QA Engineer",
                "order": f"PO-{token}",
                "detail": f"Closed by automation {token}.",
            }
            # Fresh page: errors from the validation phase stay on the form
            # until the page reloads (app bug), and would block the close.
            page.reload_register()
            pending_badge = page.badge_count("Pending") or 0

            page.open_close_form(rec)
            page.check("Close / form starts without errors", [],
                       page.close_form_errors())
            page.fill_close_form(values)
            page.upload_close_image(CLOSE_IMAGE)
            page.check("Close / one image attached", 1, page.close_images())
            success = page.submit_close_form()
            page.check("Close / success title", "Success", success["title"])
            page.check("Close / success text", page.SUCCESS_TEXT, success["text"])
            page.check("Close / success buttons", ["OK"], success["buttons"])
            page.alert_answer(confirm=True)

            page.wait_ca_grid()
            page.check("Close / removed from Open register", False,
                       any(r["id"] == target["id"] for r in page.all_ca_rows()))
            page.check("Close / Open badge -1", badge - 1, page.badge_count("Open"))
            page.check("Close / Open Total Records -1", pager["total"] - 1,
                       page.pager()["total"])

            page.open_register("Pending", enter_rig=False)
            rows = [r for r in page.all_ca_rows() if page.is_record(r, rec)]
            page.check("Pending / record listed once", 1, len(rows))
            if rows:
                moved = rows[0]
                page.check("Pending / status", "Pending", moved["status"])
                page.check("Pending / Updater Name", values["updater"],
                           moved["updater"]["updater"])
                page.check("Pending / Position", values["position"],
                           moved["updater"]["position"])
                page.check("Pending / Update Detail", values["detail"],
                           moved["updater"]["detail"])
                for key in ("item_type", "observation", "severity", "location"):
                    page.check(f"Pending / {key} unchanged",
                               norm(target[key]), norm(moved[key]))
            page.check("Pending / badge +1", pending_badge + 1,
                       page.badge_count("Pending"))
            page.check("Pending / Total Records = badge",
                       page.badge_count("Pending"), page.pager()["total"])
            print("[CA] Closed reference", ref, "with", values)

        if allow_close:
            # Remove our note first: after the close the record is in Pending,
            # which has no Notes icon, so the note could not be deleted there.
            if note_armed and remove_test_note():
                note_armed = False
            page.phase("Real close", real_close)
        else:
            print("[CA] Real close skipped. Set CA_CLOSE=1 to run it.")

    except Exception as error:
        page.capture_error("corrective_actions_open", error, traceback.format_exc())
        page.check("Open Corrective Actions test completed", True, False)

    finally:
        # ===== 10. Cleanup: delete only our note =====
        if note_armed and original_notes is not None:
            try:
                remove_test_note()
            except Exception as error:
                page.capture_error("corrective_actions_cleanup", error,
                                   traceback.format_exc())
                page.check("Note cleanup completed", True, False)
                print("Note left for investigation:", subject)

        page.save_report()
        print("\nReport folder:", page.report.resolve())

    page.finish()