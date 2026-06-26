"""Instagram-Reel-Upload (Web). Einmalig: python -m backend.publishers.instagram --login
Upload-Test: python -m backend.publishers.instagram video.mp4 "caption" """
import sys
import time

from backend.publishers.browser import open_profile, save_error_screenshot


def login():
    pw, ctx = open_profile("instagram", headless=False)
    page = ctx.new_page()
    page.goto("https://www.instagram.com/accounts/login/")
    input("Im Browser einloggen, dann hier ENTER druecken...")
    ctx.close(); pw.stop()


def upload(video_path: str, caption: str) -> str:
    pw, ctx = open_profile("instagram", headless=True)
    page = ctx.new_page()
    try:
        page.goto("https://www.instagram.com/", wait_until="domcontentloaded")
        page.locator("svg[aria-label='New post'], svg[aria-label='Neuer Beitrag']")\
            .first.click(timeout=30000)
        page.wait_for_selector("input[type=file]", timeout=15000)
        page.set_input_files("input[type=file]", video_path)
        for _ in range(2):
            page.locator("div[role=dialog] :text-matches('^(Next|Weiter)$')")\
                .first.click(timeout=60000)
            time.sleep(1)
        cap = page.locator("div[role=dialog] div[contenteditable='true']").first
        cap.click(); page.keyboard.type(caption, delay=30)
        page.locator("div[role=dialog] :text-matches('^(Share|Teilen)$')")\
            .first.click(timeout=30000)
        page.wait_for_selector(":text-matches('(shared|geteilt)')", timeout=180000)
        return "https://www.instagram.com/"
    except Exception as e:
        shot = save_error_screenshot(page, "instagram")
        raise RuntimeError(f"instagram upload failed ({e}), screenshot: {shot}") from e
    finally:
        ctx.close(); pw.stop()


if __name__ == "__main__":
    if "--login" in sys.argv:
        login()
    else:
        print(upload(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""))
