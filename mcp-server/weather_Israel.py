import re

from mcp.server.fastmcp import FastMCP
from playwright.async_api import Browser, Page, Playwright
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright

mcp = FastMCP("weather_israel")

FORECAST_URL = "https://www.weather2day.co.il/forecast"

playwright_instance: Playwright | None = None
browser: Browser | None = None
page: Page | None = None
last_city_name: str | None = None


async def get_or_create_page() -> Page:
    global playwright_instance, browser, page

    if page is not None:
        return page

    playwright_instance = await async_playwright().start()
    browser = await playwright_instance.chromium.launch(headless=False)
    page = await browser.new_page()

    return page


async def accept_cookies_if_needed(current_page: Page) -> None:
    try:
        await current_page.locator("#cookie-accept").click(timeout=2_000)
    except PlaywrightTimeout:
        pass


def clean_forecast_text(raw_text: str) -> str:
    """Clean page text before sending it back to the LLM."""
    cleaned_lines = []
    seen_lines = set()

    for line in raw_text.splitlines():
        # Collapse many spaces/tabs into one readable space.
        line = re.sub(r"\s+", " ", line).strip()

        # Empty and very short lines usually add noise, not context.
        if not line or len(line) <= 1:
            continue

        # The page has repeated menu/ad text, so avoid duplicate lines.
        if line in seen_lines:
            continue

        seen_lines.add(line)
        cleaned_lines.append(line)

    return "\n".join(cleaned_lines)


@mcp.tool()
async def open_weather_forecast_israel() -> str:
    """Step 1: open the Weather2day Israel forecast page in a browser."""
    current_page = await get_or_create_page()

    await current_page.goto(FORECAST_URL, wait_until="domcontentloaded")
    await accept_cookies_if_needed(current_page)
    await current_page.wait_for_timeout(1000)

    return "Opened the Weather2day Israel forecast page."


@mcp.tool()
async def enter_weather_forecast_city_israel(city_name: str) -> str:
    """Enter a Hebrew city name in the Weather2day Israel forecast search field.

    Args:
        city_name: Hebrew city name only, for example: צפת, ירושלים, תל אביב, חיפה
    """
    global last_city_name

    current_page = await get_or_create_page()
    last_city_name = city_name

    if not current_page.url.startswith(FORECAST_URL):
        await current_page.goto(FORECAST_URL, wait_until="domcontentloaded")
        await accept_cookies_if_needed(current_page)

    await current_page.locator("#location-search").click()

    city_input = current_page.locator("#city_search")
    await city_input.wait_for(state="visible", timeout=10_000)
    await city_input.fill(city_name)

    # Step 2 only types the city. Step 3 clicks the first dropdown result.
    await current_page.locator(".autocomplete-items div").first.wait_for(
        state="visible",
        timeout=10_000,
    )
    

    return f"Entered city name and opened the city dropdown list: {city_name}"

@mcp.tool()
async def select_weather_forecast_city_israel() -> str:
    """Step 3: select the first city from the dropdown list. After this, call get_weather_forecast_page_content_israel."""
    current_page = await get_or_create_page()

    try:
        # The site expects a real click on a city suggestion, not Enter.
        first_city = current_page.locator(".autocomplete-items div").first
        await first_city.wait_for(state="visible", timeout=10_000)
        city_text = (await first_city.inner_text()).strip()

        await first_city.click()
        await current_page.wait_for_load_state("domcontentloaded")
        await current_page.wait_for_timeout(2500)

        return f"Selected first city: {city_text}. Now call get_weather_forecast_page_content_israel."

    except Exception as e:
        return f"Error selecting city or reading forecast: {str(e)}"


@mcp.tool()
async def get_weather_forecast_page_content_israel() -> str:
    """Step 4: extract cleaned forecast page content so the LLM can answer from it."""
    current_page = await get_or_create_page()

    try:
        await current_page.wait_for_load_state("domcontentloaded")
        await current_page.wait_for_timeout(1000)

        # Work on a cloned body so we can remove noisy elements safely.
        raw_text = await current_page.evaluate(
            """
            () => {
                const ignoredSelectors = [
                    "script",
                    "style",
                    "noscript",
                    "header",
                    "footer",
                    "nav",
                    "#cookie-banner",
                    "#stickyAd",
                    ".weather2day-scroll-ad",
                    ".side-nav",
                    ".social-icons",
                    ".store-links"
                ];

                const clone = document.body.cloneNode(true);
                clone.querySelectorAll(ignoredSelectors.join(",")).forEach((node) => node.remove());
                return clone.innerText || "";
            }
            """
        )

        forecast_text = clean_forecast_text(raw_text)

        if not forecast_text:
            return "Could not extract forecast text from the current page."

        # Keep the tool result useful without flooding the chat context.
        if len(forecast_text) > 12_000:
            forecast_text = forecast_text[:12_000] + "\n\n[Forecast text was shortened.]"

        city_label = f" for {last_city_name}" if last_city_name else ""
        return f"Weather2day forecast page content{city_label}:\n\n{forecast_text}"

    except Exception as e:
        return f"Error extracting forecast page content: {str(e)}"
def main():
    mcp.run(transport="stdio")

if __name__ == "__main__":
    main()
