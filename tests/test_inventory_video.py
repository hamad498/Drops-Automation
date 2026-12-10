import json
import os
import traceback
from pathlib import Path
from uuid import uuid4

from PIL import Image
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select, WebDriverWait

from pages.item_inventory_page import ItemInventoryPage, happy


class VideoInventoryPage(ItemInventoryPage):
    def write_json(self, name, value):
        (self.report / name).write_text(
            json.dumps(
                self.json_safe(value),
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def filter_state(self):
        return self.driver.execute_script(
            """
            const result = {};

            for (const [key, css] of Object.entries(arguments[0])) {
                const e = document.querySelector(css);

                result[key] = e ? {
                    value: e.value,
                    label: e.selectedOptions.length
                        ? e.selectedOptions[0].text.trim()
                        : ""
                } : null;
            }

            result.search = document.querySelector(
                "input[ng-model='searchval']"
            )?.value;

            result.notes = document.querySelector(
                "#CheckProfTech"
            )?.checked;

            return result;
            """,
            self.FILTERS,
        )

    def check_total_sidebar(self, label):
        state = self.filter_state()

        assert all(
            state[key] and state[key]["value"] == ""
            for key in ("zone", "area", "status")
        ), state

        assert state["search"] == "", state
        assert state["notes"] is False, state

        total = self.wait_grid()["TotalRecords"]
        samples = []

        def matches(_):
            count = self.sidebar_count()

            if not samples or samples[-1] != count:
                samples.append(count)

            return count == total

        try:
            WebDriverWait(
                self.driver, 12, poll_frequency=0.5
            ).until(matches)
        except TimeoutException:
            pass

        actual = self.sidebar_count()

        self.write_json(
            "sidebar_count_evidence.json",
            {
                "filters": state,
                "grid_total": total,
                "sidebar_samples": samples,
                "sidebar_final": actual,
            },
        )

        self.check(label, total, actual)


def test_inventory_video(driver):
    page = VideoInventoryPage(driver)
    reference = "Video_Item_" + uuid4().hex[:10]
    stage = "setup"

    def step(name):
        nonlocal stage
        stage = name
        print("\n[VIDEO] " + name, flush=True)

    def compare(label, expected):
        actual = page.details()

        for key, value in expected.items():
            page.check(
                label + " / " + key,
                value,
                actual.get(key),
            )

    def own_rows(rows):
        return [
            row for row in rows
            if row["reference"] == reference
        ]

    try:
        photo = Path(
            os.environ.get(
                "INVENTORY_TEST_PHOTO",
                str(
                    happy.ROOT
                    / "test_data"
                    / "rig_photo_converted.jpg"
                ),
            )
        ).resolve()

        assert photo.is_file(), f"Photo missing: {photo}"

        with Image.open(photo) as image:
            assert image.format in {
                "JPEG", "PNG", "BMP", "GIF"
            }, "Use a real supported image"

            assert min(image.size) >= 100, (
                "Use a photograph at least 100x100"
            )

            image.verify()

        assert photo.stat().st_size <= 5_000_000, (
            "Photo must be at most 5,000,000 bytes"
        )

        page.test_photo = photo

        step("Login and open inventory")

        login = happy.LoginPage(driver)
        login.open()
        login.login(
            os.environ["TEST_USERNAME"],
            os.environ["TEST_PASSWORD"],
        )

        page.open_inventory()
        page.reset_filters()
        page.check_total_sidebar("Start / Both vs sidebar")

        baseline = page.all_rows()
        assert not own_rows(baseline), "Reference already exists"

        step("Add item with all fields and photo")

        page.add()
        page.select("item_type", "LED Floodlight")

        if page.options("standard"):
            page.first_option("standard")
        else:
            page.block(
                "Selected item type has no selectable Standard"
            )

        page.ensure_location()

        for key, value in {
            "reference": reference,
            "drawing": "Drawing_" + reference,
            "serial": "Serial_" + reference,
            "height": "12",
            "weight": "25",
        }.items():
            page.fill(key, value)

        for key, value in {
            "condition": "Pass",
            "control": "7 Days",
            "height_unit": "Meter (m)",
            "weight_unit": "Kilogram (kg)",
        }.items():
            page.select(key, value)

        for key in page.CHECKBOXES:
            page.checked(key, True)

        page.tab(True)

        for key in ("primary", "secondary", "safety"):
            page.fill(
                key,
                key.title() + " retention " + reference,
            )

        page.tab(False)
        page.upload(photo)
        expected = page.details()

        for key in set(page.INPUTS) | set(page.SELECTS):
            if key == "standard" and not page.options("standard"):
                continue

            page.check(
                "Add / populated " + key,
                True,
                bool(expected.get(key)),
            )

        page.check("Add / one photo", 1, expected["photos"])

        page.save()
        page.reset_filters()
        page.claim(reference)

        page.check(
            "Add / grid presence",
            1,
            len(own_rows(page.all_rows())),
        )

        page.edit(reference)
        compare("Created values persisted", expected)

        step("Edit and reopen saved item")

        for key, value in {
            "drawing": "EditedDrawing_" + reference,
            "serial": "EditedSerial_" + reference,
            "height": "23",
            "weight": "32",
        }.items():
            page.fill(key, value)

        page.select("condition", "Acceptable")
        page.select("control", "30 Days")

        for key in page.CHECKBOXES:
            page.checked(key, False)

        page.tab(True)

        for key in ("primary", "secondary", "safety"):
            page.fill(
                key,
                "Edited " + key + " " + reference,
            )

        page.tab(False)
        expected = page.details()

        page.save()
        page.edit(reference)
        compare("Edited values persisted", expected)

        step("Delete photo, save and reopen")

        page.image_delete(True)
        expected["photos"] = 0

        page.save()
        page.edit(reference)
        compare("Photo deletion persisted", expected)

        step("Upload photo again, save and reopen")

        page.upload(photo)
        expected["photos"] = 1

        page.save()
        page.edit(reference)
        compare("Photo replacement persisted", expected)

        page.show_grid()

        step("Add note and change its status")

        subject = "Video note " + reference
        description = "Inspection observation for " + reference

        page.open_notes(reference)

        assert not page.note_data(), (
            "New owned item unexpectedly has notes"
        )

        page.modal_click(
            page.notes_list,
            "[title='Add Note']",
        )

        page.note_fill("Subject", subject)
        page.note_fill("Description", description)
        page.note_submit()
        page.owned_notes.add(subject)

        page.check(
            "Saved note / subject",
            subject,
            page.note_data()[0]["subject"],
        )

        page.check(
            "Saved note / description",
            description,
            page.note_data()[0]["description"],
        )

        page.wait.until(
            lambda _: page.click_element(
                page.find_note(subject).find_element(
                    By.CSS_SELECTOR,
                    "[title='View']",
                )
            )
        )

        for model in ("Subject", "Description"):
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

        page.check(
            "Note status persisted",
            "Close",
            page.note_data()[0]["status"],
        )

        page.close_notes()
        page.check("Notes badge", 1, page.badge(reference))

        step("Check basic Status, Zone, Area and Search filters")

        page.reset_filters()
        both = page.checked_snapshot("Video / Both")
        parts = {}

        for status in ("Existing", "Client Added"):
            page.status(status)

            parts[status] = page.checked_snapshot(
                "Video / " + status
            )

            page.check(
                "Own item in " + status,
                0 if status == "Existing" else 1,
                len(own_rows(parts[status])),
            )

        page.check(
            "Existing + Client Added equals Both",
            page.fingerprints(both),
            page.fingerprints(
                parts["Existing"] + parts["Client Added"]
            ),
        )

        page.status("")

        zone = next(
            option
            for option in page.grid_options("zone")
            if option["label"] == expected["zone"]
        )

        page.grid_select("zone", zone["value"])

        zone_rows = [
            row for row in both
            if row["cells"][3].startswith(
                expected["zone"] + " - "
            )
        ]

        page.checked_snapshot("Zone filter", zone_rows)

        area = next(
            option
            for option in page.grid_options("area")
            if option["label"] == expected["area"]
        )

        page.grid_select("area", area["value"])

        area_rows = [
            row for row in zone_rows
            if row["cells"][3].startswith(
                expected["zone"]
                + " - "
                + expected["area"]
                + " - "
            )
        ]

        page.checked_snapshot("Area filter", area_rows)

        page.search(reference)
        page.checked_snapshot(
            "Exact reference search",
            own_rows(area_rows),
        )

        page.search("NoMatch_" + uuid4().hex, enter=True)
        page.checked_snapshot("No-match search", [])

        page.reset_filters()
        page.checked_snapshot("Filters cleared", both)

        step("Check Notes filter separately")

        page.notes_only(True)
        page.checked_snapshot(
            "Notes only",
            [row for row in both if row["notes"] > 0],
        )
        page.notes_only(False)

        step("Search own item and export PDF")

        page.search(reference, enter=True)
        rows = page.all_rows()

        assert (
            len(rows) == 1
            and rows[0]["reference"] == reference
        ), "PDF export stopped: expected only the owned item"

        page.phase(
            "Video single-item PDF",
            lambda: page.verify_pdf(
                page.download("pdf"),
                rows,
                expected,
                "video",
            ),
        )

        assert page.recover_grid(), (
            "Could not return to inventory after PDF"
        )

        step("Search own item and export Excel")

        page.reset_filters()
        page.search(reference, enter=True)
        rows = page.all_rows()

        assert (
            len(rows) == 1
            and rows[0]["reference"] == reference
        ), "Excel export stopped: expected only the owned item"

        page.phase(
            "Video single-item Excel",
            lambda: page.verify_excel(
                page.download("xlsx"),
                rows,
                reference,
                expected,
                "video",
            ),
        )

        assert page.recover_grid(), (
            "Could not return to inventory after Excel"
        )

        step("Delete own note and item")

        page.remove_owned_notes(reference)
        page.reset_filters()
        page.delete(reference, True)
        page.reset_filters()

        final = page.checked_snapshot(
            "Original records restored",
            baseline,
        )

        page.check(
            "Own item deleted",
            0,
            len(own_rows(final)),
        )

        page.check_total_sidebar("End / Both vs sidebar")

        print("[VIDEO] Workflow completed", flush=True)

    except Exception as error:
        detail = (
            "Stage: " + stage
            + "\nReference: " + reference
            + "\n" + traceback.format_exc()
        )

        (page.report / "execution_error.txt").write_text(
            detail,
            encoding="utf-8",
        )

        page.capture_error("video", error, detail)
        page.check("Video completed / " + stage, True, False)

        print(
            "Test item retained if created:",
            reference,
        )

    finally:
        page.save_report()

    page.finish()