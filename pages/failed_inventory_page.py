import re
import os
from pathlib import Path
from uuid import uuid4
from collections import Counter
from datetime import datetime

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select, WebDriverWait

from pages.inspection_checklist_page import (
    InspectionChecklistPage,
    clean,
    compact,
    happy,
)


class FailedInventoryPage(InspectionChecklistPage):
    MENU = (
        "a[ng-click=\"LoadInventoryGrid("
        "'Fail','Failed Item Inventory','',null)\"]"
    )
    ZONE = "select[ng-model='ZoneId']"
    SEARCH = "input[ng-model='searchval']"
    ROWS = "tr[ng-repeat='item in rigItems']"

    FILTERS = {
        "zone": ZONE,
        "area": "select[ng-model='AreaId']",
    }

    def open_failed(self):
        super().open_checklist()

        self.check(
            "Section / Failed Item Inventory",
            True,
            "Failed Item Inventory"
            in self.driver.find_element(
                By.TAG_NAME, "body"
            ).text,
        )

    def state(self):
        return self.driver.execute_script(
            """
            const visible = e =>
                e &&
                e.getClientRects().length &&
                getComputedStyle(e).visibility !== 'hidden';

            const zone = Array.from(
                document.querySelectorAll(arguments[0])
            ).find(visible);

            if (
                !zone ||
                Array.from(
                    document.querySelectorAll('.splash-loading')
                ).some(visible)
            ) {
                return null;
            }

            let s = angular.element(zone).scope();

            while (s && !Array.isArray(s.rigItems)) {
                s = s.$parent;
            }

            if (!s) return null;

            const text = (r, bind) =>
                r.querySelector(
                    '[ng-bind="' + bind + '"]'
                )?.innerText.trim() || '';

            const rows = Array.from(
                document.querySelectorAll(arguments[1])
            ).filter(visible).map(r => {
                const item = angular.element(r).scope().item;

                const badge = Array.from(
                    r.querySelectorAll(
                        "a[title='View Notes'] .badge"
                    )
                ).find(visible);

                const out = {
                    id: item.ItemId,
                    reference: text(r, 'item.ReferenceNo'),
                    drawing: text(r, 'item.DrawingRefNo'),
                    description: text(r, 'item.ItemName'),
                    location: text(r, 'item.Location'),
                    condition: text(r, 'item.Condition'),

                    date: text(
                        r,
                        "item.InspectionFrequency | date:'dd-MMM-yy'"
                    ),

                    photo:
                        r.querySelector(
                            'img.grid-Image'
                        )?.src || '',

                    photo_loaded:
                        !!r.querySelector(
                            'img.grid-Image'
                        )?.naturalWidth,

                    notes: badge
                        ? Number(badge.innerText.trim())
                        : 0,

                    height: text(r, 'item.Height'),
                    height_unit: text(r, 'item.HeightUnit'),
                    weight: text(r, 'item.Weight'),
                    weight_unit: text(r, 'item.WeightUnit')
                };

                for (const key of [
                    'Control',
                    'PrimaryRetention',
                    'SecondaryRetention',
                    'Saftey',
                    'Comments'
                ]) {
                    if (
                        Object.prototype.hasOwnProperty.call(
                            item, key
                        )
                    ) {
                        out[key] = item[key];
                    }
                }

                return out;
            });

            return {
                TotalRecords: Number(s.TotalRecords),
                CurrentPage: Number(s.CurrentPage),
                TotalPages: Number(s.TotalPages),
                model_rows: s.rigItems.length,
                rows
            };
            """,
            self.ZONE,
            self.ROWS,
        )

    def reference_order(self):
        return self.wait_grid()

    def turn_page(self, direction):
        before = self.wait_grid()["CurrentPage"]

        function = (
            "NextPageItem"
            if direction == 1
            else "PreviousPageItem"
        )

        mark = self.request_mark()

        self.click(
            "[ng-click^='" + function + "(']"
        )

        self.wait_action(mark)

        self.wait.until(
            lambda _: (
                self.state()
                and self.state()["CurrentPage"]
                == before + direction
            )
        )

        self.wait_grid()

    def sort_state(self):
        return self.driver.execute_script(
            """
            let s = angular.element(arguments[0]).scope();

            while (s && !Array.isArray(s.rigItems)) {
                s = s.$parent;
            }

            return s ? {
                field: s.orderByField,
                direction: s.reverseSort ? 'DESC' : 'ASC'
            } : null;
            """,
            self.element(self.ZONE),
        )

    def all_rows(self):
        # Normalize pagination sorting before collecting all rows.
        state = self.wait_grid()

        if state["TotalPages"] > 1:
            if state["CurrentPage"] >= state["TotalPages"]:
                self.turn_page(-1)
            else:
                self.turn_page(1)

        return super().all_rows()

    @staticmethod
    def fingerprints(rows, notes=True):
        keys = (
            "id",
            "reference",
            "drawing",
            "description",
            "location",
            "condition",
            "date",
            "photo",
            "height",
            "height_unit",
            "weight",
            "weight_unit",
            "Control",
            "PrimaryRetention",
            "SecondaryRetention",
            "Saftey",
            "Comments",
        )

        if notes:
            keys += ("notes",)

        return Counter(
            tuple(clean(row.get(key)) for key in keys)
            for row in rows
        )

    def grid_select(self, key, value):
        element = self.element(self.FILTERS[key])

        if element.get_attribute("value") != value:
            mark = self.request_mark()
            Select(element).select_by_value(value)
            self.wait_action(mark)

        self.wait_grid()

    def search(self, text, enter=False):
        field = self.element(self.SEARCH)
        mark = self.request_mark()

        field.send_keys(
            Keys.CONTROL,
            "a",
            Keys.BACKSPACE,
        )

        if text:
            self.element(self.SEARCH).send_keys(text)

        if enter:
            self.element(self.SEARCH).send_keys(
                Keys.ENTER
            )
        else:
            self.click(
                "button[ng-click='GetInventorySearch()']"
            )

        self.wait_action(mark)
        self.wait_grid()

    def reset_filters(self):
        self.wait_grid()

        if self.element("#CheckProfTech").is_selected():
            self.notes_only(False)

        if self.element(
            self.SEARCH
        ).get_attribute("value"):
            self.search("", enter=True)

        self.grid_select("area", "")
        self.grid_select("zone", "")

    def download(self, kind):
        directory = Path(
            os.environ["DROPS_DOWNLOAD_DIR"]
        )

        before = {
            path.name: (
                path.stat().st_size,
                path.stat().st_mtime_ns,
            )
            for path in directory.iterdir()
            if path.is_file()
        }

        function = (
            "ExportToPDF"
            if kind == "pdf"
            else "ExportToExcel"
        )

        self.click(
            "button[ng-click="
            "'rigItems.length != 0 ? "
            + function
            + "() : NoRecordAlert()']"
        )

        last = None
        repeats = 0

        def complete(_):
            nonlocal last, repeats

            candidates = [
                path
                for path in directory.iterdir()
                if (
                    path.is_file()
                    and path.suffix.lower() == "." + kind
                    and before.get(path.name)
                    != (
                        path.stat().st_size,
                        path.stat().st_mtime_ns,
                    )
                )
            ]

            if len(candidates) != 1:
                return False

            path = candidates[0]

            state = (
                path.name,
                path.stat().st_size,
                path.stat().st_mtime_ns,
            )

            repeats = (
                repeats + 1
                if state == last
                else 1
            )

            last = state

            return (
                path
                if repeats >= 3 and state[1]
                else False
            )

        path = WebDriverWait(
            self.driver, 120
        ).until(
            complete,
            message="Checklist download incomplete: " + kind,
        )

        import shutil

        folder = self.report / "exports"
        folder.mkdir(exist_ok=True)

        saved = folder / (
            uuid4().hex[:6] + "_" + path.name
        )

        shutil.copy2(path, saved)

        return saved

    @staticmethod
    def date_value(value):
        value = clean(value)

        if not value:
            return ""

        for fmt in (
            "%d-%b-%y",
            "%Y-%m-%d",
            "%Y-%m-%d %H:%M:%S",
            "%d-%b-%Y",
        ):
            try:
                return datetime.strptime(
                    value, fmt
                ).strftime("%Y-%m-%d")
            except ValueError:
                pass

        raise AssertionError(
            "Unrecognized inspection date: " + value
        )

    @staticmethod
    def export_comment(value):
        """Treat blank, NA and N/A comments as equivalent."""
        value = clean(value)

        return (
            ""
            if value.upper() in ("", "NA", "N/A")
            else value
        )

    def check_fastening_present(self, label, value, headings):
        """Require at least one actual retention or safety value."""
        content = compact(value)

        for heading in headings:
            content = content.replace(compact(heading), "")

        parts = re.split(r"[/;,|]+", content)

        populated = any(
            part.strip(" -:").upper()
            not in ("", "NA", "N", "A", "NONE", "NULL")
            for part in parts
        )

        self.check(label, True, populated)

    def verify_excel(self, path, rows):
        from openpyxl import load_workbook

        workbook = load_workbook(
            path, data_only=True
        )

        exported = []

        try:
            headers = [
                "Photo",
                "ItemType",
                "Ref No",
                "Location",
                "Fastening Method",
                "Condition",
                "Control",
                "Inspection Date",
                "Comments",
            ]

            for sheet in workbook:
                values = list(sheet.values)

                self.check(
                    "Failed Excel / headers",
                    headers,
                    list(values[0]),
                )

                images = {
                    image.anchor._from.row + 1: image
                    for image in sheet._images
                    if hasattr(image.anchor, "_from")
                }

                for index, cells in enumerate(
                    values[1:], 2
                ):
                    if any(
                        value is not None
                        for value in cells
                    ):
                        exported.append(
                            (
                                list(cells),
                                images.get(index),
                            )
                        )

            self.check(
                "Failed Excel / count",
                len(rows),
                len(exported),
            )

            expected = Counter(
                (
                    row["reference"],
                    row["description"],
                    clean(row["location"]).rstrip(" -"),
                    row["condition"],
                    self.date_value(row["date"]),
                )
                for row in rows
            )

            actual = Counter(
                (
                    clean(cells[2]),
                    clean(cells[1]),
                    clean(cells[3]).rstrip(" -"),
                    clean(cells[5]),
                    self.date_value(cells[7]),
                )
                for cells, _ in exported
            )

            self.check(
                "Failed Excel / all visible grid values",
                expected,
                actual,
            )

            for row in rows:
                matches = [
                    (cells, image)
                    for cells, image in exported
                    if clean(cells[2])
                    == row["reference"]
                ]

                self.check(
                    "Excel / "
                    + row["reference"]
                    + " / unique reference",
                    1,
                    len(matches),
                )

                if len(matches) != 1:
                    continue

                cells, image = matches[0]

                for key, column in (
                    ("Control", 6),
                    ("Comments", 8),
                ):
                    if key in row:
                        self.check(
                            "Excel / "
                            + row["reference"]
                            + " / "
                            + key,
                            self.export_comment(row[key])
                            if key == "Comments"
                            else clean(row[key]),
                            self.export_comment(cells[column])
                            if key == "Comments"
                            else clean(cells[column]),
                        )

                self.check_fastening_present(
                    "Excel / "
                    + row["reference"]
                    + " / fastening",
                    cells[4],
                    (
                        "Primary Retention:",
                        "Secondary Retention:",
                    ),
                )

                self.check(
                    "Excel / "
                    + row["reference"]
                    + " / photo anchored",
                    True,
                    image is not None,
                )

                if image is not None:
                    self.check_photo(
                        "Failed Excel / "
                        + row["reference"],
                        row,
                        image._data(),
                    )

        finally:
            workbook.close()

    def verify_pdf(self, path, rows):
        import pymupdf

        exported = []

        with pymupdf.open(path) as document:
            text = "\n".join(
                page.get_text()
                for page in document
            )

            (
                self.report / "failed_pdf_text.txt"
            ).write_text(
                text, encoding="utf-8"
            )

            assert len(document), (
                "Exported PDF has no pages"
            )

            document[0].get_pixmap().save(
                str(self.report / "failed_pdf.png")
            )

            for label, value in (
                ("Client", happy.CLIENT),
                ("Rig", happy.RIG),
                ("Job", happy.JOB),
            ):
                self.check(
                    "Failed PDF / " + label,
                    True,
                    compact(value) in compact(text),
                )

            for page in document:
                for table in page.find_tables().tables:
                    for index, header in enumerate(
                        table.extract()
                    ):
                        if not (
                            "Item No." in header
                            and "Photograph" in header
                        ):
                            continue

                        photo_col = header.index(
                            "Photograph"
                        )

                        desc_col = next(
                            i
                            for i, value in enumerate(header)
                            if value
                            and "Description" in value
                        )

                        fast_col = next(
                            i
                            for i, value in enumerate(header)
                            if value
                            and "Fastening Method" in value
                        )

                        for table_row in (
                            table.rows[index + 1:]
                        ):
                            def cell(column):
                                box = table_row.cells[column]

                                return (
                                    page.get_text(
                                        clip=pymupdf.Rect(box)
                                    ).strip()
                                    if box
                                    else ""
                                )

                            if not re.fullmatch(
                                r"\d+", cell(0)
                            ):
                                continue

                            labels = [
                                cell(i)
                                for i in range(
                                    len(table_row.cells)
                                )
                            ]

                            fail_col = next(
                                (
                                    i
                                    for i, value in enumerate(
                                        labels
                                    )
                                    if clean(value) == "FAIL"
                                ),
                                None,
                            )

                            marked = (
                                fail_col is not None
                                and any(
                                    clean(value)
                                    in ("ü", "✓", "✔", "")
                                    for value in labels[
                                        fail_col + 1:
                                        fail_col + 3
                                    ]
                                )
                            )

                            self.check(
                                "Failed PDF / item "
                                + cell(0)
                                + " / Fail marked",
                                True,
                                marked,
                            )

                            detail = cell(desc_col)

                            match = re.search(
                                r"Description:\s*(.*?)"
                                r"\s*Location:\s*(.*)",
                                detail,
                                re.S,
                            )

                            assert match, (
                                "Unrecognized PDF item "
                                "description/location layout"
                            )

                            box = pymupdf.Rect(
                                table_row.cells[photo_col]
                            )

                            photos = [
                                image
                                for image in (
                                    page.get_image_info(
                                        xrefs=True
                                    )
                                )
                                if image["xref"]
                                and box.contains(
                                    pymupdf.Rect(
                                        image["bbox"]
                                    )
                                )
                            ]

                            image = (
                                document.extract_image(
                                    photos[0]["xref"]
                                )["image"]
                                if photos
                                else None
                            )

                            exported.append(
                                {
                                    "description": compact(
                                        match[1]
                                    ),
                                    "level": compact(
                                        match[2]
                                    ),
                                    "fastening": compact(
                                        cell(fast_col)
                                    ),
                                    "image": image,
                                }
                            )

            self.check(
                "Failed PDF / item count",
                len(rows),
                len(exported),
            )

            expected = Counter(
                (
                    compact(self.description(row)),
                    compact(
                        row["location"].split(" - ")[-1]
                    ),
                )
                for row in rows
            )

            actual = Counter(
                (
                    row["description"],
                    row["level"],
                )
                for row in exported
            )

            self.check(
                "Failed PDF / descriptions and levels",
                expected,
                actual,
            )

            for row in rows:
                key = (
                    compact(self.description(row)),
                    compact(
                        row["location"].split(" - ")[-1]
                    ),
                )

                matches = [
                    record
                    for record in exported
                    if (
                        record["description"],
                        record["level"],
                    ) == key
                ]

                if len(matches) != 1:
                    self.block(
                        "PDF photo identity for duplicate "
                        "description/location requires an "
                        "item reference in the report: "
                        + row["reference"]
                    )
                    continue

                record = matches[0]

                self.check_fastening_present(
                    "PDF / "
                    + row["reference"]
                    + " / fastening",
                    record["fastening"],
                    (
                        "Primary Retention:",
                        "Secondary Retention/ Safety Securing:",
                    ),
                )

                self.check(
                    "PDF / "
                    + row["reference"]
                    + " / photo present",
                    True,
                    bool(record["image"]),
                )

                if record["image"]:
                    self.check_photo(
                        "Failed PDF / "
                        + row["reference"],
                        row,
                        record["image"],
                    )