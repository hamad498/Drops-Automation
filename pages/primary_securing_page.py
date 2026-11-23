import re

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    StaleElementReferenceException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains

from pages.base_page import BasePage


class PrimarySecuringPage(BasePage):
    SETTINGS = (
        By.XPATH,
        "//a[normalize-space()='Settings']",
    )
    FASTENING_MENU = (
        By.XPATH,
        "//a[normalize-space()='Fastening Method']",
    )
    MENU = (
        By.CSS_SELECTOR,
        "a[ng-click='LoadPrimarySecuring()']",
    )
    ADD = (
        By.CSS_SELECTOR,
        "button[ng-click='FormPrimarySecuring()']",
    )
    HEADER_ADD = (
        By.CSS_SELECTOR,
        "span[ng-click='FormPrimarySecuring()']",
    )
    NAME = (
        By.CSS_SELECTOR,
        "input[ng-model='PrimarySecuring.Name']",
    )
    SEARCH = (
        By.CSS_SELECTOR,
        "input[ng-model='SearchWord']"
        "[ng-keyup*='GetPrimarySecuringSearch()']",
    )
    SEARCH_BUTTON = (
        By.CSS_SELECTOR,
        "button[ng-click='GetPrimarySecuringSearch()']",
    )
    CLEAR_SEARCH = (
        By.CSS_SELECTOR,
        "span[ng-click='OnChangeOfClear()']",
    )
    ROWS = (
        By.CSS_SELECTOR,
        "tr[ng-repeat='primarySecuring in PrimarySecuringData']",
    )

    PROMPT_ROWS = (
        By.CSS_SELECTOR,
        "div[ng-repeat='prompt in PrimarySecuring.InspectionPrompt']",
    )

    SAVE_SELECTOR = (
        "button[type='submit']"
        "[ng-disabled='PrimarySecuringForm.$invalid']"
    )
    CANCEL_SELECTOR = (
        "button.modern-btn-secondary[data-dismiss='modal']"
    )
    CLOSE_SELECTOR = "button.close[data-dismiss='modal']"
    ADD_PROMPT_SELECTOR = (
        "button[ng-click='AddPSInspectionPrompt()']"
    )

    POPUP = (
        By.CSS_SELECTOR,
        ".sweet-alert.visible",
    )
    CONFIRM = (
        By.CSS_SELECTOR,
        ".sweet-alert.visible button.confirm",
    )
    CANCEL_DELETE = (
        By.CSS_SELECTOR,
        ".sweet-alert.visible button.cancel",
    )

    DUPLICATE_MESSAGE = "Primary Securing Already Exist"
    DELETE_MESSAGE = (
        "This record should be permanently deleted "
        "are you sure you want to Delete?"
    )

    RETRY_ERRORS = (
        ElementClickInterceptedException,
        NoSuchElementException,
        StaleElementReferenceException,
    )

    def __init__(self, driver):
        super().__init__(driver)
        self.owned_ids = set()

    def wait_idle(self):
        def idle(driver):
            return driver.execute_script(
                """
                const visible = element =>
                    element.getClientRects().length > 0 &&
                    getComputedStyle(element).visibility !== "hidden";

                if (Array.from(
                    document.querySelectorAll(".splash-loading")
                ).some(visible)) {
                    return false;
                }

                try {
                    const injector = window.angular &&
                        angular.element(document.body).injector();

                    if (injector) {
                        return injector.get("$http")
                            .pendingRequests.length === 0;
                    }
                } catch (error) {}

                return true;
                """
            )

        self.wait.until(idle, message="Page remained busy.")

    def visible_elements(self, locator):
        return [
            element
            for element in self.driver.find_elements(*locator)
            if element.is_displayed()
        ]

    def visible_field(self, locator):
        elements = self.visible_elements(locator)

        if len(elements) != 1:
            raise NoSuchElementException(
                f"Expected one visible element: {locator}; "
                f"found {len(elements)}"
            )

        return elements[0]

    def click_element(self, element):
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block:'center'});",
            element,
        )
        element.click()

    def click(self, locator):
        self.wait_idle()

        def attempt(driver):
            try:
                element = self.visible_field(locator)

                if not element.is_enabled():
                    return False

                self.click_element(element)
                return True
            except self.RETRY_ERRORS:
                return False

        self.wait.until(
            attempt,
            message=f"Could not click: {locator}",
        )

    def open(self):
        self.wait_idle()

        if not self.visible_elements(self.MENU):
            if not self.visible_elements(self.FASTENING_MENU):
                self.click(self.SETTINGS)

            parent = self.wait.until(
                lambda driver: (
                    self.visible_elements(self.FASTENING_MENU)
                    or False
                )
            )[0]

            ActionChains(self.driver).move_to_element(parent).perform()

            if not self.visible_elements(self.MENU):
                self.click(self.FASTENING_MENU)
                ActionChains(self.driver).move_to_element(
                    self.visible_field(self.FASTENING_MENU)
                ).perform()

        self.click(self.MENU)
        self.wait_for_grid()

    def form_visible(self):
        return bool(self.visible_elements(self.NAME))

    def wait_for_grid(self):
        self.wait.until(
            lambda driver: (
                not self.form_visible()
                and bool(self.visible_elements(self.ADD))
                and bool(self.visible_elements(self.SEARCH))
            ),
            message="Primary Securing grid did not appear.",
        )
        self.wait_idle()

    def modal(self):
        return self.visible_field(self.NAME).find_element(
            By.XPATH,
            "./ancestor::div["
            "contains(concat(' ',normalize-space(@class),' '),"
            "' modal ')][1]",
        )

    def modal_click(self, selector):
        self.wait_idle()

        def attempt(driver):
            try:
                buttons = [
                    button
                    for button in self.modal().find_elements(
                        By.CSS_SELECTOR,
                        selector,
                    )
                    if button.is_displayed()
                    and button.is_enabled()
                ]

                if len(buttons) != 1:
                    return False

                self.click_element(buttons[0])
                return True
            except self.RETRY_ERRORS:
                return False

        self.wait.until(
            attempt,
            message=f"Could not click modal button: {selector}",
        )

    def open_add_form(self, header=False):
        self.click(self.HEADER_ADD if header else self.ADD)

        self.wait.until(
            lambda driver: self.form_visible(),
            message="Primary Securing Add form did not open.",
        )
        self.wait_idle()

        self.wait.until(
            lambda driver: self.read_name() == "",
            message="Add form did not have an empty Name.",
        )

    def enter_text(self, find_field, value, verify=True):
        value = str(value)

        def attempt(driver):
            try:
                field = find_field()

                if not field.is_displayed() or not field.is_enabled():
                    return False

                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block:'center'});",
                    field,
                )
                field.send_keys(Keys.CONTROL, "a")
                field.send_keys(Keys.BACKSPACE)

                if value:
                    field.send_keys(value)

                field.send_keys(Keys.TAB)
                actual = find_field().get_property("value")

                return actual == value if verify else True
            except self.RETRY_ERRORS:
                return False

        self.wait.until(
            attempt,
            message=f"Could not enter text: {value!r}",
        )

    def set_name(self, value, verify=True):
        self.enter_text(
            lambda: self.visible_field(self.NAME),
            value,
            verify,
        )

    def read_name(self):
        return self.visible_field(self.NAME).get_property("value")

    def prompt_rows(self):
        return [
            row
            for row in self.modal().find_elements(*self.PROMPT_ROWS)
            if row.is_displayed()
        ]

    def prompt_values(self):
        return [
            row.find_element(
                By.CSS_SELECTOR,
                "input[ng-model='prompt.Prompt']",
            ).get_property("value")
            for row in self.prompt_rows()
        ]

    def set_prompt(self, index, value, verify=True):
        self.enter_text(
            lambda: self.prompt_rows()[index].find_element(
                By.CSS_SELECTOR,
                "input[ng-model='prompt.Prompt']",
            ),
            value,
            verify,
        )

    def add_prompt(self):
        count = len(self.prompt_rows())
        self.modal_click(self.ADD_PROMPT_SELECTOR)

        self.wait.until(
            lambda driver: len(self.prompt_rows()) == count + 1,
            message="New Inspection Prompt did not appear.",
        )

    def form_details(self):
        return {
            "name": self.read_name(),
            "prompts": sorted(self.prompt_values()),
        }

    def save_enabled(self):
        return self.modal().find_element(
            By.CSS_SELECTOR,
            self.SAVE_SELECTOR,
        ).is_enabled()

    def submit(self):
        self.modal_click(self.SAVE_SELECTOR)

        def result(driver):
            popup = self.popup_now()

            if popup:
                return {"status": "popup", **popup}

            if not self.form_visible():
                self.wait_idle()

                popup = self.popup_now()
                if popup:
                    return {"status": "popup", **popup}

                if (
                    not self.form_visible()
                    and self.visible_elements(self.ADD)
                ):
                    return {"status": "saved"}

            return False

        return self.wait.until(
            result,
            message="Save did not return to grid or show a popup.",
        )

    def save(self):
        result = self.submit()

        if result["status"] != "saved":
            raise AssertionError(
                f"Primary Securing Save failed: {result}"
            )

        self.wait_for_grid()

    def close_form(self, cancel=True):
        self.modal_click(
            self.CANCEL_SELECTOR if cancel else self.CLOSE_SELECTOR
        )
        self.wait_for_grid()

    def search(self, value, enter=False):
        self.enter_text(
            lambda: self.visible_field(self.SEARCH),
            value,
        )

        if enter:
            self.visible_field(self.SEARCH).send_keys(Keys.ENTER)
        else:
            self.click(self.SEARCH_BUTTON)

        self.wait_idle()

    def clear_search(self):
        self.click(self.CLEAR_SEARCH)
        self.wait_idle()

        self.wait.until(
            lambda driver: self.visible_field(
                self.SEARCH
            ).get_property("value") == "",
            message="Search did not clear.",
        )

    def matching_rows(self, name):
        return [
            row
            for row in self.visible_elements(self.ROWS)
            if row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='primarySecuring.Name']",
            ).text.strip() == name
        ]

    def record_id(self, row):
        identity = self.driver.execute_script(
            """
            if (!window.angular) {
                return null;
            }

            const scope = angular.element(arguments[0]).scope();
            const record = scope && scope.primarySecuring;

            if (!record || record.Id == null) {
                return null;
            }

            return String(record.Id);
            """,
            row,
        )

        if identity is None or not str(identity).strip():
            raise AssertionError(
                "Could not read Primary Securing ID from Angular scope. "
                "Edit/Delete stopped to avoid changing an unidentified record."
            )

        return str(identity)
        edit = row.find_element(
            By.CSS_SELECTOR,
            "span[title='Edit Record']",
        )
        expression = edit.get_attribute("ng-click") or ""
        match = re.fullmatch(
            r"\s*FormPrimarySecuring\(\s*(\d+)\s*\)\s*",
            expression,
        )

        if not match:
            raise AssertionError(
                f"Could not identify record ID: {expression!r}"
            )

        return match.group(1)

    def wait_for_row(self, name):
        def attempt(driver):
            try:
                rows = self.matching_rows(name)

                if len(rows) > 1:
                    raise AssertionError(
                        f"Multiple records match: {name}"
                    )

                return rows[0] if rows else False
            except StaleElementReferenceException:
                return False

        return self.wait.until(
            attempt,
            message=f"Primary Securing not found: {name}",
        )

    def claim_created_record(self, name):
        assert name.startswith("Auto_Primary_"), name
        row = self.wait_for_row(name)
        self.owned_ids.add(self.record_id(row))

    def grid_details(self, name):
        row = self.wait_for_row(name)

        return {
            "name": row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='primarySecuring.Name']",
            ).text.strip(),
            "prompts": row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='primarySecuring.Prompts']",
            ).text.strip(),
        }

    def row_action(self, name, title):
        def attempt(driver):
            try:
                rows = self.matching_rows(name)

                if len(rows) != 1:
                    return False

                row = rows[0]
                identity = self.record_id(row)

                assert identity in self.owned_ids, (
                    f"Refusing to change unowned record: "
                    f"{name} / {identity}"
                )

                self.click_element(
                    row.find_element(
                        By.CSS_SELECTOR,
                        f"span[title='{title}']",
                    )
                )
                return True
            except self.RETRY_ERRORS:
                return False

        self.wait.until(
            attempt,
            message=f"Could not {title}: {name}",
        )

    def edit(self, name):
        self.row_action(name, "Edit Record")

        self.wait.until(
            lambda driver: self.form_visible(),
            message="Edit form did not open.",
        )
        self.wait_idle()

        self.wait.until(
            lambda driver: self.read_name() == name,
            message="Edit form did not load the expected Name.",
        )

    def popup_now(self):
        try:
            for popup in self.visible_elements(self.POPUP):
                message = popup.find_element(
                    By.TAG_NAME,
                    "p",
                ).text.strip()

                if not message:
                    continue

                return {
                    "title": popup.find_element(
                        By.TAG_NAME,
                        "h2",
                    ).text.strip(),
                    "message": message,
                    "confirmation": any(
                        button.is_displayed()
                        for button in popup.find_elements(
                            By.CSS_SELECTOR,
                            "button.cancel",
                        )
                    ),
                }

            return False
        except self.RETRY_ERRORS:
            return False

    def read_popup(self):
        return self.wait.until(
            lambda driver: self.popup_now(),
            message="Expected popup did not appear.",
        )

    def dismiss_popup(self, cancel=False):
        self.click(
            self.CANCEL_DELETE if cancel else self.CONFIRM
        )

        self.wait.until(
            lambda driver: not self.visible_elements(self.POPUP),
            message="Popup remained open.",
        )
        self.wait_idle()

    def request_prompt_delete(self, text):
        matches = [
            row
            for row in self.prompt_rows()
            if row.find_element(
                By.CSS_SELECTOR,
                "input[ng-model='prompt.Prompt']",
            ).get_property("value") == text
        ]

        assert len(matches) == 1, (
            f"Expected one matching prompt: {text!r}"
        )

        self.click_element(
            matches[0].find_element(
                By.CSS_SELECTOR,
                "button[ng-click='DeleteInspectionPrompt(prompt)']",
            )
        )
        return self.read_popup()

    def request_record_delete(self, name):
        self.row_action(name, "Delete Record")
        return self.read_popup()

    def confirm_delete(self):
        details = self.read_popup()
        assert details["confirmation"], (
            f"Expected delete confirmation: {details}"
        )

        self.click(self.CONFIRM)

        def result(driver):
            popup = self.popup_now()
            if popup and not popup["confirmation"]:
                return popup
            return False

        result = self.wait.until(
            result,
            message="Delete result popup did not appear.",
        )

        self.dismiss_popup()
        return result

    def wait_absent(self, name):
        def attempt(driver):
            try:
                return not self.matching_rows(name)
            except StaleElementReferenceException:
                return False

        self.wait.until(
            attempt,
            message=f"Record still exists: {name}",
        )