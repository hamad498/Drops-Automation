import csv
import importlib.util
import json
from pathlib import Path
from uuid import uuid4

from selenium.common.exceptions import NoSuchElementException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select


SUPPORT = (
    Path(__file__).resolve().parents[1]
    / "tests"
    / "test_excel_import.py"
)

SPEC = importlib.util.spec_from_file_location(
    "inventory_support",
    SUPPORT,
)

if SPEC is None or SPEC.loader is None:
    raise ImportError(f"Could not load helpers: {SUPPORT}")

happy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(happy)


class ItemInventoryPage(happy.ExcelImportFlow):
    SAVE = "button[ng-click='SaveItem()']"
    NAME = "#ddlItemType"
    IMAGE_REMOVE = "img[ng-click='RomoveImage($index)']"

    SELECTS = {
        "item_type": "#ddlItemType",
        "standard": "#ddlStandard",
        "zone": "#ddlZone",
        "area": "#ddlArea",
        "level": "#ddlLevel",
        "condition": "#ddlCondition",
        "control": "#ddlControl",
        "height_unit": "#HeightUnitId",
        "weight_unit": "#WeightUnitId",
    }

    INPUTS = {
        "reference": "#txtItemId",
        "drawing": "#txtDrawingRefNo",
        "serial": "#txtSerialnumber",
        "height": "#txtHeight",
        "weight": "#txtWeight",
        "primary": (
            "textarea[ng-model='ItemFormControls.PrimaryRetention']"
        ),
        "secondary": (
            "textarea[ng-model='ItemFormControls.SecondaryRetention']"
        ),
        "safety": (
            "textarea[ng-model='ItemFormControls.Saftey']"
        ),
    }

    CHECKBOXES = {
        "rope": (
            "input[ng-model='ItemFormControls.RopeAccessRequired']"
        ),
        "dynamic": (
            "input[ng-model='ItemFormControls.DynamicDropAccess']"
        ),
        "removable": (
            "input[ng-model='ItemFormControls.CanItemBeRemoved']"
        ),
    }

    DEPENDENTS = {
        "item_type": ("standard",),
        "zone": ("area", "level"),
        "area": ("level",),
    }

    def __init__(self, driver):
        super().__init__(driver)

        self.report = happy.ROOT / "reports" / (
            f"item_inventory_checks_{uuid4().hex[:12]}"
        )
        self.report.mkdir(parents=True, exist_ok=True)

        self.owned = set()

    # ---------------- Reporting ----------------

    @staticmethod
    def json_safe(value):
        if isinstance(value, dict):
            if all(isinstance(key, str) for key in value):
                return {
                    key: ItemInventoryPage.json_safe(item)
                    for key, item in value.items()
                }

            return {
                "entries": [
                    {
                        "key": ItemInventoryPage.json_safe(key),
                        "value": ItemInventoryPage.json_safe(item),
                    }
                    for key, item in value.items()
                ]
            }

        if isinstance(value, (list, tuple)):
            return [
                ItemInventoryPage.json_safe(item)
                for item in value
            ]

        if isinstance(value, set):
            return [
                ItemInventoryPage.json_safe(item)
                for item in sorted(value, key=str)
            ]

        if value is None or isinstance(
            value, (str, int, float, bool)
        ):
            return value

        return str(value)

    def save_report(self):
        safe_results = self.json_safe(self.results)

        (self.report / "field_results.json").write_text(
            json.dumps(
                safe_results,
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        with (self.report / "field_results.csv").open(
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
                    "screenshot",
                ],
                extrasaction="ignore",
            )
            writer.writeheader()

            for result in safe_results:
                row = dict(result)

                for field in ("expected", "actual"):
                    if isinstance(row.get(field), (dict, list)):
                        row[field] = json.dumps(
                            row[field],
                            ensure_ascii=False,
                        )

                writer.writerow(row)

        failures = [
            result
            for result in self.results
            if result["result"] == "FAIL"
        ]

        print(
            "\nCollected Item Inventory checks: "
            f"{len(self.results) - len(failures)} passed; "
            f"{len(failures)} failed."
        )
        print(
            f"Detailed results: "
            f"{self.report / 'field_results.csv'}"
        )

        if failures:
            print("\nFAILED CHECKS")

            for result in failures:
                print(
                    f"- {result['check']}: "
                    f"expected={result['expected']!r}; "
                    f"actual={result['actual']!r}"
                )

        error_file = self.report / "execution_error.txt"

        if error_file.is_file():
            print("\nEXECUTION ERROR")
            print(error_file.read_text(encoding="utf-8"))

    # ---------------- Grid / empty results ----------------

    def grid_rows(self):
        records = []

        for row in self.grid_table().find_elements(
            By.XPATH,
            "./tbody/tr",
        ):
            if not row.is_displayed():
                continue

            cells = row.find_elements(By.XPATH, "./td")

            if len(cells) < 5:
                continue

            if row.find_elements(By.XPATH, "./td[@colspan]"):
                continue

            records.append(row)

        return records

    def empty_grid_visible(self):
        messages = self.grid_table().find_elements(
            By.XPATH,
            ".//td[normalize-space()='No record found']",
        )

        return (
            any(message.is_displayed() for message in messages)
            and not self.grid_rows()
        )

    def wait_grid(self):
        state = {
            "value": None,
            "repeats": 0,
        }

        def ready(_):
            # Empty result is explicitly displayed by the portal.
            # Pagination is absent in this state.
            if self.empty_grid_visible():
                snapshot = {
                    "CurrentPage": 0,
                    "TotalPages": 0,
                    "TotalRecords": 0,
                }
                value = ("empty",)

            else:
                rows = self.grid_rows()

                if not rows:
                    state["value"] = None
                    state["repeats"] = 0
                    return False

                snapshot = self.pagination_snapshot()

                if (
                    not snapshot
                    or snapshot["TotalRecords"] <= 0
                    or snapshot["CurrentPage"] < 1
                ):
                    state["value"] = None
                    state["repeats"] = 0
                    return False

                value = (
                    snapshot["CurrentPage"],
                    snapshot["TotalRecords"],
                    self.signature(),
                )

            if value == state["value"]:
                state["repeats"] += 1
            else:
                state["value"] = value
                state["repeats"] = 1

            return (
                snapshot
                if state["repeats"] >= 3
                else False
            )

        return self.wait.until(
            ready,
            message="Inventory grid did not settle.",
        )

    def pagination_enabled(self, function):
        if self.empty_grid_visible():
            return False

        return super().pagination_enabled(function)

    def show_grid(self):
        self.click(self.INVENTORY_MENU)
        self.wait_grid()

    def status(self, value):
        Select(
            self.element("#ddlStatus")
        ).select_by_value(value)

        self.wait_grid()

    @staticmethod
    def first_line(value):
        return next(
            (
                happy.clean(line)
                for line in value.splitlines()
                if happy.clean(line)
            ),
            "",
        )

    def all_rows(self):
        if self.wait_grid()["TotalRecords"] == 0:
            return []

        while self.pagination_enabled("PreviousPageItem"):
            self.change_page("PreviousPageItem", -1)

        records = []
        visited = set()

        while True:
            current = self.page_number()

            assert current not in visited, (
                "Inventory pagination repeated a page."
            )
            visited.add(current)

            for row in self.grid_rows():
                cells = row.find_elements(By.XPATH, "./td")

                values = [
                    cell.get_attribute("innerText") or ""
                    for cell in cells
                ]

                assert len(values) >= 7, (
                    f"Unexpected inventory row: {values}"
                )

                images = row.find_elements(By.TAG_NAME, "img")

                records.append({
                    "reference": self.first_line(values[2]),
                    "item_type": self.first_line(values[1]),
                    "cells": [
                        happy.clean(value)
                        for value in values[:-1]
                    ],
                    "photo": (
                        images[0].get_attribute("src")
                        if images else ""
                    ),
                })

            if not self.pagination_enabled("NextPageItem"):
                return records

            self.change_page("NextPageItem", 1)

    def find_row(self, reference):
        if self.wait_grid()["TotalRecords"] == 0:
            raise NoSuchElementException(
                f"Inventory is empty; reference not found: {reference}"
            )

        while self.pagination_enabled("PreviousPageItem"):
            self.change_page("PreviousPageItem", -1)

        while True:
            matches = []

            for row in self.grid_rows():
                cells = row.find_elements(By.XPATH, "./td")

                actual = self.first_line(
                    cells[2].get_attribute("innerText") or ""
                )

                if actual == reference:
                    matches.append(row)

            assert len(matches) <= 1, (
                f"Ambiguous item reference: {reference}"
            )

            if matches:
                return matches[0]

            if not self.pagination_enabled("NextPageItem"):
                raise NoSuchElementException(
                    f"Reference not found: {reference}"
                )

            self.change_page("NextPageItem", 1)

    # ---------------- Tabs / form fields ----------------

    def add(self):
        self.click("button[ng-click='LoadInventory()']")
        self.element(self.NAME)

    def tab(self, fastening=False):
        if fastening:
            selector = "a[href='#fasteningMethodTabId']"
            content = self.INPUTS["primary"]
        else:
            selector = (
                "a[data-toggle='tab']:not("
                "[href='#fasteningMethodTabId'])"
            )
            content = self.NAME

        if self.visible(content):
            return

        def activate(_):
            for link in self.visible(selector):
                if not link.is_enabled():
                    continue

                if (
                    not fastening
                    and happy.clean(link.text) != "Item Details"
                ):
                    continue

                self.driver.execute_script(
                    "arguments[0].scrollIntoView("
                    "{block:'center',inline:'nearest'});",
                    link,
                )

                link.send_keys(Keys.ENTER)
                return True

            return False

        self.wait.until(
            activate,
            message="Could not activate requested item tab.",
        )

        self.wait.until(
            lambda _: bool(self.visible(content)),
            message="Requested item tab fields did not appear.",
        )

    def field(self, key):
        selector = (
            self.INPUTS.get(key)
            or self.SELECTS.get(key)
            or self.CHECKBOXES[key]
        )
        return self.element(selector)

    def fill(self, key, value):
        element = self.field(key)

        element.send_keys(Keys.CONTROL, "a")
        element.send_keys(Keys.BACKSPACE)

        if value:
            element.send_keys(value)

        element.send_keys(Keys.TAB)

        return self.field(key).get_attribute("value")

    def dropdown_snapshot(self, keys):
        selectors = [
            self.SELECTS[key]
            for key in keys
        ]

        return self.driver.execute_script(
            """
            return arguments[0].map(selector => {
                const select = document.querySelector(selector);

                if (!select) return null;

                return {
                    selector: selector,
                    value: select.value,
                    disabled: select.disabled,
                    options: Array.from(select.options).map(
                        option => [
                            option.value,
                            option.textContent.trim(),
                            option.disabled
                        ]
                    )
                };
            });
            """,
            selectors,
        )

    def wait_dropdown_refresh(self, keys, existing_requests=()):
        state = {
            "snapshot": None,
            "repeats": 0,
        }

        def settled(_):
            snapshot = self.dropdown_snapshot(keys)

            if not snapshot or any(
                item is None for item in snapshot
            ):
                state["snapshot"] = None
                state["repeats"] = 0
                return False

            if snapshot == state["snapshot"]:
                state["repeats"] += 1
            else:
                state["snapshot"] = snapshot
                state["repeats"] = 1

            return state["repeats"] >= 4

        self.wait.until(
            settled,
            message=f"Dropdown DOM did not settle: {keys}",
        )

    def options(self, key):
        snapshot = self.dropdown_snapshot((key,))

        if not snapshot or snapshot[0] is None:
            return []

        return [
            happy.clean(label)
            for value, label, disabled
            in snapshot[0]["options"]
            if not disabled
            and happy.clean(label)
            and value not in (
                "",
                "?",
                "? object:null ?",
            )
        ]

    def select(self, key, value):
        def perform(_):
            element = self.field(key)

            current_options = self.driver.execute_script(
                """
                return Array.from(arguments[0].options).map(
                    option => ({
                        value: option.value,
                        text: option.textContent,
                        disabled: option.disabled
                    })
                );
                """,
                element,
            )

            matches = [
                option
                for option in current_options
                if not option["disabled"]
                and happy.clean(option["text"]) == value
            ]

            if len(matches) != 1:
                return False

            Select(element).select_by_value(
                matches[0]["value"]
            )

            return self.selected(key) == value

        self.wait.until(
            perform,
            message=f"Option unavailable for {key}: {value}",
        )

        if key in self.DEPENDENTS:
            self.wait_dropdown_refresh(
                self.DEPENDENTS[key]
            )

    def first_option(self, key):
        state = {
            "options": None,
            "repeats": 0,
        }

        def choose_current(_):
            snapshot = self.dropdown_snapshot((key,))

            if not snapshot or snapshot[0] is None:
                return False

            options = [
                (value, happy.clean(label))
                for value, label, disabled
                in snapshot[0]["options"]
                if not disabled
                and happy.clean(label)
                and value not in (
                    "",
                    "?",
                    "? object:null ?",
                )
            ]

            if not options:
                state["options"] = None
                state["repeats"] = 0
                return False

            if options == state["options"]:
                state["repeats"] += 1
            else:
                state["options"] = options
                state["repeats"] = 1

            if state["repeats"] < 4:
                return False

            value, label = options[0]

            Select(
                self.field(key)
            ).select_by_value(value)

            actual = Select(
                self.field(key)
            ).first_selected_option

            if actual.get_attribute("value") != value:
                state["options"] = None
                state["repeats"] = 0
                return False

            return {
                "label": happy.clean(actual.text),
            }

        result = self.wait.until(
            choose_current,
            message=f"No stable selectable option: {key}",
        )

        if key in self.DEPENDENTS:
            self.wait_dropdown_refresh(
                self.DEPENDENTS[key]
            )

        return result["label"]

    def selected(self, key):
        return happy.clean(
            self.driver.execute_script(
                """
                const select = arguments[0];
                const option = select.options[select.selectedIndex];

                return option ? option.textContent : '';
                """,
                self.field(key),
            )
        )

    def checked(self, key, value):
        if self.field(key).is_selected() != value:
            self.click(self.CHECKBOXES[key])

        return self.field(key).is_selected()

    def enabled(self):
        # Save may be hidden on the Fastening Method tab.
        def read(_):
            buttons = self.driver.find_elements(
                By.CSS_SELECTOR,
                self.SAVE,
            )

            if not buttons:
                return False

            states = [
                button.is_enabled()
                for button in buttons
            ]

            if len(set(states)) != 1:
                return False

            return {
                "enabled": states[0],
            }

        return self.wait.until(
            read,
            message="Could not read item Save disabled state.",
        )["enabled"]

    def details(self):
        self.tab(False)

        result = {
            key: self.field(key).get_attribute("value")
            for key in self.INPUTS
            if key not in {
                "primary",
                "secondary",
                "safety",
            }
        }

        result.update({
            key: self.selected(key)
            for key in self.SELECTS
        })

        result.update({
            key: self.field(key).is_selected()
            for key in self.CHECKBOXES
        })

        result["photos"] = len(
            self.visible(self.IMAGE_REMOVE)
        )

        self.tab(True)

        result.update({
            key: self.field(key).get_attribute("value")
            for key in (
                "primary",
                "secondary",
                "safety",
            )
        })

        self.tab(False)
        return result

    # ---------------- Save / record ownership ----------------

    def save(self):
        self.tab(False)
        self.click(self.SAVE)

        self.wait.until(
            lambda _: (
                self.visible("#ddlStatus")
                or self.visible(".sweet-alert.visible")
            ),
            message="Save returned no grid or popup.",
        )

        if self.visible(".sweet-alert.visible"):
            actual = self.popup()

            self.check(
                "Save / unexpected popup",
                "grid without popup",
                actual,
            )

            raise AssertionError(
                f"Item save returned a popup: {actual}"
            )

        self.wait_grid()

    def claim(self, reference):
        self.status("")

        matching = sum(
            row["reference"] == reference
            for row in self.all_rows()
        )

        assert matching == 1, (
            "Created reference missing/ambiguous: "
            f"{reference}; matches={matching}"
        )

        self.owned.add(reference)

    def edit(self, reference):
        assert reference in self.owned, (
            "Edit blocked: reference not owned by this run."
        )

        self.status("")
        row = self.find_row(reference)

        button = row.find_element(
            By.CSS_SELECTOR,
            "[title='Edit Record']",
        )

        self.wait.until(
            lambda _: self.click_element(button),
            message=f"Could not edit: {reference}",
        )

        self.wait.until(
            lambda _: (
                self.field("reference").get_attribute("value")
                == reference
            ),
            message=f"Expected item did not open: {reference}",
        )

    # ---------------- Images ----------------

    def upload(self, path):
        self.tab(False)

        before = len(
            self.visible(self.IMAGE_REMOVE)
        )

        inputs = self.driver.find_elements(
            By.CSS_SELECTOR,
            "input#brwFile[type='file']",
        )

        assert len(inputs) == 1, (
            "Photo input missing or ambiguous."
        )

        inputs[0].send_keys(
            str(path.resolve())
        )

        self.wait.until(
            lambda _: (
                len(self.visible(self.IMAGE_REMOVE))
                == before + 1
            ),
            message="Uploaded photo preview did not appear.",
        )

        def loaded(_):
            table = self.driver.find_element(
                By.CSS_SELECTOR,
                "#brwFile",
            ).find_element(
                By.XPATH,
                "./ancestor::table[1]",
            )

            images = [
                image
                for image in table.find_elements(
                    By.TAG_NAME,
                    "img",
                )
                if image.is_displayed()
                and not any(
                    icon in (
                        image.get_attribute("src") or ""
                    )
                    for icon in (
                        "image-add-icon.png",
                        "error-icon.png",
                    )
                )
            ]

            return bool(images) and all(
                self.driver.execute_script(
                    "return arguments[0].complete && "
                    "arguments[0].naturalWidth > 0;",
                    image,
                )
                for image in images
            )

        self.wait.until(
            loaded,
            message="Uploaded photo did not finish loading.",
        )

    def image_delete(self, confirm):
        self.tab(False)

        reference = self.field(
            "reference"
        ).get_attribute("value")

        assert reference in self.owned, (
            "Image delete blocked: item not owned."
        )

        self.click(self.IMAGE_REMOVE)

        expected = {
            "title": "Are you sure?",
            "message": "Do you want to delete this image?",
        }

        actual = self.popup()

        self.check(
            "Image delete / confirmation",
            expected,
            actual,
        )

        assert actual == expected, (
            "Unexpected image delete confirmation."
        )

        if not confirm:
            self.click(
                ".sweet-alert.visible button.cancel"
            )

            self.wait.until(
                lambda _: not self.visible(
                    ".sweet-alert.visible"
                ),
                message="Image delete Cancel did not close popup.",
            )

            return

        self.click(
            ".sweet-alert.visible button.confirm"
        )

        expected = {
            "title": "Deleted!",
            "message": "Your Image has been deleted.",
        }

        self.wait.until(
            lambda _: self.popup() == expected,
            message="Image deletion success popup did not appear.",
        )

        self.check(
            "Image delete / result",
            expected,
            self.popup(),
        )

        self.close_popup()

        self.wait.until(
            lambda _: not self.visible(
                self.IMAGE_REMOVE
            ),
            message="Deleted image is still visible.",
        )

    # ---------------- Delete owned item ----------------

    def delete(self, reference, confirm):
        assert reference in self.owned, (
            "Delete blocked: item not owned by this run."
        )

        self.status("")
        row = self.find_row(reference)

        button = row.find_element(
            By.CSS_SELECTOR,
            "[title='Delete Record']",
        )

        self.wait.until(
            lambda _: self.click_element(button),
            message=f"Could not request deletion: {reference}",
        )

        expected = (
            "This record should be permanently deleted "
            "are you sure you want to Delete?"
        )

        actual = self.popup()

        self.check(
            "Item delete / confirmation",
            expected,
            actual["message"],
        )

        assert actual["message"] == expected, (
            "Unexpected item delete confirmation."
        )

        if not confirm:
            self.click(
                ".sweet-alert.visible button.cancel"
            )

            self.wait.until(
                lambda _: not self.visible(
                    ".sweet-alert.visible"
                ),
                message="Item delete Cancel did not close popup.",
            )

            self.wait_grid()
            return

        self.click(
            ".sweet-alert.visible button.confirm"
        )

        self.wait.until(
            lambda _: not self.visible(
                ".sweet-alert.visible button.cancel"
            ),
            message="Item delete confirmation did not finish.",
        )

        if self.visible(".sweet-alert.visible"):
            actual = self.popup()

            (
                self.report / "item_delete_result.json"
            ).write_text(
                json.dumps(actual, indent=2),
                encoding="utf-8",
            )

            self.close_popup()

        self.wait_grid()