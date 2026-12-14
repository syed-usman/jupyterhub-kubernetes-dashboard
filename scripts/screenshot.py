"""Take README screenshots of a running dashboard (demo mode works well).

    pip install playwright && playwright install chromium
    python -m jupyterhub_k8s_dashboard --demo --port 8765 &
    python scripts/screenshot.py http://localhost:8765/ docs/images

Prints any browser console errors, so it doubles as a smoke test.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

SHOTS = [
    # (file, theme, selector or None for the viewport, full page)
    ("dashboard-dark.png", "dark", None, False),
    ("dashboard-light.png", "light", None, False),
    ("full-page.png", "dark", None, True),
    ("attention.png", "dark", "#attention", False),
    ("servers.png", "dark", "#servers", False),
    ("nodes.png", "dark", "#nodes", False),
    ("components-spawns.png", "dark", "#components", False),
]


async def main(url: str, out: Path, only: list[str]) -> int:
    out.mkdir(parents=True, exist_ok=True)
    errors = 0
    async with async_playwright() as p:
        # Full Chromium in headless mode: renders like real Chrome, no separate headless shell.
        browser = await p.chromium.launch(channel="chromium")
        for name, theme, selector, full in SHOTS:
            if only and name not in only:
                continue
            page = await browser.new_page(
                viewport={"width": 1600, "height": 1000}, device_scale_factor=2
            )
            page.on(
                "console",
                lambda m: print(f"  console.{m.type}: {m.text}") if m.type == "error" else None,
            )
            page.on("pageerror", lambda e: print(f"  pageerror: {e}"))
            await page.add_init_script(f"localStorage.setItem('jhdash-theme', '{theme}')")
            await page.goto(url)
            await page.wait_for_selector(".kpis", timeout=20_000)
            await page.wait_for_timeout(700)
            target = out / name
            if selector:
                await page.locator(selector).first.screenshot(path=target)
            else:
                await page.screenshot(path=target, full_page=full)
            print(f"wrote {target}")
            await page.close()
        await browser.close()
    return errors


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(asyncio.run(main(sys.argv[1], Path(sys.argv[2]), sys.argv[3:])))
