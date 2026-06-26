"""TikTok-Upload via TikTok Studio. Einmalig einloggen:
  python -m backend.publishers.tiktok --login
Upload-Test:
  python -m backend.publishers.tiktok video.mp4 "caption #fyp" """
import sys

from backend.publishers.browser import open_profile, save_error_screenshot

UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload?from=upload"


def login():
    pw, ctx = open_profile("tiktok", headless=False)
    page = ctx.new_page()
    page.goto("https://www.tiktok.com/login")
    input("Im Browser einloggen, dann hier ENTER druecken...")
    ctx.close(); pw.stop()


def upload(video_path: str, caption: str) -> str:
    pw, ctx = open_profile("tiktok", headless=True)
    page = ctx.new_page()
    try:
        page.goto(UPLOAD_URL, wait_until="domcontentloaded")
        page.wait_for_selector("input[type=file]", timeout=30000)
        page.set_input_files("input[type=file]", video_path)
        page.wait_for_selector(".public-DraftEditor-content", timeout=180000)
        cap = page.locator(".public-DraftEditor-content").first
        cap.click()
        page.keyboard.press("Control+A"); page.keyboard.press("Delete")
        page.keyboard.type(caption, delay=30)
        post = page.locator("[data-e2e='post_video_button'], button:has-text('Post')").first
        post.click()
        page.wait_for_url("**/content**", timeout=120000)
        return "https://www.tiktok.com/tiktokstudio/content"
    except Exception as e:
        shot = save_error_screenshot(page, "tiktok")
        raise RuntimeError(f"tiktok upload failed ({e}), screenshot: {shot}") from e
    finally:
        ctx.close(); pw.stop()


if __name__ == "__main__":
    if "--login" in sys.argv:
        login()
    else:
        print(upload(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""))
