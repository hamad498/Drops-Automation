"""Corrective Actions Dashboard (read-only: nothing is changed).

Expected values come from the four registers (every page of each grid) and
are cross-checked with the sidebar badges. Every chart is read from Google
Charts' hidden data table:
    ALL CORRECTIVE ACTIONS        severities of all 4 registers
    OPEN FINDINGS                 severities of the Open register
    CLOSE OUT FINDINGS            severities of the Close out register
    AREAS                         severities of all 4 registers (bar totals)
    CORRECTIVE ACTIONS BY STATUS  the 4 register counts (Close Out: CA-09)

A chart that is missing or empty is a FAIL, never a silent pass.
Then every bar / slice of every chart is hovered (tooltip must match the
chart data) and clicked. What the click opens is verified:
    register / popup list  -> number of records = the bar's value
                              (severity charts: every record has that severity)
    new tab / url change   -> recorded with a screenshot, then back to dashboard

Evidence: dashboard.png, dashboard_charts.json, dashboard_clicks.json and
click_<chart>_<n>.png in the report folder.
"""

import json
import re
import traceback
from collections import Counter

from config.settings import TEST_PASSWORD, TEST_USERNAME
from pages.ca_dashboard_page import CADashboardPage
from pages.login_page import LoginPage

REGISTERS = ("Open", "Pending", "Close", "Client")

# Status chart label -> register key in the page class.
STATUS_BARS = {
    "Open": "Open",
    "Pending": "Pending",
    "Close Out": "Close",
    "Close by client": "Client",
}


def severities(rows):
    return dict(Counter(row["severity"] for row in rows))


def no_zero(counts):
    """Google Charts may leave out zero slices; compare without them."""
    return {key: value for key, value in counts.items() if value}


def chart_points(table, multi):
    """Every non-zero value of a chart: (label, series, value)."""
    points = []
    for row in table["rows"]:
        cells = row[1:] if multi else row[1:2]
        heads = table["headers"][1:] if multi else table["headers"][1:2]
        for head, cell in zip(heads, cells):
            value = CADashboardPage.to_number(cell)
            if value:
                points.append((row[0].strip(), head.strip(), value))
    return points


def match_tooltip(tip, points, used, multi):
    """Data point described by a tooltip text (label, series, value)."""
    low = tip.lower()
    numbers = {CADashboardPage.to_number(n)
               for n in re.findall(r"\d+(?:\.\d+)?", tip.replace(",", ""))}
    for index, (label, series, value) in enumerate(points):
        if index in used or value not in numbers:
            continue
        if label and label.lower() not in low:
            continue
        if multi and series.lower() not in low:
            continue
        return index
    return None


def card_titles_shown(page):
    """Which of the 5 card titles are visible on the page."""
    return page.driver.execute_script(
        """
        const t = e => e.textContent.replace(/\\s+/g, ' ').trim().toLowerCase();
        const shown = Array.from(document.querySelectorAll('body *')).filter(
            e => e.children.length === 0 && e.getClientRects().length > 0);
        return arguments[0].filter(
            title => shown.some(e => t(e) === title.toLowerCase()));
        """,
        list(page.DASHBOARD_CARDS.values()),
    )


def test_corrective_actions_dashboard(driver):
    page = CADashboardPage(driver)

    try:
        # ===== 1. Login and read the four registers =====
        login = LoginPage(driver)
        login.open()
        login.login(TEST_USERNAME, TEST_PASSWORD)
        page.open_register("Open")

        rows, badges = {}, {}
        for key in REGISTERS:
            # A register link is only shown while it has records.
            if key != "Open" and not page.register_available(key):
                rows[key], badges[key] = [], None
                print(f"[CA Dashboard] {key}: link not shown -> 0 records")
                continue
            if key != "Open":
                page.open_register(key, enter_rig=False)
            page.reset_view()
            rows[key] = page.all_ca_rows()
            badges[key] = page.badge_count(key)
            total = page.pager()["total"]
            print(f"[CA Dashboard] {key}: rows={len(rows[key])} "
                  f"pager={total} badge={badges[key]} "
                  f"severities={severities(rows[key])}")
            # The expected values are only trusted if grid, pager and
            # badge agree.
            page.check(f"{key} register / rows read = pager total",
                       total or 0, len(rows[key]))
            page.check(f"{key} register / rows read = sidebar badge",
                       badges[key] or 0, len(rows[key]))

        everything = [row for key in REGISTERS for row in rows[key]]
        print("[CA Dashboard] register counts:",
              {key: len(rows[key]) for key in REGISTERS},
              "total:", len(everything))

        # ===== 2. Open the dashboard =====
        page.open_ca_dashboard(enter_rig=False)
        print("[CA Dashboard] header:", page.header_info())

        titles = list(page.DASHBOARD_CARDS.values())
        page.check("Dashboard / all 5 card titles shown",
                   titles, card_titles_shown(page))

        charts = {}
        for key, title in page.DASHBOARD_CARDS.items():
            table = page.chart_table(title)
            charts[key] = table
            page.check(f"{title} / chart data found", True, table is not None)
            if table is not None and everything:
                page.check(f"{title} / chart has data", True,
                           len(table["rows"]) > 0)
            print(f"[CA Dashboard] {title}: {table}")

        page.safe_screenshot(page.report / "dashboard.png")
        (page.report / "dashboard_charts.json").write_text(
            json.dumps({"registers": {k: len(v) for k, v in rows.items()},
                        "charts": charts}, indent=2),
            encoding="utf-8")

        # ===== 3. Severity charts =====
        def severity_charts():
            all_chart = no_zero(page.chart_counts("all"))
            page.check("ALL CORRECTIVE ACTIONS / per severity = 4 registers",
                       severities(everything), all_chart)
            page.check("ALL CORRECTIVE ACTIONS / total = 4 registers",
                       len(everything), sum(all_chart.values()))

            open_chart = no_zero(page.chart_counts("open"))
            page.check("OPEN FINDINGS / per severity = Open register",
                       severities(rows["Open"]), open_chart)
            page.check("OPEN FINDINGS / total = Open register",
                       len(rows["Open"]), sum(open_chart.values()))

            close_chart = no_zero(page.chart_counts("close"))
            page.check("CLOSE OUT FINDINGS / per severity = Close out register",
                       severities(rows["Close"]), close_chart)
            page.check("CLOSE OUT FINDINGS / total = Close out register",
                       len(rows["Close"]), sum(close_chart.values()))

        page.phase("Severity charts", severity_charts)

        # ===== 4. Areas: severity totals over all bars =====
        def areas_chart():
            table = charts["areas"] or {"headers": [], "rows": []}
            totals = no_zero(page.chart_series_totals("areas"))
            page.check("AREAS / severity totals = 4 registers",
                       severities(everything), totals)
            page.check("AREAS / total = 4 registers",
                       len(everything), sum(totals.values()))
            # Every severity in the registers must have its own series.
            series = {h for h in table["headers"][1:]}
            page.check("AREAS / a series for every severity",
                       [], sorted(set(severities(everything)) - series))

        page.phase("Areas chart", areas_chart)

        # ===== 5. Corrective Actions by Status = register counts =====
        def status_chart():
            chart = page.chart_counts("status")
            for label, key in STATUS_BARS.items():
                expected, actual = len(rows[key]), chart.get(label, 0)
                if label == "Close Out":
                    page.known_bug("CA-09", "STATUS / Close Out = Close out "
                                   "register", expected, actual)
                else:
                    page.check(f"STATUS / {label} = {key} register",
                               expected, actual)
            page.check("STATUS / no unexpected bars", [],
                       sorted(set(chart) - set(STATUS_BARS)))

        page.phase("Status chart", status_chart)

        # ===== 6. Hover and click every bar / slice =====
        clicks = []

        def back_to_dashboard(fresh=False):
            """fresh=True reloads the dashboard: a bar that stays selected
            after a click keeps its tooltip on screen and would mix into the
            next bar's tooltip."""
            if page.visible(page.CHART_POPUP):
                page.close_chart_popup()
            if fresh or page.chart_table(page.DASHBOARD_CARDS["all"]) is None:
                page.open_ca_dashboard(enter_rig=False)

        def chart_interaction(key):
            title = page.DASHBOARD_CARDS[key]
            multi = key == "areas"
            table = page.chart_table(title) or {"headers": [], "rows": []}
            points = chart_points(table, multi)
            marks = page.chart_marks(title)
            page.check(f"{title} / bars-slices drawn = non-zero values",
                       len(points), len(marks))

            # Bar size must follow the value (single-series bar charts).
            sizes = [page.mark_size(m) for m in marks]
            if (not multi and sizes and len(sizes) == len(points)
                    and all(s["tag"] == "rect" for s in sizes)):
                vertical = (max(s["width"] for s in sizes)
                            - min(s["width"] for s in sizes)) < 2
                length = [s["height"] if vertical else s["width"]
                          for s in sizes]
                ratios = [ln / p[2] for ln, p in zip(length, points)]
                spread = (max(ratios) - min(ratios)) / max(ratios)
                page.check(f"{title} / bar sizes follow the values",
                           True, spread < 0.15)

            used = set()
            fresh = False
            for index in range(len(marks)):
                try:
                    back_to_dashboard(fresh)
                    fresh = False
                except Exception as error:
                    page.check(f"{title} / back to dashboard before bar "
                               f"{index + 1}", "no error",
                               f"{type(error).__name__}: {error}")
                    break
                current = page.chart_marks(title)
                if index >= len(current):
                    page.check(f"{title} / bar {index + 1} still drawn",
                               True, False)
                    continue
                mark = current[index]
                tip = page.hover_mark(title, mark)
                hit = match_tooltip(tip, points, used, multi)
                page.check(f"{title} / bar {index + 1} tooltip matches data "
                           f"({tip!r})", True, hit is not None)
                if hit is None:
                    continue
                used.add(hit)
                label, series, value = points[hit]
                name = f"{key}_{index + 1}"

                entry = {"chart": title, "label": label, "series": series,
                         "value": value, "tooltip": tip}
                try:
                    # Hovering can redraw the chart: take a fresh element.
                    mark = page.chart_marks(title)[index]
                    outcome = page.click_mark(mark)
                    page.safe_screenshot(page.report / f"click_{name}.png")
                    entry["opened"] = outcome
                    print(f"[CA Dashboard] click {title} / {label or series} "
                          f"({value}) -> {outcome}")
                    # Every bar opens its records in the register; the Close
                    # Out bars do not (known bug CA-10).
                    opens = f"{title} / click {label or series}: opens its records"
                    if key == "close" or label == "Close Out":
                        page.known_bug("CA-10", opens, "register", outcome)
                    else:
                        page.check(opens, "register", outcome)
                    if outcome == "none":
                        fresh = True

                    severity = series if multi else (
                        label if key in ("all", "open", "close") else None)
                    if outcome == "register":
                        page.wait_ca_grid()
                        found = page.all_ca_rows()
                        entry["records"] = len(found)
                        page.check(f"{title} / click {label or series}: records "
                                   f"= bar value", value, len(found))
                        if severity:
                            page.check(f"{title} / click {label or series}: "
                                       f"every record is {severity}", [],
                                       sorted({r["severity"] for r in found}
                                              - {severity}))
                    elif outcome == "popup":
                        listed = page.popup_rows()
                        entry["records"] = len(listed)
                        if listed:
                            page.check(f"{title} / click {label or series}: "
                                       f"popup records = bar value",
                                       value, len(listed))
                    elif outcome == "window":
                        main = driver.current_window_handle
                        driver.switch_to.window(driver.window_handles[-1])
                        entry["url"] = driver.current_url
                        page.safe_screenshot(page.report / f"click_{name}_tab.png")
                        driver.close()
                        driver.switch_to.window(main)
                    elif outcome == "url":
                        entry["url"] = driver.current_url
                except Exception as error:
                    entry["opened"] = "error"
                    text = str(error).strip()
                    first = text.splitlines()[0] if text else ""
                    entry["error"] = f"{type(error).__name__}: {first}"
                    page.safe_screenshot(page.report / f"click_{name}_error.png")
                    print(f"[CA Dashboard] click {title} / {label or series} "
                          f"FAILED: {entry['error']}")
                    page.check(f"{title} / click {label or series} works",
                               "no error", entry["error"])
                clicks.append(entry)
            back_to_dashboard()

        for key in page.DASHBOARD_CARDS:
            page.phase(f"Hover and click: {page.DASHBOARD_CARDS[key]}",
                       lambda key=key: chart_interaction(key))
            try:
                back_to_dashboard()
            except Exception as error:
                print("[CA Dashboard] could not return to dashboard:", error)

        (page.report / "dashboard_clicks.json").write_text(
            json.dumps(clicks, indent=2), encoding="utf-8")
        print("[CA Dashboard] click results:",
              Counter(c["opened"] for c in clicks))

    except Exception as error:
        page.capture_error("corrective_actions_dashboard", error,
                           traceback.format_exc())
        page.check("CA Dashboard test completed", True, False)

    finally:
        page.save_report()
        print("\nReport folder:", page.report.resolve())

    page.finish()