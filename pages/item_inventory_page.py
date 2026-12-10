import csv
import importlib.util
import json
import traceback
from collections import Counter
from pathlib import Path
from uuid import uuid4

from selenium.common.exceptions import (
    NoSuchElementException, StaleElementReferenceException,
    ElementClickInterceptedException, ElementNotInteractableException,
    InvalidSessionIdException, TimeoutException, WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select, WebDriverWait

from pages.inventory_extensions import InventoryExtensions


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
    raise ImportError(
        f"Could not load helpers: {SUPPORT}"
    )

happy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(happy)


STABILITY_VERSION = "2026-12-08-grid-reset-v1"


class ItemInventoryPage(
    InventoryExtensions,
    happy.ExcelImportFlow,
):
    SAVE = "button[ng-click='SaveItem()']"
    NAME = "#ddlItemType"

    IMAGE_REMOVE = (
        "img[ng-click='RomoveImage($index)']"
    )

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
            "textarea[ng-model="
            "'ItemFormControls.PrimaryRetention']"
        ),
        "secondary": (
            "textarea[ng-model="
            "'ItemFormControls.SecondaryRetention']"
        ),
        "safety": (
            "textarea[ng-model="
            "'ItemFormControls.Saftey']"
        ),
    }

    CHECKBOXES = {
        "rope": (
            "input[ng-model="
            "'ItemFormControls.RopeAccessRequired']"
        ),
        "dynamic": (
            "input[ng-model="
            "'ItemFormControls.DynamicDropAccess']"
        ),
        "removable": (
            "input[ng-model="
            "'ItemFormControls.CanItemBeRemoved']"
        ),
    }

    DEPENDENTS = {
        "item_type": ("standard",),
        "zone": ("area", "level"),
        "area": ("level",),
    }

    def __init__(self, driver):
        super().__init__(driver)

        self.report = (
            happy.ROOT
            / "reports"
            / f"item_inventory_checks_{uuid4().hex[:12]}"
        )

        self.report.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.owned = set()
        self.owned_notes = set()
        self.extra_blocked = []

    def open_inventory(self):
        client_css = "#txtClient"
        rig_css = "#txtRig"

        view_css = (
            "button[ng-click="
            "'RedirectToAdminOrClient(ClientId,RigId)']"
        )

        def form_visible():
            return bool(
                self.visible(client_css)
                and self.visible(rig_css)
                and self.visible(view_css)
            )

        def landing(_):
            if form_visible():
                return "form"

            if self.visible(
                "input[placeholder='Username']"
            ):
                errors = self.visible(
                    'div[ng-show*="ErrorMessage"]'
                )

                text = " ".join(
                    happy.clean(error.text)
                    for error in errors
                ).strip()

                if text:
                    raise AssertionError(
                        "Login did not succeed: " + text
                    )

                return False

            if self.visible(
                "a[ng-click='Dashboard()']"
            ):
                return "dashboard_link"

            return False

        try:
            state = self.wait.until(
                landing,
                message=(
                    "Login finished without a visible "
                    "Client/Rig form or Dashboard link"
                ),
            )

            if state != "form":
                self.click(
                    "a[ng-click='Dashboard()']"
                )

                self.wait.until(
                    lambda _: form_visible(),
                    message=(
                        "Dashboard did not show the "
                        "Client/Rig selection form"
                    ),
                )

            mark = self.request_mark()

            self.choose(
                client_css,
                happy.CLIENT,
            )
            self.wait_action(mark)

            self.choose(
                rig_css,
                happy.RIG,
            )

            actual_client = happy.clean(
                Select(
                    self.element(client_css)
                ).first_selected_option.text
            )

            actual_rig = happy.clean(
                Select(
                    self.element(rig_css)
                ).first_selected_option.text
            )

            assert actual_client == happy.CLIENT, (
                f"Wrong Client selected: {actual_client}"
            )

            assert actual_rig == happy.RIG, (
                f"Wrong Rig selected: {actual_rig}"
            )

            original = (
                self.driver.current_window_handle
            )

            previous_handles = set(
                self.driver.window_handles
            )

            self.click(view_css)

            def rig_dashboard(_):
                handles = self.driver.window_handles

                candidates = [
                    handle
                    for handle in handles
                    if handle not in previous_handles
                ]

                if original in handles:
                    candidates.append(original)

                for handle in candidates:
                    self.driver.switch_to.window(
                        handle
                    )

                    if self.visible(
                        self.INVENTORY_MENU
                    ):
                        return True

                return False

            self.wait.until(
                rig_dashboard,
                message=(
                    "Selected Rig Dashboard did not appear"
                ),
            )

            self.sidebar_before_open = (
                self.sidebar_count()
            )

            print(
                "Sidebar count before opening inventory: "
                + str(self.sidebar_before_open)
            )

            self.click(self.INVENTORY_MENU)
            self.wait_grid()

        except Exception as error:
            self.capture_error("inventory_navigation", error, traceback.format_exc())
            raise

    @staticmethod
    def json_safe(value):
        if isinstance(value, dict):
            if all(
                isinstance(key, str)
                for key in value
            ):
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
            value,
            (str, int, float, bool),
        ):
            return value

        return str(value)

    def save_report(self):
        safe_results = self.json_safe(
            self.results
        )

        (
            self.report / "field_results.json"
        ).write_text(
            json.dumps(
                safe_results,
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        with (
            self.report / "field_results.csv"
        ).open(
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
                    if isinstance(
                        row.get(field),
                        (dict, list),
                    ):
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
            "Detailed results: "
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

        error_file = (
            self.report / "execution_error.txt"
        )

        if error_file.is_file():
            print("\nEXECUTION ERROR")
            print(
                error_file.read_text(
                    encoding="utf-8"
                )
            )

    def grid_rows(self):
        return self._grid_state()["rows"]


    def empty_grid_visible(self):
        return self._grid_state()["empty"]


    def wait_grid(self):
        last = None
        repeats = 0
        def ready(_):
            nonlocal last, repeats
            try:
                state = self._grid_state()
                snapshot = state["pagination"]
                if state["empty"]:
                    value = ("empty",)
                elif (not snapshot or not state["rows"] or
                      snapshot["CurrentPage"] < 1 or
                      snapshot["TotalPages"] < snapshot["CurrentPage"] or
                      snapshot["TotalRecords"] < len(state["rows"])):
                    last, repeats = None, 0
                    return False
                else:
                    value = (snapshot["CurrentPage"], snapshot["TotalPages"],
                             snapshot["TotalRecords"], tuple(state["signature"]))
                repeats = repeats + 1 if value == last else 1
                last = value
                return snapshot if repeats >= 3 else False
            except (StaleElementReferenceException, NoSuchElementException):
                last, repeats = None, 0
                return False
            except Exception as error:
                self.connection_failed(error)
                raise
        def loaded_and_ready(driver):
            nonlocal last, repeats
            try:
                loaders = driver.find_elements(
                    By.CSS_SELECTOR,
                    ".splash-loading",
                )
                if any(loader.is_displayed() for loader in loaders):
                    last, repeats = None, 0
                    return False
                return ready(driver)
            except StaleElementReferenceException:
                last, repeats = None, 0
                return False

        return WebDriverWait(
            self.driver,
            120,
            poll_frequency=0.5,
        ).until(
            loaded_and_ready,
            message=(
                "Inventory did not finish loading within 120 seconds: "
                "loader active or grid not ready."
            ),
        )


    def pagination_enabled(self, function):
        state = self._grid_state()
        if function == "NextPageItem":
            return state["next"]
        if function == "PreviousPageItem":
            return state["previous"]
        return super().pagination_enabled(function)


    def show_grid(self):
        self.click(self.INVENTORY_MENU)
        self.wait_grid()

    def status(self, value):
        self.grid_select("status", value)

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
        records, visited = [], set()
        while True:
            state = self._grid_state()
            snapshot = state["pagination"]
            if not snapshot:
                self.wait_grid()
                continue
            current = snapshot["CurrentPage"]
            assert current not in visited, "Inventory pagination repeated a page"
            visited.add(current)
            for row in state["records"]:
                values = row["values"]
                assert len(values) >= 7, f"Unexpected inventory row: {values}"
                records.append({"reference": self.first_line(values[2]),
                    "item_type": self.first_line(values[1]), "notes": row["notes"],
                    "cells": [happy.clean(value) for value in values[:-1]], "photo": row["photo"]})
            if not state["next"]:
                return records
            self.change_page("NextPageItem", 1)


    def find_row(self, reference):
        if self.wait_grid()["TotalRecords"] == 0:
            raise NoSuchElementException(
                "Inventory is empty; reference not found: "
                + reference
            )

        while self.pagination_enabled(
            "PreviousPageItem"
        ):
            self.change_page(
                "PreviousPageItem",
                -1,
            )

        while True:
            matches = []

            for row in self.grid_rows():
                cells = row.find_elements(
                    By.XPATH,
                    "./td",
                )

                actual = self.first_line(
                    cells[2].get_attribute(
                        "innerText"
                    ) or ""
                )

                if actual == reference:
                    matches.append(row)

            assert len(matches) <= 1, (
                f"Ambiguous item reference: {reference}"
            )

            if matches:
                return matches[0]

            if not self.pagination_enabled(
                "NextPageItem"
            ):
                raise NoSuchElementException(
                    f"Reference not found: {reference}"
                )

            self.change_page(
                "NextPageItem",
                1,
            )

    def add(self):
        self.click(
            "button[ng-click='LoadInventory()']"
        )
        self.element(self.NAME)

    def tab(self, fastening=False):
        if fastening:
            selector = (
                "a[href='#fasteningMethodTabId']"
            )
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
                    and happy.clean(link.text)
                    != "Item Details"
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
            message=(
                "Could not activate requested item tab."
            ),
        )

        self.wait.until(
            lambda _: bool(
                self.visible(content)
            ),
            message=(
                "Requested item tab fields did not appear."
            ),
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

        element.send_keys(
            Keys.CONTROL,
            "a",
        )
        element.send_keys(Keys.BACKSPACE)

        if value:
            element.send_keys(value)

        element.send_keys(Keys.TAB)

        return self.field(
            key
        ).get_attribute("value")

    def dropdown_snapshot(self, keys):
        selectors = [
            self.SELECTS[key]
            for key in keys
        ]

        return self.driver.execute_script(
            """
            return arguments[0].map(selector => {
                const select = document.querySelector(
                    selector
                );

                if (!select) return null;

                return {
                    selector: selector,
                    value: select.value,
                    disabled: select.disabled,
                    options: Array.from(
                        select.options
                    ).map(option => [
                        option.value,
                        option.textContent.trim(),
                        option.disabled
                    ])
                };
            });
            """,
            selectors,
        )

    def wait_dropdown_refresh(self, keys, existing_requests=()):
        mark = existing_requests if isinstance(existing_requests, int) else None
        last = None
        repeats = 0

        def settled(driver):
            nonlocal last, repeats
            try:
                if any(element.is_displayed() for element in driver.find_elements(
                    By.CSS_SELECTOR, ".splash-loading"
                )):
                    last, repeats = None, 0
                    return False
                if mark is not None:
                    pending = driver.execute_script(
                        """
                        const q=window.__inventoryQA;
                        return q ? q.calls.filter(r=>r.id>arguments[0] && !r.done).length : 0;
                        """, mark,
                    )
                    if pending:
                        last, repeats = None, 0
                        return False
                snapshot = self.dropdown_snapshot(keys)
                if not snapshot or any(item is None for item in snapshot):
                    last, repeats = None, 0
                    return False
                repeats = repeats + 1 if snapshot == last else 1
                last = snapshot
                return snapshot if repeats >= 4 else False
            except (StaleElementReferenceException, NoSuchElementException):
                last, repeats = None, 0
                return False

        try:
            return WebDriverWait(self.driver, 120, poll_frequency=0.5).until(
                settled, message=f"Dependent dropdown requests/loader did not settle: {keys}",
            )
        except TimeoutException:
            self.dropdown_diagnostics("refresh", keys)
            raise


    def options(self, key):
        snapshot = self.dropdown_snapshot(
            (key,)
        )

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
        mark = self.request_mark()
        def perform(driver):
            try:
                element = self.field(key)
                if not element.is_enabled():
                    return False
                options = driver.execute_script(
                    """
                    return Array.from(arguments[0].options).map(o=>({
                        value:o.value,text:o.textContent,disabled:o.disabled
                    }));
                    """, element,
                )
                matches = [o for o in options if not o["disabled"] and happy.clean(o["text"]) == value]
                assert len(matches) <= 1, f"Duplicate option for {key}: {value}"
                if not matches:
                    return False
                Select(element).select_by_value(matches[0]["value"])
                return self.selected(key) == value
            except (StaleElementReferenceException, NoSuchElementException,
                    ElementClickInterceptedException, ElementNotInteractableException):
                return False
        try:
            WebDriverWait(self.driver, 120, poll_frequency=0.5).until(
                perform, message=f"Option unavailable for {key}: {value}",
            )
            self.wait_dropdown_refresh((key,) + self.DEPENDENTS.get(key, ()), mark)
        except TimeoutException:
            self.dropdown_diagnostics("select_" + key, (key,))
            raise


    def first_option(self, key):
        self.wait_dropdown_refresh((key,))
        state = {"options": None, "repeats": 0}
        mark = self.request_mark()
        def choose_current(driver):
            try:
                snapshot = self.dropdown_snapshot((key,))
                if not snapshot or snapshot[0] is None or snapshot[0]["disabled"]:
                    state["options"], state["repeats"] = None, 0
                    return False
                options = [(value, happy.clean(label))
                           for value, label, disabled in snapshot[0]["options"]
                           if not disabled and happy.clean(label)
                           and value not in ("", "?", "? object:null ?")]
                if not options:
                    state["options"], state["repeats"] = None, 0
                    return False
                state["repeats"] = state["repeats"] + 1 if options == state["options"] else 1
                state["options"] = options
                if state["repeats"] < 4:
                    return False
                value, label = options[0]
                Select(self.field(key)).select_by_value(value)
                actual = Select(self.field(key)).first_selected_option
                if actual.get_attribute("value") != value:
                    state["options"], state["repeats"] = None, 0
                    return False
                return {"label": happy.clean(actual.text)}
            except (StaleElementReferenceException, NoSuchElementException,
                    ElementClickInterceptedException, ElementNotInteractableException):
                state["options"], state["repeats"] = None, 0
                return False
        try:
            result = WebDriverWait(self.driver, 120, poll_frequency=0.5).until(
                choose_current, message=f"No selectable option after loading completed: {key}",
            )
            self.wait_dropdown_refresh((key,) + self.DEPENDENTS.get(key, ()), mark)
            return result["label"]
        except TimeoutException:
            self.dropdown_diagnostics("first_" + key, (key,))
            raise


    def selected(self, key):
        return happy.clean(
            self.driver.execute_script(
                """
                const select = arguments[0];

                const option = select.options[
                    select.selectedIndex
                ];

                return option
                    ? option.textContent
                    : '';
                """,
                self.field(key),
            )
        )

    def checked(self, key, value):
        if self.field(key).is_selected() != value:
            self.click(
                self.CHECKBOXES[key]
            )

        return self.field(key).is_selected()

    def enabled(self):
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
                "enabled": states[0]
            }

        return self.wait.until(
            read,
            message=(
                "Could not read item Save disabled state."
            ),
        )["enabled"]

    def details(self):
        self.tab(False)

        result = {
            key: self.field(
                key
            ).get_attribute("value")
            for key in self.INPUTS
            if key not in {
                "primary",
                "secondary",
                "safety",
            }
        }

        result.update(
            {
                key: self.selected(key)
                for key in self.SELECTS
            }
        )

        result.update(
            {
                key: self.field(
                    key
                ).is_selected()
                for key in self.CHECKBOXES
            }
        )

        result["photos"] = len(
            self.visible(self.IMAGE_REMOVE)
        )

        self.tab(True)

        result.update(
            {
                key: self.field(
                    key
                ).get_attribute("value")
                for key in (
                    "primary",
                    "secondary",
                    "safety",
                )
            }
        )

        self.tab(False)
        return result

    def save(self):
        self.tab(False)
        self.click(self.SAVE)

        self.wait.until(
            lambda _: (
                self.visible("#ddlStatus")
                or self.visible(
                    ".sweet-alert.visible"
                )
            ),
            message=(
                "Save returned no grid or popup."
            ),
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
                self.field(
                    "reference"
                ).get_attribute("value")
                == reference
            ),
            message=(
                f"Expected item did not open: {reference}"
            ),
        )

    def upload(self, path):
        self.tab(False)
        path = path.resolve()

        assert path.is_file(), (
            f"Photo missing: {path}"
        )

        def photo_images():
            upload_input = (
                self.driver.find_element(
                    By.CSS_SELECTOR,
                    "input#brwFile[type='file']",
                )
            )

            table = upload_input.find_element(
                By.XPATH,
                "./ancestor::table[1]",
            )

            return [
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

        def source(image):
            return image.get_attribute("src") or ""

        def loaded(image):
            return self.driver.execute_script(
                "return arguments[0].complete && "
                "arguments[0].naturalWidth > 0 && "
                "arguments[0].naturalHeight > 0;",
                image,
            )

        before_images = photo_images()

        before_sources = Counter(
            source(image)
            for image in before_images
        )

        broken_before = [
            source(image)
            for image in before_images
            if not loaded(image)
        ]

        if broken_before:
            self.check(
                "Photo / existing blank or unloaded entries",
                [],
                broken_before,
            )

        before_count = len(
            self.visible(self.IMAGE_REMOVE)
        )

        upload_input = (
            self.driver.find_element(
                By.CSS_SELECTOR,
                "input#brwFile[type='file']",
            )
        )

        upload_input.send_keys(str(path))

        try:
            self.wait.until(
                lambda _: (
                    len(
                        self.visible(
                            self.IMAGE_REMOVE
                        )
                    )
                    == before_count + 1
                ),
                message=(
                    "Upload did not add exactly one "
                    "photo entry."
                ),
            )

            def new_photo_loaded(_):
                remaining = before_sources.copy()
                new_images = []

                for image in photo_images():
                    image_source = source(image)

                    if remaining[image_source] > 0:
                        remaining[image_source] -= 1
                    else:
                        new_images.append(image)

                return (
                    len(new_images) == 1
                    and bool(
                        source(new_images[0])
                    )
                    and loaded(new_images[0])
                )

            self.wait.until(
                new_photo_loaded,
                message=(
                    "Newly uploaded photo did not "
                    "finish loading."
                ),
            )

        except Exception:
            diagnostics = {
                "file": str(path),
                "before_sources": dict(
                    before_sources
                ),
                "before_remove_controls": (
                    before_count
                ),
                "after_remove_controls": len(
                    self.visible(
                        self.IMAGE_REMOVE
                    )
                ),
                "images": [
                    {
                        "src": source(image),
                        "loaded": bool(
                            loaded(image)
                        ),
                    }
                    for image in photo_images()
                ],
            }

            (
                self.report
                / "photo_upload_error.json"
            ).write_text(
                json.dumps(
                    diagnostics,
                    indent=2,
                ),
                encoding="utf-8",
            )

            self.driver.save_screenshot(
                str(
                    self.report
                    / "photo_upload_error.png"
                )
            )

            raise

        self.check(
            "Photo / new upload loaded",
            True,
            True,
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
            "message": (
                "Do you want to delete this image?"
            ),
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
                message=(
                    "Image delete Cancel did not "
                    "close popup."
                ),
            )

            return

        self.click(
            ".sweet-alert.visible button.confirm"
        )

        expected = {
            "title": "Deleted!",
            "message": (
                "Your Image has been deleted."
            ),
        }

        self.wait.until(
            lambda _: self.popup() == expected,
            message=(
                "Image deletion success popup "
                "did not appear."
            ),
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
            message=(
                "Deleted image is still visible."
            ),
        )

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
            message=(
                f"Could not request deletion: {reference}"
            ),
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
                message=(
                    "Item delete Cancel did not "
                    "close popup."
                ),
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
            message=(
                "Item delete confirmation did "
                "not finish."
            ),
        )

        if self.visible(
            ".sweet-alert.visible"
        ):
            actual = self.popup()

            (
                self.report
                / "item_delete_result.json"
            ).write_text(
                json.dumps(
                    actual,
                    indent=2,
                ),
                encoding="utf-8",
            )

            self.close_popup()

        self.wait_grid()
    def check(self, label, expected, actual):
        passed = expected == actual
        result = {"check": label, "expected": expected, "actual": actual,
                  "result": "PASS" if passed else "FAIL", "screenshot": ""}
        self.results.append(result)
        self.checkpoint()
        if not passed:
            target = self.report / f"failure_{len(self.results)}.png"
            if self.safe_screenshot(target):
                result["screenshot"] = str(target)
                self.checkpoint()
        def short(value):
            text = repr(value)
            return text if len(text) <= 350 else text[:350] + "... [full value in report]"
        print(f"[{'PASS' if passed else 'FAIL'}] {label}: "
              f"expected={short(expected)}; actual={short(actual)}")

    def checkpoint(self):
        content = json.dumps(
            self.json_safe(self.results),
            indent=2,
            ensure_ascii=False,
        )
        target = self.report / "field_results.json"

        try:
            target.write_text(content, encoding="utf-8")
        except OSError as error:
            fallback = self.report / (
                "field_results_checkpoint_" + uuid4().hex[:8] + ".json"
            )
            try:
                fallback.write_text(content, encoding="utf-8")
                print("[REPORT WARNING] Checkpoint saved:", fallback)
            except OSError as fallback_error:
                print(
                    "[REPORT WARNING] Results remain in memory:",
                    error,
                    fallback_error,
                )


    def connection_failed(self, error):
        message = str(error).lower()
        fatal = isinstance(error, InvalidSessionIdException) or (
            isinstance(error, WebDriverException) and any(text in message for text in (
                "disconnected", "chrome not reachable", "invalid session id",
                "not connected to devtools"))) or (
            error.__class__.__name__ in {"ReadTimeoutError", "MaxRetryError", "ProtocolError"})
        if fatal:
            self.browser_unavailable = True
        return fatal

    def safe_screenshot(self, path):
        if getattr(self, "browser_unavailable", False):
            return False
        try:
            return bool(self.driver.save_screenshot(str(path)))
        except Exception as error:
            self.connection_failed(error)
            (self.report / "screenshot_error.txt").write_text(
                traceback.format_exc(), encoding="utf-8")
            return False

    def capture_error(self, name, error, detail):
        # Write the original traceback before attempting any browser operation.
        (self.report / f"{name}_error.txt").write_text(detail, encoding="utf-8")
        self.connection_failed(error)
        self.checkpoint()
        if not getattr(self, "browser_unavailable", False):
            self.safe_screenshot(self.report / f"{name}_error.png")
            try:
                (self.report / f"{name}_error.html").write_text(
                    self.driver.page_source, encoding="utf-8")
            except Exception as diagnostic_error:
                self.connection_failed(diagnostic_error)

    def click(self, css):
        def perform(_):
            try:
                for element in self.visible(css):
                    if element.is_enabled() and self.click_element(element):
                        return True
                return False
            except (StaleElementReferenceException, ElementClickInterceptedException,
                    ElementNotInteractableException):
                return False
        try:
            self.wait.until(perform, message=f"Could not click: {css}")
        except TimeoutException as error:
            slug = uuid4().hex[:8]
            self.capture_error("click_" + slug, error, traceback.format_exc())
            try:
                state = self.driver.execute_script("""
                    return Array.from(document.querySelectorAll(arguments[0])).map(e=>{
                        const r=e.getBoundingClientRect();
                        const top=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
                        return {tag:e.tagName,text:e.innerText,disabled:e.disabled,
                            rect:{x:r.x,y:r.y,width:r.width,height:r.height},
                            visible:!!e.getClientRects().length,
                            covering:top?top.outerHTML.slice(0,800):null};
                    });
                """, css)
                (self.report / f"click_{slug}_controls.json").write_text(
                    json.dumps(state, indent=2), encoding="utf-8")
            except Exception:
                pass
            raise

    def grid_table(self):
        tables = self.driver.execute_script(r"""
            const visible=e=>!!e.getClientRects().length && getComputedStyle(e).visibility!=='hidden';
            return Array.from(document.querySelectorAll('#wrapper table')).filter(t=>{
                if(!visible(t)) return false;
                const h=Array.from(t.querySelectorAll('thead th')).map(e=>e.innerText.replace(/\s+/g,' ').trim().toLowerCase());
                return h.includes('item description') && h.includes('location') &&
                    h.includes('condition') && h.some(v=>v.startsWith('item ref id'));
            });
        """)
        if len(tables) != 1:
            raise NoSuchElementException(f"Expected one inventory table; found {len(tables)}")
        return tables[0]

    def _grid_state(self):
        return self.driver.execute_script(r"""
            const t=arguments[0];
            const visible=e=>!!e.getClientRects().length && getComputedStyle(e).visibility!=='hidden';
            const clean=v=>(v||'').replace(/\s+/g,' ').trim();
            const rows=Array.from(t.tBodies).flatMap(b=>Array.from(b.rows))
                .filter(r=>visible(r) && r.cells.length>=5 && !Array.from(r.cells).some(c=>c.hasAttribute('colspan')));
            const empty=!rows.length && Array.from(t.querySelectorAll('td')).some(e=>visible(e) && clean(e.innerText)==='No record found');
            const panel=t.closest('.panel-body');
            if(!panel) throw Error('Inventory panel-body not found');
            const groups=[];
            for(const b of panel.querySelectorAll("button[ng-click='NextPageItem()']")){
                if(!visible(b)) continue;
                let g=b.parentElement;
                while(g && g!==panel && !(g.querySelector("span[ng-bind='CurrentPage']") && g.querySelector("span[ng-bind='TotalRecords']"))) g=g.parentElement;
                if(g && !groups.includes(g)) groups.push(g);
            }
            const counts=groups.map(g=>{
                const out={};
                for(const k of ['CurrentPage','TotalPages','TotalRecords']){
                    const values=Array.from(g.querySelectorAll("span[ng-bind='"+k+"']"))
                        .filter(visible).map(e=>clean(e.textContent).replace(/,/g,''));
                    if(!values.length || values.some(v=>!/^\d+$/.test(v)) || new Set(values).size!==1) return null;
                    out[k]=Number(values[0]);
                }
                return out;
            });
            let pagination=counts.length && counts.every(c=>c && JSON.stringify(c)===JSON.stringify(counts[0]))?counts[0]:null;
            if(empty) pagination={CurrentPage:0,TotalPages:0,TotalRecords:0};
            const records=rows.map(row=>{
                const values=Array.from(row.cells).map(c=>c.innerText||'');
                const badges=Array.from(row.querySelectorAll("a[title='View Notes'] .badge"))
                    .filter(visible).map(e=>clean(e.innerText)).filter(v=>/^\d+$/.test(v));
                if(badges.length>1) throw Error('Ambiguous note badge');
                const image=row.querySelector('img');
                return {values,photo:image?image.src:'',notes:badges.length?Number(badges[0]):0};
            });
            const enabled=fn=>groups.some(g=>Array.from(g.querySelectorAll('button'))
                .some(b=>b.getAttribute('ng-click')===fn+'()' && visible(b) && !b.disabled));
            return {rows,records,empty,pagination,signature:rows.map(r=>clean(r.innerText)),
                    next:enabled('NextPageItem'),previous:enabled('PreviousPageItem')};
        """, self.grid_table())

    def pagination_snapshot(self):
        return self._grid_state()["pagination"]

    def signature(self):
        return tuple(self._grid_state()["signature"])

    def choose(self, css, expected):
        def select_when_ready(driver):
            try:
                for element in self.visible(css):
                    if not element.is_enabled():
                        continue
                    options = driver.execute_script(
                        """
                        return Array.from(arguments[0].options).map(option => ({
                            value: option.value,
                            text: option.textContent,
                            disabled: option.disabled
                        }));
                        """,
                        element,
                    )
                    matches = [option for option in options
                               if not option["disabled"]
                               and happy.clean(option["text"]) == expected]
                    if len(matches) > 1:
                        raise AssertionError(f"Duplicate dropdown option: {expected}")
                    if not matches:
                        continue
                    Select(element).select_by_value(matches[0]["value"])
                    selected = Select(element).first_selected_option.text
                    return happy.clean(selected) == expected
                return False
            except (StaleElementReferenceException, ElementClickInterceptedException,
                    ElementNotInteractableException):
                return False

        try:
            WebDriverWait(self.driver, 120, poll_frequency=0.5).until(
                select_when_ready,
                message=(f"Dropdown {css}: expected option not selectable "
                         f"within 120 seconds: {expected}"),
            )
        except TimeoutException:
            available = []
            try:
                for element in self.visible(css):
                    available.extend(self.driver.execute_script(
                        """
                        return Array.from(arguments[0].options)
                            .map(option => option.textContent.trim());
                        """, element,
                    ))
            except Exception:
                pass
            (self.report / "dropdown_selection_error.json").write_text(
                json.dumps({"selector": css, "expected": expected,
                            "available_options": available}, indent=2),
                encoding="utf-8",
            )
            raise

    def dropdown_diagnostics(self, stage, keys):
        detail = {"stage": stage, "keys": list(keys)}
        try:
            detail["location"] = self.dropdown_snapshot(("zone", "area", "level"))
            detail["requested"] = self.dropdown_snapshot(keys)
            detail["loading"] = any(e.is_displayed() for e in self.driver.find_elements(
                By.CSS_SELECTOR, ".splash-loading"
            ))
        except Exception as error:
            detail["diagnostic_error"] = str(error)
        target = self.report / ("dropdown_" + stage + "_" + uuid4().hex[:8] + ".json")
        target.write_text(json.dumps(detail, indent=2), encoding="utf-8")
        self.safe_screenshot(target.with_suffix(".png"))

    def ensure_location(self):
        # Test-data setup only: never substitutes a PASS for reset assertions.
        self.wait_dropdown_refresh(("zone", "area", "level"))
        current_zone = self.selected("zone")
        zones = self.options("zone")
        ordered_zones = ([current_zone] if current_zone in zones else []) + [
            zone for zone in zones if zone != current_zone
        ]
        attempts = []
        evidence = self.report / ("location_setup_" + uuid4().hex[:8] + ".json")
        def record():
            evidence.write_text(json.dumps(attempts, indent=2), encoding="utf-8")
        for zone in ordered_zones:
            if self.selected("zone") != zone:
                self.select("zone", zone)
            areas = self.options("area")
            current_area = self.selected("area")
            ordered_areas = ([current_area] if current_area in areas else []) + [
                area for area in areas if area != current_area
            ]
            if not areas:
                attempts.append({"zone": zone, "areas": [], "reason": "No selectable Areas after loading"})
                record()
                continue
            for area in ordered_areas:
                if self.selected("area") != area:
                    self.select("area", area)
                levels = self.options("level")
                attempts.append({"zone": zone, "area": area, "levels": levels})
                record()
                if not levels:
                    continue
                if self.selected("level") not in levels:
                    self.select("level", levels[0])
                location = {key: self.selected(key) for key in ("zone", "area", "level")}
                assert all(location.values()), f"Incomplete selected location: {location}"
                print("Location setup selected:", location)
                return location
        self.dropdown_diagnostics("no_complete_location", ("zone", "area", "level"))
        raise AssertionError("No complete selectable Zone -> Area -> Level hierarchy was found. "
                             f"Inspect {evidence}; this is a setup/data failure, not a passing check.")
