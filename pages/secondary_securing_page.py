from selenium.webdriver.common.by import By

from pages.primary_securing_page import PrimarySecuringPage


class SecondarySecuringPage(PrimarySecuringPage):
    MENU = (
        By.CSS_SELECTOR,
        "a[ng-click='LoadSecondarySecuring()']",
    )
    ADD = (
        By.CSS_SELECTOR,
        "button[ng-click='FormSecondarySecuring()']",
    )
    HEADER_ADD = (
        By.CSS_SELECTOR,
        "span[ng-click='FormSecondarySecuring()']",
    )
    NAME = (
        By.CSS_SELECTOR,
        "input[ng-model='SecondarySecuring.Name']",
    )
    SEARCH = (
        By.CSS_SELECTOR,
        "input[ng-model='SearchWord']"
        "[ng-keyup*='GetSecondarySecuringSearch()']",
    )
    SEARCH_BUTTON = (
        By.CSS_SELECTOR,
        "button[ng-click='GetSecondarySecuringSearch()']",
    )
    ROWS = (
        By.CSS_SELECTOR,
        "tr[ng-repeat='SecondarySecuring in SecondarySecuringData']",
    )
    PROMPT_ROWS = (
        By.CSS_SELECTOR,
        "div[ng-repeat='prompt in SecondarySecuring.InspectionPrompt']",
    )

    SAVE_SELECTOR = (
        "button[type='submit']"
        "[ng-disabled='SecondarySecuringForm.$invalid']"
    )
    CANCEL_SELECTOR = (
        "button.modern-btn-secondary[data-dismiss='modal']"
    )
    CLOSE_SELECTOR = "button.close[data-dismiss='modal']"
    ADD_PROMPT_SELECTOR = (
        "button[ng-click='AddSCSInspectionPrompt()']"
    )

    DUPLICATE_MESSAGE = "Secondary Securing Already Exist"

    def matching_rows(self, name):
        return [
            row
            for row in self.visible_elements(self.ROWS)
            if row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='SecondarySecuring.Name']",
            ).text.strip() == name
        ]

    def record_id(self, row):
        identity = self.driver.execute_script(
            """
            if (!window.angular) {
                return null;
            }

            const scope = angular.element(arguments[0]).scope();
            const record = scope && scope.SecondarySecuring;

            if (!record || record.Id == null) {
                return null;
            }

            return String(record.Id);
            """,
            row,
        )

        if identity is None or not str(identity).strip():
            raise AssertionError(
                "Could not read Secondary Securing ID. "
                "Edit/Delete stopped for an unidentified record."
            )

        return str(identity)

    def claim_created_record(self, name):
        assert name.startswith("Auto_Secondary_"), (
            f"Unexpected test record name: {name}"
        )

        row = self.wait_for_row(name)
        self.owned_ids.add(self.record_id(row))

    def grid_details(self, name):
        row = self.wait_for_row(name)

        return {
            "name": row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='SecondarySecuring.Name']",
            ).text.strip(),
            "prompts": row.find_element(
                By.CSS_SELECTOR,
                "span[ng-bind='SecondarySecuring.Prompts']",
            ).text.strip(),
        }

    def open_add_form(self, header=False):
        # Use the supplied Add button; header Add HTML was not supplied.
        super().open_add_form(header=False)