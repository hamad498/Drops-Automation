from copy import deepcopy

from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.by import By

from pages.primary_securing_page import PrimarySecuringPage


class SectionRegisterPage(PrimarySecuringPage):
    EXCEL_MENU = (
        By.XPATH,
        "//a[.//span[normalize-space()='Excel Import']]",
    )
    MENU = (
        By.CSS_SELECTOR,
        "a[ng-click='SchemaView()']",
    )
    ADD = (
        By.CSS_SELECTOR,
        "button[ng-click='OpenCreate()']",
    )
    SEARCH = (
        By.CSS_SELECTOR,
        "input[ng-model='schemaSearch']",
    )
    ROWS = (
        By.CSS_SELECTOR,
        "tr[ng-repeat*='filteredSchemas =']",
    )
    SCHEMA_NAME = (
        By.CSS_SELECTOR,
        "input[ng-model='SchemaControls.Name'][readonly]",
    )
    COLUMN_ROWS = (
        By.CSS_SELECTOR,
        "tr[ng-repeat='col in SchemaControls.Columns track by $index']",
    )
    ADD_COLUMN = (
        By.CSS_SELECTOR,
        "button[ng-click='AddColumn()']",
    )
    SAVE = (
        By.CSS_SELECTOR,
        "button[type='submit'][ng-disabled='Saving']",
    )
    CANCEL = (
        By.CSS_SELECTOR,
        "button[ng-click='OpenList()']",
    )
    ERROR = (
        By.CSS_SELECTOR,
        "[ng-show='ColumnsError']",
    )
    TOAST = (By.ID, "schemaToast")

    DUPLICATE_ERROR = "Column names must be unique."
    BLANK_ERROR = "Each column needs a name."

    def __init__(self, driver):
        super().__init__(driver)
        self.baseline = None
        self.baseline_category = None
        self.test_names = set()

    def wait_idle(self):
        # Wait for the visible loading overlay rather than all
        # application-wide background HTTP requests.
        last_state = {}

        def idle(driver):
            nonlocal last_state

            last_state = driver.execute_script(
                """
                const loaders = Array.from(
                    document.querySelectorAll(".splash-loading")
                ).filter(element => {
                    const style = getComputedStyle(element);

                    return element.getClientRects().length > 0 &&
                        style.display !== "none" &&
                        style.visibility !== "hidden" &&
                        style.visibility !== "collapse" &&
                        style.opacity !== "0";
                });

                return {
                    ready: document.readyState,
                    visibleLoaders: loaders.length
                };
                """
            )

            return (
                last_state["ready"] == "complete"
                and last_state["visibleLoaders"] == 0
            )

        try:
            self.wait.until(
                idle,
                message="Page loading overlay remained visible.",
            )

        except TimeoutException as exc:
            raise AssertionError(
                "Page did not become ready.\n"
                f"Loading state: {last_state!r}\n"
                f"Current URL: {self.driver.current_url}"
            ) from exc

    def open(self):
        self.wait_idle()

        if not self.visible_elements(self.MENU):
            self.click(self.EXCEL_MENU)

        self.click(self.MENU)
        self.wait_for_grid()

    def wait_for_grid(self):
        self.wait.until(
            lambda driver: (
                bool(self.visible_elements(self.ADD))
                and bool(self.visible_elements(self.SEARCH))
                and not self.visible_elements(self.ADD_COLUMN)
            ),
            message="Section Register grid did not open.",
        )

        self.wait_idle()

    def form_visible(self):
        return bool(self.visible_elements(self.ADD_COLUMN))

    def search(self, text):
        self.wait_idle()

        self.enter_text(
            lambda: self.visible_field(self.SEARCH),
            text,
        )

        self.wait_idle()

    def matching_schema_rows(self, category):
        return [
            row
            for row in self.visible_elements(self.ROWS)
            if row.find_element(
                By.CSS_SELECTOR,
                ".schema-name",
            ).text.strip() == category
        ]

    def wait_schema_row(self, category):
        def attempt(driver):
            try:
                rows = self.matching_schema_rows(category)

                if len(rows) > 1:
                    raise AssertionError(
                        f"Multiple schemas match: {category}"
                    )

                return rows[0] if rows else False

            except StaleElementReferenceException:
                return False

        return self.wait.until(
            attempt,
            message=f"Schema not found: {category}",
        )

    def schema_name(self):
        return self.visible_field(
            self.SCHEMA_NAME
        ).get_property("value")

    def edit_schema(self, category):
        self.wait_idle()

        def attempt(driver):
            try:
                rows = self.matching_schema_rows(category)

                if len(rows) > 1:
                    raise AssertionError(
                        f"Multiple schemas match: {category}"
                    )

                if not rows:
                    return False

                self.click_element(
                    rows[0].find_element(
                        By.CSS_SELECTOR,
                        "button[title='Edit Record']",
                    )
                )

                return True

            except self.RETRY_ERRORS:
                return False

        self.wait.until(
            attempt,
            message=f"Could not open schema: {category}",
        )

        def loaded(driver):
            try:
                return (
                    self.form_visible()
                    and self.schema_name() == category
                    and bool(self.column_rows())
                )

            except (
                NoSuchElementException,
                StaleElementReferenceException,
            ):
                return False

        self.wait.until(
            loaded,
            message=f"Schema Edit form did not load: {category}",
        )

        self.wait_idle()

    def column_rows(self):
        return self.visible_elements(self.COLUMN_ROWS)

    @staticmethod
    def normalize_aliases(text):
        return [
            value.strip()
            for value in (text or "").split(",")
            if value.strip()
        ]

    def columns(self):
        result = []

        for row in self.column_rows():
            result.append(
                {
                    "name": row.find_element(
                        By.CSS_SELECTOR,
                        "input[ng-model='col.Name']",
                    ).get_property("value"),
                    "aliases": self.normalize_aliases(
                        row.find_element(
                            By.CSS_SELECTOR,
                            "input[ng-model='col.AliasesText']",
                        ).get_property("value")
                    ),
                    "required": row.find_element(
                        By.CSS_SELECTOR,
                        "input[ng-model='col.Required']",
                    ).is_selected(),
                }
            )

        return result

    def capture_baseline(self):
        current = self.columns()

        assert current, (
            "Existing schema did not load. "
            "No changes or Save will be performed."
        )

        assert all(
            column["name"].strip()
            for column in current
        ), (
            "Existing schema has blank column Names. "
            "No changes or Save will be performed."
        )

        names = [
            column["name"]
            for column in current
        ]

        assert len(names) == len(set(names)), (
            "Existing schema already contains duplicate Names."
        )

        self.baseline = deepcopy(current)
        self.baseline_category = self.schema_name()

        return deepcopy(current)

    def register_test_name(self, name):
        assert name.startswith("Auto_Column_"), name
        assert self.baseline is not None

        assert name not in {
            column["name"]
            for column in self.baseline
        }, "Temporary Name matches an original column."

        self.test_names.add(name)

    def assert_originals_unchanged(self):
        assert self.baseline is not None, (
            "Capture the baseline before modifying the schema."
        )

        assert self.schema_name() == self.baseline_category, (
            "Unexpected schema open. Save blocked."
        )

        current = self.columns()
        original_count = len(self.baseline)

        assert current[:original_count] == self.baseline, (
            "Original columns, aliases, Required flags or order changed. "
            "Save blocked."
        )

        return current

    def assert_valid_save_scope(self):
        current = self.assert_originals_unchanged()
        extras = current[len(self.baseline):]

        assert len(extras) <= 1, (
            "Unexpected extra columns. Save blocked."
        )

        assert all(
            column["name"] in self.test_names
            for column in extras
        ), "Only the registered temporary column may be saved."

    def assert_temporary_index(self, index):
        assert self.baseline is not None

        assert (
            len(self.baseline)
            <= index
            < len(self.column_rows())
        ), "Refusing to modify an original or unavailable column."

    def add_column(self):
        self.assert_originals_unchanged()
        count = len(self.column_rows())

        assert count == len(self.baseline), (
            "A temporary column already exists. "
            "Another will not be added."
        )

        self.click(self.ADD_COLUMN)

        self.wait.until(
            lambda driver: len(self.column_rows()) == count + 1,
            message="New column row did not appear.",
        )

        return count

    def set_column_text(self, index, key, value):
        self.assert_originals_unchanged()
        self.assert_temporary_index(index)

        selectors = {
            "name": "input[ng-model='col.Name']",
            "aliases": "input[ng-model='col.AliasesText']",
        }

        self.enter_text(
            lambda: self.column_rows()[index].find_element(
                By.CSS_SELECTOR,
                selectors[key],
            ),
            value,
        )

    def set_required(self, index, expected):
        self.assert_originals_unchanged()
        self.assert_temporary_index(index)

        def attempt(driver):
            try:
                checkbox = self.column_rows()[index].find_element(
                    By.CSS_SELECTOR,
                    "input[ng-model='col.Required']",
                )

                if checkbox.is_selected() != expected:
                    self.click_element(checkbox)

                checkbox = self.column_rows()[index].find_element(
                    By.CSS_SELECTOR,
                    "input[ng-model='col.Required']",
                )

                return checkbox.is_selected() == expected

            except self.RETRY_ERRORS:
                return False

        self.wait.until(
            attempt,
            message=f"Could not set Required to {expected}.",
        )

    def find_test_column_index(self, name):
        assert name in self.test_names, (
            "Column is not registered as test data."
        )

        matches = [
            index
            for index, column in enumerate(self.columns())
            if column["name"] == name
        ]

        assert len(matches) == 1, (
            f"Expected one temporary column: {name}"
        )

        self.assert_temporary_index(matches[0])

        return matches[0]

    def remove_test_column(self, name):
        self.assert_originals_unchanged()
        index = self.find_test_column_index(name)
        count = len(self.column_rows())

        self.click_element(
            self.column_rows()[index].find_element(
                By.CSS_SELECTOR,
                "button[title='Remove column']",
            )
        )

        self.wait.until(
            lambda driver: len(self.column_rows()) == count - 1,
            message="Temporary column was not removed.",
        )

        self.assert_originals_unchanged()

    def validation_error(self):
        return " ".join(
            element.text.strip()
            for element in self.visible_elements(self.ERROR)
            if element.text.strip()
        )

    def toast_text(self):
        return " ".join(
            element.text.strip()
            for element in self.visible_elements(self.TOAST)
            if element.text.strip()
        )

    def submit_validation(self, expected_message):
        current = self.assert_originals_unchanged()
        extras = current[len(self.baseline):]

        assert len(extras) == 1, (
            "Validation requires exactly one temporary row."
        )

        extra_name = extras[0]["name"]

        original_names = {
            column["name"]
            for column in self.baseline
        }

        assert (
            not extra_name.strip()
            or extra_name in original_names
        ), "Unexpected validation data. Save blocked."

        self.click(self.SAVE)
        self.wait_idle()

        last_error = ""

        def result(driver):
            nonlocal last_error

            try:
                error = self.validation_error()

                if error:
                    last_error = error

                if error == expected_message:
                    return {
                        "status": "validation",
                        "message": error,
                    }

                if (
                    not self.form_visible()
                    and self.visible_elements(self.ADD)
                ):
                    return {
                        "status": "saved",
                        "message": self.toast_text(),
                    }

                return False

            except (
                NoSuchElementException,
                StaleElementReferenceException,
            ):
                return False

        try:
            return self.wait.until(
                result,
                message="Expected column validation did not appear.",
            )

        except TimeoutException:
            return {
                "status": (
                    "validation"
                    if last_error
                    else "no_response"
                ),
                "message": last_error,
            }

    def save_schema(self):
        self.assert_valid_save_scope()
        self.click(self.SAVE)
        self.wait_for_grid()

        toast = self.toast_text()
        print(f"Section/Register Save toast: {toast!r}")

        return toast

    def cancel(self):
        self.wait_idle()
        last_issue = ""
        button_details = []

        def attempt(driver):
            nonlocal last_issue, button_details

            try:
                buttons = driver.find_elements(*self.CANCEL)

                button_details = [
                    {
                        "text": button.text.strip(),
                        "visible": button.is_displayed(),
                        "enabled": button.is_enabled(),
                    }
                    for button in buttons
                ]

                matches = [
                    button
                    for button in buttons
                    if button.is_displayed()
                    and button.is_enabled()
                    and button.text.strip().lower() == "cancel"
                ]

                if len(matches) != 1:
                    last_issue = (
                        "Expected one visible enabled Cancel button; "
                        f"found {len(matches)}."
                    )
                    return False

                self.click_element(matches[0])

                return True

            except self.RETRY_ERRORS as exc:
                last_issue = (
                    f"{type(exc).__name__}: {exc}"
                )
                return False

        try:
            self.wait.until(
                attempt,
                message="Could not click Section Register Cancel.",
            )

        except TimeoutException as exc:
            raise AssertionError(
                "Section Register Cancel failed.\n"
                f"Last issue: {last_issue}\n"
                f"Matching buttons: {button_details!r}"
            ) from exc

        self.wait_for_grid()