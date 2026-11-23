from selenium.webdriver.common.by import By

from pages.primary_securing_page import PrimarySecuringPage


class SafetySecuringPage(PrimarySecuringPage):
    MENU = (
        By.CSS_SELECTOR,
        "a[ng-click='LoadSafetySecuring()']",
    )
    ADD = (
        By.CSS_SELECTOR,
        "button[ng-click='FormSafetySecuring()']",
    )
    NAME = (
        By.CSS_SELECTOR,
        "input[ng-model='SafetySecuring.SSName']",
    )
    SEARCH = (
        By.CSS_SELECTOR,
        "input[ng-model='SearchWord']"
        "[ng-keyup*='GetSafetySecuringSearch()']",
    )
    SEARCH_BUTTON = (
        By.CSS_SELECTOR,
        "button[ng-click='GetSafetySecuringSearch()']",
    )
    ROWS = (
        By.CSS_SELECTOR,
        "tr[ng-repeat='SafetySecuring in SafetySecuringData']",
    )
    PROMPT_ROWS = (
        By.CSS_SELECTOR,
        "div[ng-repeat='prompt in SafetySecuring.InspectionPrompt']",
    )

    # Scoped to the visible Safety modal.
    SAVE_SELECTOR = "button[type='submit']"
    CANCEL_SELECTOR = (
        "button.modern-btn-secondary[data-dismiss='modal']"
    )
    CLOSE_SELECTOR = "button.close[data-dismiss='modal']"
    ADD_PROMPT_SELECTOR = (
        "button[ng-click='AddSSInspectionPrompt()']"
    )

    DUPLICATE_MESSAGE = "Safety Securing Already Exist"

    def open_add_form(self, header=False):
        super().open_add_form(header=False)

    def matching_rows(self, name):
        return [
            row
            for row in self.visible_elements(self.ROWS)
            if row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='SafetySecuring.SSName']",
            ).text.strip() == name
        ]

    def record_id(self, row):
        identity = self.driver.execute_script(
            """
            if (!window.angular) {
                return null;
            }

            const scope = angular.element(arguments[0]).scope();
            const record = scope && scope.SafetySecuring;

            if (!record || record.SSId == null) {
                return null;
            }

            return String(record.SSId);
            """,
            row,
        )

        if identity is None or not str(identity).strip():
            raise AssertionError(
                "Could not read Safety Securing SSId. "
                "Edit/Delete stopped for an unidentified record."
            )

        return str(identity)

    def claim_created_record(self, name):
        assert name.startswith("Auto_Safety_"), (
            f"Unexpected test record name: {name}"
        )

        row = self.wait_for_row(name)
        self.owned_ids.add(self.record_id(row))

    def grid_details(self, name):
        row = self.wait_for_row(name)

        return {
            "name": row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='SafetySecuring.SSName']",
            ).text.strip(),
            "prompts": row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='SafetySecuring.Prompts']",
            ).text.strip(),
        }

    def assert_owned_form(self):
        identity = self.driver.execute_script(
            """
            if (!window.angular) {
                return null;
            }

            const scope = angular.element(arguments[0]).scope();
            const record = scope && scope.SafetySecuring;

            if (!record || record.SSId == null) {
                return null;
            }

            return String(record.SSId);
            """,
            self.visible_field(self.NAME),
        )

        assert identity is not None, (
            "Could not identify the open Safety Securing record."
        )
        assert str(identity) in self.owned_ids, (
            f"Refusing to change an unowned record: {identity}"
        )

    def request_prompt_delete(self, text):
        self.assert_owned_form()
        return super().request_prompt_delete(text)

    def visible_names(self):
        return [
            row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='SafetySecuring.SSName']",
            ).text.strip()
            for row in self.visible_elements(self.ROWS)
        ]

    def duplicate_message_now(self):
        popup = self.popup_now()
        return popup["message"] if popup else None

    def reopen_grid(self):
        # Reload the section, rather than reusing the current form state.
        self.open()