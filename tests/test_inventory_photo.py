"""Focused photo upload/save/reopen/delete verification."""

import base64
import csv
import json
import os
import traceback
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from selenium.webdriver.common.by import By

from pages.item_inventory_page import ItemInventoryPage, happy


class PhotoFlow(ItemInventoryPage):
    def model(self):
        return self.driver.execute_script("""
            let s = angular.element(
                document.querySelector('#brwFile')
            ).scope();

            while (s && !s.ItemFormControls) {
                s = s.$parent;
            }

            if (!s) {
                throw Error('ItemFormControls scope unavailable');
            }

            const f = s.ItemFormControls;

            return {
                reference: f.ReferenceNo,
                photos: (
                    f.Inspection_Item_Pictures || []
                ).map(p => ({
                    PictureId: p.PictureId,
                    Picture: p.Picture,
                    base64Length:
                        typeof p.ImageBase64 === 'string'
                            ? p.ImageBase64.length
                            : 0,
                    base64HasDataPrefix:
                        typeof p.ImageBase64 === 'string'
                        && p.ImageBase64.startsWith('data:')
                }))
            };
        """)

    def write_json(self, name, value):
        (self.report / name).write_text(
            json.dumps(value, indent=2, default=str),
            encoding="utf-8",
        )

    def observe_save(self):
        # Observe the application request without changing its data.
        self.driver.execute_script("""
            if (window.__photoSaveQA) {
                return;
            }

            const state = window.__photoSaveQA = {
                requests: []
            };

            const originalOpen = XMLHttpRequest.prototype.open;
            const originalSend = XMLHttpRequest.prototype.send;

            XMLHttpRequest.prototype.open = function(method, url) {
                this.__photoQAURL = String(url);
                this.__photoQAMethod = String(method);

                return originalOpen.apply(this, arguments);
            };

            XMLHttpRequest.prototype.send = function(body) {
                if (
                    (this.__photoQAURL || '').includes(
                        '/api/RigApi/SaveInspectionItem'
                    )
                ) {
                    const record = {
                        method: this.__photoQAMethod,
                        url: this.__photoQAURL,
                        done: false
                    };

                    try {
                        const form = typeof body === 'string'
                            ? JSON.parse(body)
                            : body;

                        record.reference = form.ReferenceNo;

                        record.photos = (
                            form.Inspection_Item_Pictures || []
                        ).map(p => ({
                            PictureId: p.PictureId,
                            Picture: p.Picture,
                            base64Length:
                                typeof p.ImageBase64 === 'string'
                                    ? p.ImageBase64.length
                                    : 0
                        }));
                    } catch (error) {
                        record.parseError = String(error);
                    }

                    state.requests.push(record);

                    this.addEventListener('loadend', () => {
                        record.status = this.status;
                        record.done = true;

                        try {
                            const response =
                                this.responseType === 'json'
                                    ? this.response
                                    : JSON.parse(this.responseText);

                            record.responseType =
                                Array.isArray(response)
                                    ? 'array'
                                    : typeof response;

                            if (
                                response
                                && typeof response === 'object'
                            ) {
                                record.responseKeys =
                                    Object.keys(response);

                                record.ErrorOccured =
                                    response.ErrorOccured;

                                record.ErrorMessage =
                                    response.ErrorMessage;
                            }
                        } catch (error) {
                            record.responseParseError =
                                String(error);
                        }
                    });
                }

                return originalSend.apply(this, arguments);
            };
        """)

    def save_requests(self):
        return self.driver.execute_script("""
            return window.__photoSaveQA
                ? window.__photoSaveQA.requests
                : [];
        """)

    def save_report(self):
        self.write_json("field_results.json", self.results)

        with (self.report / "field_results.csv").open(
            "w",
            newline="",
            encoding="utf-8-sig",
        ) as stream:
            writer = csv.DictWriter(
                stream,
                fieldnames=[
                    "check",
                    "expected",
                    "actual",
                    "result",
                    "screenshot",
                ],
            )
            writer.writeheader()

            for result in self.results:
                writer.writerow({
                    key: result.get(key, "")
                    for key in writer.fieldnames
                })

        print("Detailed results:", self.report.resolve())

    def check(self, label, expected, actual):
        passed = expected == actual
        screenshot = ""

        if not passed:
            try:
                target = (
                    self.report
                    / f"failure_{len(self.results) + 1}.png"
                )
                self.driver.save_screenshot(str(target))
                screenshot = str(target)
            except Exception:
                pass

        self.results.append({
            "check": label,
            "expected": expected,
            "actual": actual,
            "result": "PASS" if passed else "FAIL",
            "screenshot": screenshot,
        })

        self.write_json("field_results.json", self.results)

        print(
            f"[{'PASS' if passed else 'FAIL'}] {label}: "
            f"expected={expected!r}; actual={actual!r}"
        )

    def slots(self):
        self.tab(False)

        table = self.driver.find_element(
            By.CSS_SELECTOR,
            "#brwFile",
        ).find_element(
            By.XPATH,
            "./ancestor::table[1]",
        )

        result = []

        for remove in table.find_elements(
            By.CSS_SELECTOR,
            self.IMAGE_REMOVE,
        ):
            if not remove.is_displayed():
                continue

            cell = remove.find_element(
                By.XPATH,
                "./ancestor::td[1]",
            )

            images = [
                element
                for element in cell.find_elements(
                    By.TAG_NAME, "img"
                )
                if element.is_displayed()
                and not any(
                    name in (
                        element.get_attribute("src") or ""
                    )
                    for name in (
                        "error-icon.png",
                        "image-add-icon.png",
                    )
                )
            ]

            assert len(images) <= 1, (
                "Photo cell has multiple candidate images; "
                "refusing an ambiguous delete"
            )

            image = images[0] if images else None
            source = (
                image.get_attribute("src") or ""
                if image is not None
                else ""
            )

            loaded = bool(
                image is not None
                and "noimagefound" not in source.lower()
                and self.driver.execute_script(
                    """
                    return arguments[0].complete
                        && arguments[0].naturalWidth > 0;
                    """,
                    image,
                )
            )

            result.append({
                "remove": remove,
                "image": image,
                "src": source,
                "loaded": loaded,
            })

        return result

    def matching_slots(self):
        matches = []

        for slot in self.slots():
            if not slot["loaded"]:
                continue

            try:
                data_url = self.driver.execute_script(
                    """
                    const canvas = document.createElement('canvas');
                    canvas.width = 96;
                    canvas.height = 96;

                    canvas.getContext('2d').drawImage(
                        arguments[0], 0, 0, 96, 96
                    );

                    return canvas.toDataURL('image/png');
                    """,
                    slot["image"],
                )

                data = base64.b64decode(
                    data_url.split(",", 1)[1]
                )

                if self.photo_difference(
                    data,
                    self.test_photo,
                ) <= 15:
                    matches.append(slot)

            except Exception as error:
                raise AssertionError(
                    "Could not compare photo pixels: "
                    + str(error)
                ) from error

        return matches

    def record_slots(self, stage):
        self.write_json(
            f"{stage}_photos.json",
            [
                {
                    "src": slot["src"],
                    "loaded": slot["loaded"],
                }
                for slot in self.slots()
            ],
        )

        self.driver.save_screenshot(
            str(self.report / f"{stage}.png")
        )

    def save_and_reopen(self, reference):
        before = self.model()
        assert before["reference"] == reference, "Wrong item open; Save stopped"
        self.write_json("model_before_save.json", before)

        mark = self.request_mark()
        self.save()
        self.wait_action(mark)

        print(
            "[NOT COVERED] Save request capture unavailable. "
            "Continuing UI Save/reopen photo verification."
        )
        self.write_json(
            "save_observer_not_covered.json",
            {"reason": "Request capture excluded; UI persistence checks remain active"}
        )

        if reference not in self.owned:
            self.claim(reference)

        mark = self.request_mark()
        self.edit(reference)
        self.wait_action(mark)

        actual = self.model()
        self.write_json("model_after_reopen.json", actual)
        self.check("Reopen / correct item", reference, actual["reference"])
        assert actual["reference"] == reference, "Wrong item reopened"

    def delete_matching_photo(self, confirm):
        matches = self.matching_slots()

        assert len(matches) == 1, (
            "Exactly one matching uploaded photo "
            "is required before delete"
        )

        before = len(self.slots())

        self.wait.until(
            lambda _: self.click_element(
                matches[0]["remove"]
            )
        )

        expected = {
            "title": "Are you sure?",
            "message": "Do you want to delete this image?",
        }

        actual = self.popup()

        self.check(
            "Photo delete / confirmation",
            expected,
            actual,
        )

        assert actual == expected, (
            "Unexpected confirmation; deletion stopped"
        )

        mark = self.request_mark()

        self.click(
            ".sweet-alert.visible button."
            + ("confirm" if confirm else "cancel")
        )

        self.wait_action(mark)

        if not confirm:
            self.wait.until(
                lambda _: not self.visible(
                    ".sweet-alert.visible"
                )
            )

            self.check(
                "Photo delete Cancel / matching photo retained",
                1,
                len(self.matching_slots()),
            )
            return

        success = {
            "title": "Deleted!",
            "message": "Your Image has been deleted.",
        }

        self.wait.until(
            lambda _: self.popup() == success,
            message=(
                "Photo delete success response "
                "did not appear"
            ),
        )

        self.check(
            "Photo delete / success",
            success,
            self.popup(),
        )

        self.close_popup()

        self.wait.until(
            lambda _: len(self.slots()) == before - 1,
            message="Selected photo entry did not disappear",
        )

        self.check(
            "Before Save / matching photo absent",
            0,
            len(self.matching_slots()),
        )


def test_inventory_photo_save_delete(driver):
    page = PhotoFlow(driver)
    reference = "QA_Photo_" + uuid4().hex[:10]
    stage = "photo file validation"

    try:
        photo = Path(
            os.environ.get(
                "INVENTORY_TEST_PHOTO",
                str(
                    happy.ROOT
                    / "test_data"
                    / "rig_photo.jpeg"
                ),
            )
        ).resolve()

        assert photo.is_file(), f"Photo missing: {photo}"

        with Image.open(photo) as image:
            image.verify()

        with Image.open(photo) as image:
            assert image.format in {
                "JPEG", "PNG", "BMP", "GIF"
            }, "Use a real JPEG/PNG/BMP/GIF file"

        assert photo.stat().st_size <= 5000000, (
            "Photo exceeds the application "
            "5,000,000-byte limit"
        )

        page.test_photo = photo

        stage = "login and inventory navigation"

        login = happy.LoginPage(driver)
        login.open()
        login.login(
            os.environ["TEST_USERNAME"],
            os.environ["TEST_PASSWORD"],
        )

        page.open_inventory()
        page.observe_save()
        page.reset_filters()

        assert not any(
            row["reference"] == reference
            for row in page.all_rows()
        ), "Reference already exists"

        stage = "create test item"

        page.add()
        page.select("item_type", "LED Floodlight")

        for key in ("zone", "area", "level"):
            page.first_option(key)

        if page.options("standard"):
            page.first_option("standard")

        page.select("condition", "Pass")
        page.select("control", "7 Days")
        page.select("height_unit", "Meter (m)")
        page.select("weight_unit", "Kilogram (kg)")

        for key, value in {
            "reference": reference,
            "drawing": "Drawing_" + reference,
            "serial": "Serial_" + reference,
            "height": "12",
            "weight": "25",
        }.items():
            page.fill(key, value)

        for key in page.CHECKBOXES:
            page.checked(key, True)

        page.tab(True)

        for key in ("primary", "secondary", "safety"):
            page.fill(key, reference + " " + key)

        page.tab(False)

        stage = "upload and preview"
        page.upload(photo)

        stage = "uploaded photo Base64 in Angular model"

        try:
            page.wait.until(
                lambda _: any(
                    entry.get("PictureId") == 0
                    and entry.get("base64Length", 0) > 0
                    for entry in page.model()["photos"]
                ),
                message=(
                    "Preview exists but fresh photo Base64 "
                    "is missing from the Angular model"
                ),
            )
        finally:
            page.write_json(
                "upload_model.json",
                page.model(),
            )

        page.check(
            "Upload / model has fresh photo Base64",
            True,
            any(
                entry.get("PictureId") == 0
                and entry.get("base64Length", 0) > 0
                for entry in page.model()["photos"]
            ),
        )

        page.check(
            "Preview / uploaded photo identity",
            1,
            len(page.matching_slots()),
        )

        assert len(page.matching_slots()) == 1, (
            "Uploaded preview does not match "
            "the supplied photo"
        )

        page.record_slots("before_save")

        stage = "photo persistence after Save"
        page.save_and_reopen(reference)

        try:
            page.wait.until(
                lambda _: len(page.matching_slots()) == 1,
                message=(
                    "Uploaded photo missing or wrong "
                    "after Save and reopen"
                ),
            )
        except Exception:
            try:
                page.record_slots("after_save_failed")
            except Exception:
                pass
            raise

        page.check(
            "Save and reopen / uploaded photo identity",
            1,
            len(page.matching_slots()),
        )

        page.record_slots("after_save")

        stage = "photo delete Cancel"
        page.delete_matching_photo(False)

        stage = "photo delete Confirm and Save"
        page.delete_matching_photo(True)

        page.save_and_reopen(reference)
        page.record_slots("after_delete_save")

        page.check(
            "Delete Save reopen / uploaded photo absent",
            0,
            len(page.matching_slots()),
        )

        page.check(
            "Delete Save reopen / loaded photo count",
            0,
            sum(
                slot["loaded"]
                for slot in page.slots()
            ),
        )

        page.check(
            "Delete Save reopen / photo model empty",
            [],
            page.model()["photos"],
        )

        print(
            "Photo entries after deletion:",
            [
                {
                    "loaded": slot["loaded"],
                    "has_src": bool(slot["src"]),
                }
                for slot in page.slots()
            ],
        )

        if not any(
            result["result"] == "FAIL"
            for result in page.results
        ):
            stage = "remove owned test item"

            page.show_grid()
            page.delete(reference, True)
            page.reset_filters()

            page.check(
                "Owned test item cleanup",
                0,
                sum(
                    row["reference"] == reference
                    for row in page.all_rows()
                ),
            )

    except Exception:
        (page.report / "execution_error.txt").write_text(
            "Stage: "
            + stage
            + "\nReference: "
            + reference
            + "\n"
            + traceback.format_exc(),
            encoding="utf-8",
        )

        page.check(stage + " / completed", True, False)

        try:
            page.write_json(
                "save_requests.json",
                page.save_requests(),
            )
            page.write_json(
                "failure_model.json",
                page.model(),
            )
            page.record_slots("failure")
        except Exception:
            pass

        print(
            "Test item retained for investigation:",
            reference,
        )

    finally:
        page.save_report()

    failures = [
        result
        for result in page.results
        if result["result"] == "FAIL"
    ]

    if failures:
        pytest.fail(
            "Photo verification failures:\n"
            + "\n".join(
                "- " + result["check"]
                for result in failures
            ),
            pytrace=False,
        )