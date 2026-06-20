"""
browser.py — real Chrome control for JARVIS via Selenium.

This drives an actual Chrome window that JARVIS can navigate, search, click,
type into, scroll, and play videos on. It uses a dedicated "JARVIS" Chrome
profile (stored in your home folder) so any logins you do in it persist, and
so it doesn't fight with your everyday Chrome windows.

The Selenium imports are done lazily inside functions so that importing this
module never fails even if Selenium isn't installed.
"""

from pathlib import Path
from urllib.parse import quote_plus

_driver = None
PROFILE_DIR = Path.home() / ".jarvis_chrome"


def _get_driver():
    """Return the live Chrome driver, launching it if needed."""
    global _driver
    if _driver is not None:
        try:
            _ = _driver.current_window_handle  # still alive?
            return _driver
        except Exception:
            _driver = None

    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options

    opts = Options()
    opts.add_argument(f"--user-data-dir={PROFILE_DIR}")
    opts.add_argument("--start-maximized")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("detach", True)  # stay open if JARVIS exits
    _driver = webdriver.Chrome(options=opts)
    return _driver


def _click_first_visible(d, by, selector, timeout=15):
    """Wait for, scroll to, and click the first visible matching element."""
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC

    el = WebDriverWait(d, timeout).until(
        EC.presence_of_element_located((by, selector))
    )
    d.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
    try:
        el.click()
    except Exception:
        d.execute_script("arguments[0].click();", el)
    return el


# ---------------------------------------------------------------------------
# Tools (these get registered with the model)
# ---------------------------------------------------------------------------
def open_chrome(url: str = "") -> str:
    """Open the Chrome browser that JARVIS controls, optionally at a website.

    Use this (not open_app) whenever you'll need to search, click, or play
    things, because JARVIS can only interact with this controlled window.

    Args:
        url: Optional address to open, e.g. "youtube.com" or
            "https://gmail.com". Leave empty to just open the browser.
    """
    try:
        d = _get_driver()
        if url:
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            d.get(url)
            return f"Opened {url} in Chrome."
        return "Chrome is open and ready."
    except Exception as exc:
        return f"Could not open Chrome: {exc}"


def browser_search(query: str) -> str:
    """Search Google in the controlled Chrome and show the results page.

    Args:
        query: What to search for.
    """
    try:
        d = _get_driver()
        d.get("https://www.google.com/search?q=" + quote_plus(query))
        return f"Searched Google for '{query}'. Say 'click <result text>' to open one."
    except Exception as exc:
        return f"Could not search: {exc}"


def youtube_play(query: str) -> str:
    """Search YouTube and start playing the first matching video.

    Use this for "play <song/video>" requests — it actually opens and plays it.

    Args:
        query: The song or video to play, e.g. "imagine dragons believer".
    """
    try:
        from selenium.webdriver.common.by import By

        d = _get_driver()
        d.get("https://www.youtube.com/results?search_query=" + quote_plus(query))
        _click_first_visible(
            d, By.CSS_SELECTOR, "a#video-title, a#video-title-link", timeout=15
        )
        return f"Playing '{query}' on YouTube."
    except Exception as exc:
        return f"Could not play '{query}': {exc}"


def browser_click(text: str) -> str:
    """Click the first link/button/item on the current page whose text matches.

    Args:
        text: The visible text of the thing to click, e.g. "Sign in", "Images",
            or a video/article title.
    """
    try:
        from selenium.webdriver.common.by import By

        d = _get_driver()
        t = text.lower().replace('"', "").strip()
        xpath = (
            "//*[self::a or self::button or @role='button' or self::span "
            "or self::div or self::yt-formatted-string]"
            "[contains(translate(normalize-space(.),"
            "'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),"
            f' "{t}")]'
        )
        for el in d.find_elements(By.XPATH, xpath):
            try:
                if el.is_displayed():
                    d.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
                    try:
                        el.click()
                    except Exception:
                        d.execute_script("arguments[0].click();", el)
                    return f"Clicked '{text}'."
            except Exception:
                continue
        return f"Couldn't find anything labelled '{text}' on the page."
    except Exception as exc:
        return f"Could not click '{text}': {exc}"


def browser_type(text: str, submit: bool = True) -> str:
    """Type text into the focused field on the page, optionally pressing Enter.

    Args:
        text: The text to type.
        submit: Whether to press Enter afterwards (default true).
    """
    try:
        from selenium.webdriver.common.keys import Keys

        d = _get_driver()
        el = d.switch_to.active_element
        el.send_keys(text)
        if submit:
            el.send_keys(Keys.RETURN)
        return f"Typed '{text}'."
    except Exception as exc:
        return f"Could not type into the page: {exc}"


def scroll_page(direction: str = "down", amount: int = 700) -> str:
    """Scroll the current web page up or down.

    Args:
        direction: "down" or "up".
        amount: How many pixels to scroll.
    """
    try:
        d = _get_driver()
        dy = -amount if direction.lower() == "up" else amount
        d.execute_script(f"window.scrollBy(0, {dy});")
        return f"Scrolled {direction}."
    except Exception as exc:
        return f"Could not scroll: {exc}"


def browser_back() -> str:
    """Go back to the previous page in the controlled Chrome."""
    try:
        _get_driver().back()
        return "Went back."
    except Exception as exc:
        return f"Could not go back: {exc}"


BROWSER_TOOLS = [
    open_chrome,
    browser_search,
    youtube_play,
    browser_click,
    browser_type,
    scroll_page,
    browser_back,
]
