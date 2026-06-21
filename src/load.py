"""Browser page-load helper that reliably clears Cloudflare/bot challenges.

The key lesson from testing: google_get/bypass_cloudflare can return *before*
the JS challenge finishes, so parsing immediately yields the "Verifying
Connection" interstitial. We navigate, then poll until the challenge markers
disappear (or a target selector appears) before parsing.
"""
from botasaurus.soupify import soupify

# Title/markers shown while a challenge is still running.
_CHALLENGE_MARKERS = ("verifying connection", "just a moment", "checking your browser")


def _is_challenge(driver):
    title = (driver.title or "").lower()
    return any(m in title for m in _CHALLENGE_MARKERS)


def load_soup(driver, url, wait_selector=None, timeout=25, settle=1.5):
    """Navigate to *url*, wait for the bot-challenge to clear, return BeautifulSoup.

    - wait_selector: optional CSS selector that signals the real page is ready.
    - timeout: max seconds to wait for the challenge to clear.
    """
    # Plain get + an explicit wait reliably clears Cloudflare and avoids the
    # google_get hang seen on some subpages (e.g. Capterra /reviews/).
    driver.get(url)

    waited = 0.0
    step = 1.0
    while waited < timeout:
        if not _is_challenge(driver):
            if wait_selector is None or driver.select(wait_selector, wait=0):
                break
        driver.sleep(step)
        waited += step

    driver.sleep(settle)  # let late JSON/script tags hydrate
    return soupify(driver)
