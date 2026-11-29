import asyncio
from urllib.parse import quote

from playwright.async_api import async_playwright

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

QUERIES = [
    "https://www.google.com/maps?q=" + quote("Phở Thìn Lò Đúc, 13 Lò Đúc, Hà Nội") + "&hl=vi",
    "https://www.google.com/maps/search/?api=1&query=" + quote("Phở Thìn Lò Đúc") + "&hl=vi",
]


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True, args=["--lang=vi-VN"])
        ctx = await b.new_context(locale="vi-VN", user_agent=UA, viewport={"width": 1400, "height": 900})
        page = await ctx.new_page()
        for url in QUERIES:
            print("=====", url[:100])
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(5000)
            print("URL:", page.url[:120])
            print("TITLE:", await page.title())
            try:
                text = await page.locator("body").inner_text(timeout=3000)
                print("TEXT:", " ".join(text.split())[:300])
            except Exception as e:
                print("text err", e)
            links = await page.locator('a[href*="/maps/place/"]').count()
            print("place links:", links)
            for i in range(min(3, links)):
                a = page.locator('a[href*="/maps/place/"]').nth(i)
                print("  LINK", (await a.get_attribute("href"))[:110], "|", (await a.inner_text())[:60])
            buttons = await page.locator('button[aria-label]').count()
            print("buttons:", buttons)
            await page.screenshot(path=f"$TEMP/maps_debug_{QUERIES.index(url)}.png")
        await b.close()


asyncio.run(main())
