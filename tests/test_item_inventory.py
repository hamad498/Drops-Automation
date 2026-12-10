import json
import os
import traceback
from collections import Counter
from pathlib import Path
from uuid import uuid4

from PIL import Image

from pages.item_inventory_page import (
    ItemInventoryPage,
    happy,
)


def test_item_inventory_lifecycle(driver):
    page = ItemInventoryPage(driver)
    token = uuid4().hex[:10]
    reference = f"Auto_Item_{token}"
    blocked = []

    def compare_details(label, expected):
        actual = page.details()

        for key, value in expected.items():
            page.check(
                f"{label} / {key}",
                value,
                actual.get(key),
            )

    def boundary(key, maximum):
        old = page.field(key).get_attribute("value")

        for size in (
            maximum - 1,
            maximum,
            maximum + 1,
        ):
            value = (
                "1" * size
                if key in {"height", "weight"}
                else "X" * size
            )

            page.check(
                f"{key} / input length {size}",
                value[:maximum],
                page.fill(key, value),
            )

        page.fill(key, old)

    def subset(rows):
        return Counter(
            (
                row["reference"],
                row["item_type"],
                tuple(row["cells"]),
                row["photo"],
            )
            for row in rows
            if row["reference"] != reference
        )

    def snapshot_status(value):
        page.status(value)
        rows = page.all_rows()

        page.check(
            f"Filter {value or 'Both'} / rows vs pagination",
            page.wait_grid()["TotalRecords"],
            len(rows),
        )

        return rows

    def presence(value, expected):
        rows = snapshot_status(value)

        page.check(
            f"Filter {value or 'Both'} / own record",
            expected,
            sum(
                row["reference"] == reference
                for row in rows
            ),
        )

        return rows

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

        assert photo.is_file(), (
            f"Rig photograph missing: {photo}"
        )

        with Image.open(photo) as image:
            image.verify()

        with Image.open(photo) as image:
            assert (
                image.width >= 100
                and image.height >= 100
            ), (
                "Use a clear photograph at least "
                f"100x100: {image.size}"
            )

        page.test_photo = photo

        login = happy.LoginPage(driver)
        login.open()
        login.login(
            os.environ["TEST_USERNAME"],
            os.environ["TEST_PASSWORD"],
        )

        page.open_inventory()
        baseline = snapshot_status("")

        assert not any(
            row["reference"] == reference
            for row in baseline
        ), "Reference already exists."

        original_records = subset(baseline)
        baseline_total = len(baseline)

        page.check(
            "Both / sidebar vs pagination",
            page.sidebar_count(),
            page.wait_grid()["TotalRecords"],
        )

        page.add()

        page.check(
            "Empty form / Save disabled",
            False,
            page.enabled(),
        )

        for key in (
            "item_type",
            "zone",
            "area",
            "level",
            "reference",
            "control",
        ):
            page.check(
                f"{key} / required attribute",
                True,
                page.field(key).get_dom_attribute(
                    "required"
                ) is not None,
            )

        page.select("item_type", "LED Floodlight")

        page.check(
            "Missing location/reference/control / Save",
            False,
            page.enabled(),
        )

        page.first_option("zone")

        page.check(
            "Missing area/level/reference/control / Save",
            False,
            page.enabled(),
        )

        page.first_option("area")

        page.check(
            "Missing level/reference/control / Save",
            False,
            page.enabled(),
        )

        page.first_option("level")
        page.fill("reference", reference)

        page.check(
            "Missing Control / Save",
            False,
            page.enabled(),
        )

        page.select("control", "7 Days")
        page.select("condition", "Pass")

        page.check(
            "Required fields complete / Save",
            True,
            page.enabled(),
        )

        page.fill("reference", "   ")

        page.check(
            "Whitespace Reference / Save",
            False,
            page.enabled(),
        )

        page.fill("reference", reference)

        option_sets = {
            "condition": [
                "Pass",
                "Fail",
                "Acceptable",
                "Need Attention",
            ],
            "control": [
                "1 Day",
                "7 Days",
                "30 Days",
                "60 Days",
                "90 Days",
                "180 Days",
                "365 Days",
            ],
            "height_unit": [
                "Millimeter (mm)",
                "Inch (in)",
                "Centimeter (cm)",
                "Foot (ft)",
                "Meter (m)",
            ],
            "weight_unit": [
                "Milligram (mg)",
                "Ounce (oz)",
                "Gram (g)",
                "Pound (lb)",
                "Kilogram (kg)",
                "Ton (t)",
            ],
        }

        for key, options in option_sets.items():
            page.check(
                f"{key} / options",
                options,
                page.options(key),
            )

            for value in options:
                page.select(key, value)

                page.check(
                    f"{key} / select {value}",
                    value,
                    page.selected(key),
                )

        page.select("condition", "Pass")
        page.select("control", "7 Days")

        for key in (
            "reference",
            "drawing",
            "serial",
        ):
            page.check(
                f"{key} / maxlength",
                "50",
                page.field(key).get_dom_attribute(
                    "maxlength"
                ),
            )
            boundary(key, 50)

        for key in ("height", "weight"):
            page.check(
                f"{key} / maxlength",
                "6",
                page.field(key).get_dom_attribute(
                    "maxlength"
                ),
            )

            for value, valid in (
                ("", True),
                ("12", True),
                ("1.25", True),
                ("0", True),
                ("abc", False),
                ("1..2", False),
                ("1e2", False),
            ):
                page.fill(key, value)

                invalid = (
                    "ng-invalid-pattern"
                    in (
                        page.field(key).get_attribute("class")
                        or ""
                    )
                )

                page.check(
                    f"{key} / pattern {value!r}",
                    valid,
                    not invalid,
                )
                page.check(
                    f"{key} / Save for {value!r}",
                    valid,
                    page.enabled(),
                )

            for value in ("-1", "+1"):
                page.fill(key, value)

                print(
                    f"Observed {key}={value!r}: "
                    f"Save enabled={page.enabled()}"
                )

            boundary(key, 6)
            page.fill(key, "12.5")

        zones = page.options("zone")

        if len(zones) > 1:
            current_zone = page.selected("zone")

            other_zone = next(
                value
                for value in zones
                if value != current_zone
            )

            page.select("zone", other_zone)

            page.check(
                "Zone change / Area cleared",
                "",
                page.selected("area"),
            )
            page.check(
                "Zone change / Level cleared",
                "",
                page.selected("level"),
            )
            page.check(
                "Zone change / Save disabled",
                False,
                page.enabled(),
            )

            page.ensure_location()

        else:
            blocked.append(
                "Zone-change reset: second Zone unavailable"
            )

        areas = page.options("area")

        if len(areas) > 1:
            current_area = page.selected("area")

            page.select(
                "area",
                next(
                    value
                    for value in areas
                    if value != current_area
                ),
            )

            page.check(
                "Area change / Level cleared",
                "",
                page.selected("level"),
            )
            page.check(
                "Area change / Save disabled",
                False,
                page.enabled(),
            )

            page.ensure_location()

        else:
            blocked.append(
                "Area-change reset: second Area unavailable"
            )

        if page.options("standard"):
            page.first_option("standard")

        else:
            blocked.append(
                "Standard persistence: selected Item Type "
                "has no Standard options"
            )

        for key in page.CHECKBOXES:
            for value in (True, False, True):
                page.check(
                    f"{key} / toggle {value}",
                    value,
                    page.checked(key, value),
                )

        page.tab(True)

        for key in (
            "primary",
            "secondary",
            "safety",
        ):
            page.check(
                f"{key} / maxlength",
                "2000",
                page.field(key).get_dom_attribute(
                    "maxlength"
                ),
            )

            boundary(key, 2000)
            page.fill(key, "")

            page.check(
                f"{key} / optional empty",
                True,
                page.enabled(),
            )

            page.fill(
                key,
                f"Automation {key} {token}\n"
                "Second inspection line",
            )

        page.tab(False)

        page.fill("drawing", f"Drawing_{token}")
        page.fill("serial", f"Serial_{token}")

        page.upload(photo)

        page.check(
            "Photo / preview count",
            1,
            len(page.visible(page.IMAGE_REMOVE)),
        )

        expected = page.details()

        for key in (*page.INPUTS, *page.SELECTS):
            if (
                key == "standard"
                and not page.options("standard")
            ):
                continue

            page.check(
                "Add / field populated / " + key,
                True,
                bool(expected[key].strip()),
            )

        page.save()
        page.claim(reference)

        presence("Client Added", 1)
        presence("Existing", 0)
        both_rows = presence("", 1)

        page.check(
            "Add / Both count increased by one",
            baseline_total + 1,
            len(both_rows),
        )
        page.check(
            "Add / original records unchanged",
            original_records,
            subset(both_rows),
        )

        page.edit(reference)
        compare_details(
            "Created item reopened",
            expected,
        )

        page.show_grid()
        page.verify_exports(
            reference,
            expected,
            "created",
        )

        page.edit(reference)
        page.image_delete(False)

        page.check(
            "Image delete Cancel / retained",
            1,
            len(page.visible(page.IMAGE_REMOVE)),
        )

        page.image_delete(True)
        expected["photos"] = 0

        page.save()
        page.edit(reference)

        compare_details(
            "Image removal persisted",
            expected,
        )

        page.select("item_type", "1 X Padaye")

        if page.options("standard"):
            page.first_option("standard")

        other_zones = [
            zone
            for zone in page.options("zone")
            if zone != page.selected("zone")
        ]

        if other_zones:
            page.select("zone", other_zones[0])
            page.ensure_location()
            if page.selected("zone") == expected["zone"]:
                blocked.append(
                    "Edit location change: no alternative complete Zone/Area/Level hierarchy available"
                )

        else:
            blocked.append(
                "Edit location change: "
                "no alternative Zone available"
            )

        page.fill(
            "drawing",
            f"EditedDrawing_{token}",
        )
        page.fill(
            "serial",
            f"EditedSerial_{token}",
        )

        page.fill("height", "23")
        page.fill("weight", "32")

        page.select(
            "height_unit",
            "Millimeter (mm)",
        )
        page.select(
            "weight_unit",
            "Ounce (oz)",
        )
        page.select("condition", "Acceptable")
        page.select("control", "30 Days")

        for key in page.CHECKBOXES:
            page.checked(key, False)

        page.upload(photo)
        page.tab(True)

        for key in (
            "primary",
            "secondary",
            "safety",
        ):
            page.fill(
                key,
                f"Edited {key} {token}\n"
                "Updated second line",
            )

        page.tab(False)
        expected = page.details()

        page.save()
        page.edit(reference)

        compare_details(
            "Edited item reopened",
            expected,
        )

        page.show_grid()
        page.verify_exports(
            reference,
            expected,
            "edited",
        )

        page.edit(reference)

        renamed = f"Auto_Item_Edited_{token}"

        assert not any(
            row["reference"] == renamed
            for row in baseline
        ), "Rename target already exists."

        page.fill("reference", renamed)
        expected["reference"] = renamed

        page.save()
        page.claim(renamed)

        old_reference = reference
        reference = renamed

        page.status("")

        page.check(
            "Reference rename / old reference absent",
            0,
            sum(
                row["reference"] == old_reference
                for row in page.all_rows()
            ),
        )

        page.edit(reference)
        compare_details(
            "Reference rename persisted",
            expected,
        )

        page.fill("drawing", "UNSAVED_CHANGE")
        page.checked("dynamic", True)

        page.tab(True)
        page.fill("primary", "UNSAVED_PRIMARY")

        page.show_grid()
        page.edit(reference)

        compare_details(
            "Unsaved changes discarded",
            expected,
        )

        page.show_grid()

        page.phase(
            "Notes lifecycle",
            lambda: page.verify_notes(reference),
        )

        if not page.recover_grid():
            raise AssertionError(
                "Cannot safely return to inventory "
                "after Notes checks"
            )

        page.phase(
            "Filter combinations",
            lambda: page.verify_filters(reference),
        )

        if not page.recover_grid():
            raise AssertionError(
                "Cannot safely return to inventory "
                "after filters"
            )

        if page.owned_notes:
            page.phase(
                "Owned Notes cleanup",
                lambda: page.remove_owned_notes(reference),
            )

        if not page.recover_grid():
            raise AssertionError(
                "Cannot safely return to inventory "
                "before item delete"
            )

        page.delete(reference, False)
        presence("Client Added", 1)

        page.delete(reference, True)
        presence("Client Added", 0)
        presence("Existing", 0)

        final_rows = presence("", 0)

        page.check(
            "Delete / original Both count restored",
            baseline_total,
            len(final_rows),
        )
        page.check(
            "Delete / original records unchanged",
            original_records,
            subset(final_rows),
        )
        page.check(
            "Final Both / sidebar vs pagination",
            page.sidebar_count(),
            page.wait_grid()["TotalRecords"],
        )

    except Exception as error:
        detail = traceback.format_exc()
        (page.report / "execution_error.txt").write_text(detail, encoding="utf-8")
        page.capture_error("lifecycle", error, detail)
        page.check("Lifecycle completed", True, False)

    finally:
        blocked.append(
            "PDF all-record field comparison and "
            "per-page header repetition remain pending; "
            "current PDF checks cover totals, selected "
            "header values and the owned item"
        )

        blocked.extend(
            [
                (
                    "Photo oversized/invalid/multiple cases remain pending; "
                    "handler allows JPEG/PNG/BMP/GIF and up to 5,000,000 bytes"
                ),
                (
                    "Portal duplicate Reference No rule and "
                    "cross-job isolation: not specified"
                ),
            ]
        )

        blocked.extend(page.extra_blocked)

        (
            page.report / "blocked_checks.json"
        ).write_text(
            json.dumps(blocked, indent=2),
            encoding="utf-8",
        )

        for reason in blocked:
            print(f"[NOT COVERED] {reason}")

        page.save_report()

    page.finish()