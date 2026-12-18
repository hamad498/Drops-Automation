"""Corrective Actions Dashboard page (rig side).

Builds on CorrectiveActionsPage (registers, chart_table, chart_counts,
open_ca_dashboard) and adds the chart interactions:
    chart_marks   bars / pie slices of a card's chart
    hover_mark    hover a bar/slice and read its tooltip
    click_mark    click a bar/slice and report what opened
                  ('register', 'popup', 'window', 'url' or 'none')
"""

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

from pages.corrective_actions_page import CorrectiveActionsPage, clean


class CADashboardPage(CorrectiveActionsPage):
    # ---------------- chart marks: hover (tooltip) and click ----------------
    # JS that finds the chart box of a card title (same rule as chart_table).
    CHART_BOX_JS = """
        const want = arguments[0].toLowerCase(), css = arguments[1];
        const t = e => e.textContent.replace(/\\s+/g, ' ').trim();
        const shown = e => e.getClientRects().length > 0;
        let box = null;
        for (const head of Array.from(document.querySelectorAll('body *'))) {
          if (!shown(head) || head.children.length
              || t(head).toLowerCase() !== want) continue;
          let up = head;
          for (let i = 0; i < 6 && up && !box; i++) {
            up = up.parentElement;
            if (up && up.querySelector(css) && up.querySelector('svg')) box = up;
          }
          if (box) break;
        }
    """
    KNOWN_BUGS = {
        **CorrectiveActionsPage.KNOWN_BUGS,
        "CA-10": "CA Dashboard: clicking a Close Out bar (CLOSE OUT FINDINGS "
                 "chart and 'Close Out' in Corrective Actions by Status) does "
                 "not open its records; every other bar does",
    }

    CHART_POPUP = (
        ".modal.in, .modal.show, .modal[style*='display: block'], "
        ".sweet-alert.visible"
    )

    def chart_marks(self, title):
        """Data marks (bars / pie slices) of a card's chart, in DOM order."""
        return self.driver.execute_script(self.CHART_BOX_JS + """
            if (!box) return [];
            const svg = box.querySelector('svg');
            const bad = ['', 'none', '#ffffff', '#fff', 'white', 'transparent'];
            return Array.from(svg.querySelectorAll('rect, path, circle')).filter(e => {
              // Legend entries (keys next to the series names) are not data.
              if (e.closest('[column-id]')) return false;
              if (e.tagName === 'rect' && e.parentElement
                  && e.parentElement.querySelector('text')) return false;
              const fill = (e.getAttribute('fill') || '').toLowerCase();
              if (bad.includes(fill) || fill.startsWith('url')) return false;
              if (e.getAttribute('fill-opacity') === '0') return false;
              const r = e.getBoundingClientRect();
              if (r.width < 3 || r.height < 1.5) return false;   // gridlines
              if (e.tagName !== 'path' && r.width <= 16 && r.height <= 16)
                return false;                                     // legend keys
              if (e.tagName === 'circle' && r.width < 40) return false;
              return true;
            });
        """, title, self.CHART_TABLE)

    def chart_texts(self, title):
        return self.driver.execute_script(self.CHART_BOX_JS + """
            if (!box) return [];
            return Array.from(box.querySelectorAll('svg text')).map(
                e => e.textContent.trim()).filter(Boolean);
        """, title, self.CHART_TABLE)

    def title_element(self, title):
        """The visible card title element (a safe spot for the mouse)."""
        return self.driver.execute_script("""
            const want = arguments[0].toLowerCase();
            const t = e => e.textContent.replace(/\\s+/g, ' ').trim();
            return Array.from(document.querySelectorAll('body *')).find(
                e => e.children.length === 0 && e.getClientRects().length > 0
                     && t(e).toLowerCase() === want) || null;
        """, title)

    def mark_size(self, mark):
        rect = self.driver.execute_script(
            "const r = arguments[0].getBoundingClientRect();"
            "return {tag: arguments[0].tagName.toLowerCase(),"
            " width: r.width, height: r.height,"
            " fill: arguments[0].getAttribute('fill')};", mark)
        return rect

    def hover_mark(self, title, mark, wait=3):
        """Hover a bar/slice; returns the tooltip text that appeared.
        Google draws the tooltip a moment after the hover, so the text is
        read again until it holds a number (or the wait runs out)."""
        before = self.chart_texts(title)
        ActionChains(self.driver).move_to_element(mark).pause(0.6).perform()

        def read(_=None):
            html_tip = [clean(e.text) for e in self.driver.find_elements(
                By.CSS_SELECTOR, ".google-visualization-tooltip")
                if e.is_displayed()]
            if html_tip:
                return " ".join(html_tip)
            rest = list(before)
            new = []
            for text in self.chart_texts(title):
                if text in rest:
                    rest.remove(text)
                else:
                    new.append(text)
            return clean(" ".join(new))

        def full(_):
            tip = read()
            return tip if any(c.isdigit() for c in tip) else False

        try:
            return WebDriverWait(self.driver, wait, poll_frequency=0.3).until(full)
        except TimeoutException:
            pass
        # No tooltip yet (small bar or the mouse was already there):
        # move to the card title, then hover the bar again.
        head = self.title_element(title)
        if head is not None:
            ActionChains(self.driver).move_to_element(head).pause(0.3).perform()
        ActionChains(self.driver).move_to_element(mark).pause(0.6).perform()
        try:
            return WebDriverWait(self.driver, wait, poll_frequency=0.3).until(full)
        except TimeoutException:
            return read()

    def dashboard_state(self):
        return {
            "url": self.driver.current_url,
            "windows": len(self.driver.window_handles),
            "popup": bool(self.visible(self.CHART_POPUP)),
            "grid": bool(self.visible(self.CA_ROWS)),
            "dashboard": self.chart_table(self.DASHBOARD_CARDS["all"]) is not None,
        }

    def click_mark(self, mark, wait=10):
        """Click a bar/slice and report what the app did:
        'register' (grid opened), 'popup', 'window' (new tab) or 'none'."""
        before = self.dashboard_state()
        ActionChains(self.driver).move_to_element(mark).pause(0.2).click().perform()

        def changed(_):
            now = self.dashboard_state()
            if now["windows"] > before["windows"]:
                return "window"
            if now["popup"] and not before["popup"]:
                return "popup"
            if now["grid"] and not now["dashboard"]:
                return "register"
            if now["url"] != before["url"]:
                return "url"
            return False

        try:
            return WebDriverWait(self.driver, wait, poll_frequency=0.3).until(changed)
        except TimeoutException:
            return "none"

    def close_chart_popup(self):
        """Close a modal / SweetAlert opened from a chart click."""
        if self.visible(self.ALERT_CONFIRM):
            self.alert_answer(confirm=True)
            return
        for css in (".modal.in .close, .modal.show .close, "
                    ".modal[style*='display: block'] .close",
                    ".modal.in [data-dismiss='modal'], "
                    ".modal.show [data-dismiss='modal']"):
            for button in self.visible(css):
                if self.click_element(button):
                    break
        if self.visible(self.CHART_POPUP):
            self.driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
        self.wait.until(lambda _: not self.visible(self.CHART_POPUP),
                        message="Chart popup did not close")

    def popup_rows(self):
        """Table rows shown inside an open chart popup (text cells)."""
        return self.driver.execute_script("""
            const t = e => e.textContent.replace(/\\s+/g, ' ').trim();
            const pop = Array.from(document.querySelectorAll(arguments[0]))
                .find(e => e.getClientRects().length > 0);
            if (!pop) return [];
            return Array.from(pop.querySelectorAll('tbody tr'))
                .filter(tr => tr.getClientRects().length > 0)
                .map(tr => Array.from(tr.querySelectorAll('td')).map(t))
                .filter(cells => cells.length > 1);
        """, self.CHART_POPUP)

    def recover(self):
        """After a failed phase on the dashboard: close a chart popup.
        The register grid reset only runs when a register grid is shown."""
        try:
            if self.visible(self.CHART_POPUP):
                self.close_chart_popup()
        except Exception as error:
            print("[CA Dashboard] Recovery step failed:", error)
        if self.visible(self.CA_SEARCH):
            super().recover()