"""Pending Corrective Actions.

Default run keeps the data as it was:
    Decline sends the record back to Open, then the test closes it again from
    Open with known values, so it returns to Pending.

Opt-in (change data for good):
    $env:CA_APPROVE="1"         Approve the record -> Close out Corrective Actions
    $env:CA_DELETE="<Ref No>"   Permanently delete that Pending record
Optional:
    $env:CA_REFERENCE="10"      Use this Ref No instead of the first row
    $env:CA_IMAGE="C:\\path\\photo.jpg"   Picture for the re-close
"""

import os
import traceback
from uuid import uuid4

from config.settings import TEST_PASSWORD, TEST_USERNAME
from pages.corrective_actions_page import CorrectiveActionsPage, norm
from pages.inspection_checklist_page import happy
from pages.login_page import LoginPage

CLOSE_IMAGE = os.environ.get("CA_IMAGE") or (
    happy.ROOT / "test_data" / "rig_photo_converted.jpg"
)


def thumb_of(image):
    """/close_caimages/2068/photo.jpg -> /close_caimages/2068/photothumb.jpg"""
    stem, dot, ext = image.rpartition(".")
    return f"{stem}thumb.{ext}" if dot else image


def test_corrective_actions_pending(driver):
    page = CorrectiveActionsPage(driver)
    allow_approve = os.environ.get("CA_APPROVE") == "1"
    delete_ref = os.environ.get("CA_DELETE", "").strip()
    token = uuid4().hex[:8]
    orders = {}

    try:
        # ===== 1. Login and open Pending =====
        login = LoginPage(driver)
        login.open()
        login.login(TEST_USERNAME, TEST_PASSWORD)
        page.open_register("Pending")
        page.reset_view()

        baseline = page.all_ca_rows()
        assert baseline, "Pending Corrective Actions has no records to test"
        badge = page.badge_count("Pending")
        pager = page.pager()

        # ===== 2. Header, badge, pager and grid =====
        header = page.header_info()
        page.check("Header / Job Number", happy.JOB, header["job"])
        page.check("Pager Total Records = sidebar badge", badge, pager["total"])
        page.check("Pager Total Records = grid rows", len(baseline), pager["total"])
        page.check("All rows have status Pending", [],
                   [r["reference"] for r in baseline if r["status"] != "Pending"])
        page.check("Every row has Change Status to Close and Delete icons", [],
                   [r["reference"] for r in baseline
                    if not (r["actions"]["close"] and r["actions"]["delete"])])
        page.check("No Notes icon on Pending", [],
                   [r["reference"] for r in baseline if r["actions"]["notes"]])
        page.check("Grid thumbnail matches its full image", [],
                   [r["reference"] for r in baseline
                    if r["image"] and r["thumb"] != thumb_of(r["image"])])

        # One item can have several CAs (same Ref No): a record is identified
        # by Ref No + Observation + Item Type (page.record).
        requested = os.environ.get("CA_REFERENCE")
        target = next((r for r in baseline if r["reference"] == requested),
                      baseline[0])
        ref = target["reference"]
        rec = page.record(target)
        print("[Pending] Target reference:", ref, target["id"])

        # ===== 3. Search =====
        def search():
            page.check("Search maxlength", "250",
                       page.element(page.CA_SEARCH).get_dom_attribute("maxlength"))
            for enter in (False, True):
                page.ca_search(ref, enter=enter)
                page.check(f"Search ({'Enter' if enter else 'button'}) finds {ref}",
                           True, any(r["id"] == target["id"] for r in page.ca_rows()))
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

        # ===== 4. Cancel paths: nothing changes =====
        def cancel_paths():
            # 4a. Approve popup -> Cancel
            popup = page.open_pending_decision(rec)
            page.check("Approve popup / question shown", True, popup["prompt_shown"])
            page.check("Approve popup / buttons", ["Approve!", "Decline", "Cancel"],
                       popup["buttons"])
            page.pending_choose("cancel")
            page.check("Popup Cancel / still Pending", "Pending",
                       page.ca_row(rec)["status"])

            # 4b. Approve! -> alert -> Cancel
            page.open_pending_decision(rec)
            alert = page.pending_choose("approve")
            page.check("Approve alert / title", "Are you sure?", alert["title"])
            page.check("Approve alert / text", page.APPROVE_TEXT, alert["text"])
            page.check("Approve alert / buttons", ["Cancel", "Approved!"],
                       alert["buttons"])
            page.alert_answer(confirm=False)
            page.close_pending_decision()
            page.check("Approve Cancel / still Pending", "Pending",
                       page.ca_row(rec)["status"])

            # 4c. Decline -> alert -> Cancel
            page.open_pending_decision(rec)
            alert = page.pending_choose("decline")
            page.check("Decline alert / title", "Are you sure?", alert["title"])
            page.check("Decline alert / text", page.DECLINE_TEXT, alert["text"])
            page.check("Decline alert / buttons", ["Cancel", "Decline!"],
                       alert["buttons"])
            page.alert_answer(confirm=False)
            page.close_pending_decision()
            page.check("Decline Cancel / still Pending", "Pending",
                       page.ca_row(rec)["status"])

            # 4d. Delete -> alert -> Cancel
            alert = page.start_delete(rec)
            page.check("Delete alert / title", "Are you sure?", alert["title"])
            page.check("Delete alert / text", page.DELETE_TEXT, alert["text"])
            page.check("Delete alert / buttons", ["Cancel", "Yes, delete it!"],
                       alert["buttons"])
            page.alert_answer(confirm=False)
            page.check("Delete Cancel / record kept", True, page.has_row(rec))
            page.check("Cancel paths / badge unchanged", badge,
                       page.badge_count("Pending"))

        page.phase("Cancel paths", cancel_paths)

        # ===== 5. Decline -> back to Open -> close again -> back to Pending =====
        def decline_round_trip():
            open_badge = page.badge_count("Open") or 0
            success = page.pending_decide(rec, "decline")
            page.check("Decline / success title", "Success", success["title"])
            page.check("Decline / success text", page.PENDING_SUCCESS_TEXT,
                       success["text"])
            page.check("Decline / removed from Pending", False, page.has_row(rec))
            page.check("Decline / Pending badge -1", badge - 1,
                       page.badge_count("Pending"))
            page.check("Decline / Open badge +1", open_badge + 1,
                       page.badge_count("Open"))

            page.open_register("Open", enter_rig=False)
            back = [r for r in page.all_ca_rows() if page.is_record(r, rec)]
            page.check("Decline / record back in Open", 1, len(back))
            if back:
                page.check("Decline / status Open", "Open", back[0]["status"])
                for key in ("item_type", "observation", "severity", "location"):
                    page.check(f"Decline / {key} unchanged",
                               norm(target[key]), norm(back[0][key]))

            # Close it again with known values so the data is as before.
            values = {
                "updater": f"QA Updater {token}",
                "position": "QA Engineer",
                "order": f"PO-{token}",
                "detail": f"Re-closed by automation {token}.",
            }
            success = page.close_record(rec, values, CLOSE_IMAGE)
            page.check("Re-close / success text", page.SUCCESS_TEXT, success["text"])
            page.check("Re-close / removed from Open", False, page.has_row(rec))

            page.open_register("Pending", enter_rig=False)
            moved = [r for r in page.all_ca_rows() if page.is_record(r, rec)]
            page.check("Re-close / back in Pending", 1, len(moved))
            if moved:
                page.check("Re-close / status Pending", "Pending", moved[0]["status"])
                page.check("Re-close / Updater Name", values["updater"],
                           moved[0]["updater"]["updater"])
                page.check("Re-close / Position", values["position"],
                           moved[0]["updater"]["position"])
                page.check("Re-close / Update Detail", values["detail"],
                           moved[0]["updater"]["detail"])
            page.check("Re-close / Pending badge back", badge,
                       page.badge_count("Pending"))
            orders[page.order_key(target)] = values["order"]

        page.phase("Decline round trip", decline_round_trip)

        # ===== 6. Exports (after the round trip, so one Order No is known) =====
        def exports():
            if page.register != "Pending":
                page.open_register("Pending", enter_rig=False)
            rows = page.all_ca_rows()
            page.verify_pending_pdf(page.download("pdf"), rows, orders)
            page.verify_pending_excel(page.download("xlsx"), rows, orders)

            page.ca_search("NO_MATCH_" + token, enter=True)
            for kind in ("pdf", "xlsx"):
                popup, files = page.export_no_records(kind)
                page.check(f"Export {kind} with no rows / alert shown", True,
                           bool(popup["title"] or popup["message"]))
                page.check(f"Export {kind} with no rows / no file", [], files)
            page.clear_search()

        page.phase("Exports", exports)

        # ===== 7. Approve (opt-in): Pending -> Close out =====
        def approve():
            if page.register != "Pending":
                page.open_register("Pending", enter_rig=False)
            pending_now = page.badge_count("Pending")
            close_badge = page.badge_count("Close") or 0
            success = page.pending_decide(rec, "approve")
            page.check("Approve / success title", "Success", success["title"])
            page.check("Approve / success text", page.PENDING_SUCCESS_TEXT,
                       success["text"])
            page.check("Approve / removed from Pending", False, page.has_row(rec))
            page.check("Approve / Pending badge -1", pending_now - 1,
                       page.badge_count("Pending"))
            page.check("Approve / Close out badge +1", close_badge + 1,
                       page.badge_count("Close"))

            page.open_register("Close", enter_rig=False)
            done = [r for r in page.all_ca_rows() if page.is_record(r, rec)]
            page.check("Approve / record in Close out", 1, len(done))
            if done:
                page.check("Approve / status Closed", "Closed", done[0]["status"])
            print("[Pending] Approved reference", ref)

        if allow_approve:
            page.phase("Approve", approve)
        else:
            print("[Pending] Approve skipped. Set CA_APPROVE=1 to run it.")

        # ===== 8. Delete (opt-in, permanent) =====
        def delete():
            if page.register != "Pending":
                page.open_register("Pending", enter_rig=False)
            assert page.has_row(delete_ref), f"Ref {delete_ref} not in Pending"
            pending_now = page.badge_count("Pending")
            success = page.delete_record(delete_ref)
            page.check("Delete / success title", "Success", success["title"])
            print("[Pending] Delete message:", success)
            page.check("Delete / removed from Pending", False,
                       page.has_row(delete_ref))
            page.check("Delete / Pending badge -1", pending_now - 1,
                       page.badge_count("Pending"))

        if delete_ref:
            page.phase("Delete", delete)
        else:
            print("[Pending] Delete skipped. Set CA_DELETE=<Ref No> to run it.")

    except Exception as error:
        page.capture_error("corrective_actions_pending", error,
                           traceback.format_exc())
        page.check("Pending Corrective Actions test completed", True, False)

    finally:
        page.save_report()
        print("\nReport folder:", page.report.resolve())

    page.finish()