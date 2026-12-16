#!/usr/bin/env python3
"""UI smoke test + screenshot capture.

Starts the app server, drives the real UI with Chromium (Playwright), checks the
core flows, and writes screenshots into 03-데모/screenshots/.

    LD_LIBRARY_PATH=/workspace/work/libs/usr/lib/x86_64-linux-gnu python3 scripts/ui_check.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.join(os.path.dirname(ROOT), "03-데모", "screenshots")
PORT = 8761


def wait_server(url: str, timeout: float = 25.0) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(url + "/api/meta", timeout=2)
            return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError("server did not start")


def main() -> int:
    os.makedirs(SHOTS, exist_ok=True)
    env = dict(os.environ)
    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py"), "--port", str(PORT)],
                            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        wait_server(f"http://127.0.0.1:{PORT}")
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1500, "height": 950}, device_scale_factor=2)
            page.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            page.wait_for_timeout(600)
            print("title:", page.title())
            print("chip:", page.inner_text("#datasetChip"))
            print("teams in selector:", page.eval_on_selector("#ourTeam", "e => e.options.length"))
            print("prob:", page.inner_text("#probValue"))
            print("recs:", page.eval_on_selector_all("#recList .rec", "els => els.length"))
            page.screenshot(path=os.path.join(SHOTS, "01-warroom.png"))

            # draft: ban one, pick one
            page.click('#modeToggle button[data-mode="ban-us"]')
            page.click('.champ[data-champ="Azir"]')
            page.wait_for_timeout(500)
            page.click('#modeToggle button[data-mode="pick-us"]')
            page.click('.champ[data-champ="Gnar"]')
            page.wait_for_timeout(700)
            print("after draft prob:", page.inner_text("#probValue"))
            page.screenshot(path=os.path.join(SHOTS, "02-draft.png"))

            # scout tab
            page.click('#tabs button[data-tab="scout"]')
            page.wait_for_timeout(1200)
            print("insights:", page.eval_on_selector_all(".insight", "e => e.length"))
            page.screenshot(path=os.path.join(SHOTS, "03-scout.png"), full_page=True)

            # lab tab
            page.click('#tabs button[data-tab="lab"]')
            page.wait_for_timeout(400)
            print("lab rows:", page.eval_on_selector_all("#labTable tbody tr", "e => e.length"))
            page.screenshot(path=os.path.join(SHOTS, "04-lab.png"))

            # science tab
            page.click('#tabs button[data-tab="science"]')
            page.wait_for_timeout(1600)
            kpis = page.eval_on_selector_all("#scienceKpis .kpi", "e => e.length")
            figs = page.eval_on_selector_all("#scienceFigs figure", "e => e.length")
            imgs_ok = page.eval_on_selector_all("#scienceFigs img",
                                                "els => els.filter(i => i.naturalWidth > 0).length")
            champs = page.eval_on_selector_all("#scienceChamps tbody tr", "e => e.length")
            print("science kpis:", kpis, "figures:", figs, "images loaded:", imgs_ok,
                  "champion rows:", champs)
            assert kpis >= 6 and figs >= 9 and imgs_ok >= 9, "science tab incomplete"
            page.screenshot(path=os.path.join(SHOTS, "06-science.png"), full_page=True)

            # method tab
            page.click('#tabs button[data-tab="method"]')
            page.wait_for_timeout(400)
            page.screenshot(path=os.path.join(SHOTS, "05-method.png"), full_page=True)

            # console errors?
            errors = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.click('#tabs button[data-tab="warroom"]')
            page.wait_for_timeout(500)
            print("console errors:", errors)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    print("screenshots in", SHOTS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
