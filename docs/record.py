"""Use the web app the way a person would, with a real model behind it, and take pictures."""

import sys

from playwright.sync_api import sync_playwright

WAIT = 60 * 60 * 1000

with sync_playwright() as p:
    page = p.chromium.launch().new_page(viewport={"width": 1160, "height": 900})
    page.goto("http://localhost:8000")
    page.wait_for_selector("#limits dt")
    page.fill("#question", "Which region has the most card holders? Return region and count.")
    page.click("#ask button")
    page.wait_for_selector("#answer:not(:has(p.soft)) >> xpath=self::*[node()]", timeout=WAIT)
    page.screenshot(path="out/app-question.png", full_page=True)
    print("ANSWER", page.inner_text("#answer"))
    page.click("#propose")
    page.wait_for_function(
        "document.querySelector('#answer p.soft') === null && !document.querySelector('#plan').disabled",
        timeout=WAIT,
    )
    page.screenshot(path="out/app-campaign.png", full_page=True)
    print("CAMPAIGN", page.inner_text("#answer"))
    if "Nothing has been proposed" in page.inner_text("#campaigns"):
        sys.exit("the model did not get a campaign accepted")
