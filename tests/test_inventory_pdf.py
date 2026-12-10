import json
import os
import re
import traceback

import pymupdf

from pages.item_inventory_page import ItemInventoryPage, happy


def test_inventory_pdf(driver):
    page = ItemInventoryPage(driver)
    original = None

    try:
        login = happy.LoginPage(driver)
        login.open()
        login.login(
            os.environ["TEST_USERNAME"],
            os.environ["TEST_PASSWORD"],
        )

        page.open_inventory()
        original = driver.current_window_handle
        page.reset_filters()

        driver.execute_script("""
            window.__pdfExportURLs = [];
            window.__pdfOriginalOpen = window.open;

            window.open = function(url) {
                if (String(url).includes(
                    '/Documents/GetItemInventoryPDF'
                )) {
                    window.__pdfExportURLs.push(String(url));
                }

                return window.__pdfOriginalOpen.apply(
                    this, arguments
                );
            };
        """)

        def compact(value):
            return re.sub(
                r"\s+", "", str(value)
            ).casefold()

        for status in ("Existing", ""):
            page.reset_filters()
            page.status(status)

            label = status or "Both"
            rows = page.all_rows()

            assert rows, (
                f"No {label} records available"
            )

            print(
                f"\n[PDF] {label}: "
                f"grid has {len(rows)} records",
                flush=True,
            )

            path = page.download("pdf")

            with pymupdf.open(path) as document:
                text = "\n".join(
                    pdf_page.get_text()
                    for pdf_page in document
                )

                (
                    page.report / f"{label}_pdf_text.txt"
                ).write_text(
                    text,
                    encoding="utf-8",
                )

                document[0].get_pixmap().save(
                    str(
                        page.report
                        / f"{label}_pdf.png"
                    )
                )

                pages = len(document)

            for field, value in (
                ("Client", happy.CLIENT),
                ("Rig", happy.RIG),
                ("Job", happy.JOB),
            ):
                page.check(
                    label + " PDF / " + field,
                    True,
                    compact(value) in compact(text),
                )

            entries = len(
                re.findall(
                    r"Primary\s+Retention\s*:",
                    text,
                    re.I,
                )
            )

            page.check(
                label + " PDF / entry count",
                len(rows),
                entries,
            )

            populated = [
                row
                for row in rows
                if compact(row["item_type"])
                in compact(text)
            ]

            page.check(
                label
                + " PDF / grid item descriptions present",
                len(rows),
                len(populated),
            )

            urls = driver.execute_script(
                "return window.__pdfExportURLs || [];"
            )

            (
                page.report / "pdf_export_urls.json"
            ).write_text(
                json.dumps(urls, indent=2),
                encoding="utf-8",
            )

            print(
                f"[PDF] {label}: "
                f"pages={pages}, entries={entries}",
                flush=True,
            )

            print(
                "[PDF] Export URL:",
                urls[-1] if urls else "Not captured",
                flush=True,
            )

            print(
                "[PDF] Evidence:",
                page.report,
                flush=True,
            )

    except Exception as error:
        detail = traceback.format_exc()

        (
            page.report / "execution_error.txt"
        ).write_text(
            detail,
            encoding="utf-8",
        )

        page.capture_error(
            "pdf_isolation",
            error,
            detail,
        )

        page.check(
            "PDF verification completed",
            True,
            False,
        )

    finally:
        if original:
            try:
                driver.switch_to.window(original)

                driver.execute_script("""
                    if (window.__pdfOriginalOpen) {
                        window.open = window.__pdfOriginalOpen;
                        delete window.__pdfOriginalOpen;
                    }
                """)
            except Exception:
                pass

        page.save_report()

    page.finish()