import os
from pathlib import Path
from uuid import uuid4

import pytest
from selenium import webdriver


@pytest.fixture
def driver():
    download_dir = (
        Path(__file__).resolve().parent
        / "reports"
        / f"inventory_downloads_{uuid4().hex[:12]}"
    )
    download_dir.mkdir(parents=True, exist_ok=True)

    previous = os.environ.get("DROPS_DOWNLOAD_DIR")
    os.environ["DROPS_DOWNLOAD_DIR"] = str(download_dir)

    options = webdriver.ChromeOptions()
    options.add_experimental_option(
        "prefs",
        {
            "download.default_directory": str(download_dir),
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "plugins.always_open_pdf_externally": True,
        },
    )

    browser = None

    try:
        browser = webdriver.Chrome(options=options)
        browser.maximize_window()
        yield browser

    finally:
        if browser is not None:
            browser.quit()

        if previous is None:
            os.environ.pop("DROPS_DOWNLOAD_DIR", None)
        else:
            os.environ["DROPS_DOWNLOAD_DIR"] = previous