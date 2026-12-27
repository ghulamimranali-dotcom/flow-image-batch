"""Generate and download a numbered prompt batch from Google Flow."""

from __future__ import annotations

import csv
import os
import re
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

FLOW_URL = "https://flow.google.com/"
PROFILE_DIR = Path(__file__).with_name("flow_browser_profile")


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    return "\n".join("".join(t.text or "" for t in p.findall(".//w:t", ns)) for p in root.findall(".//w:p", ns))


def load_prompts(path: Path) -> list[str]:
    if path.is_dir():
        files = [p for p in path.iterdir() if p.suffix.lower() in {".txt", ".md", ".csv", ".docx"}]
        if len(files) != 1:
            raise ValueError(f"Expected one prompt file in {path}, found {len(files)}. Pass the file path directly.")
        path = files[0]
    if not path.is_file():
        raise FileNotFoundError(path)

    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        if not rows:
            return []
        # Use the column named prompt when present; otherwise use the last nonempty cell in each row.
        header = [cell.strip().lower() for cell in rows[0]]
        prompt_col = header.index("prompt") if "prompt" in header else None
        if prompt_col is not None:
            rows = rows[1:]
        prompts = []
        for row in rows:
            if prompt_col is not None and prompt_col < len(row):
                val = row[prompt_col].strip()
            else:
                val = next((cell.strip() for cell in reversed(row) if cell.strip()), "")
            if val and val.lower() != "prompt":
                prompts.append(val)
        return prompts

    if path.suffix.lower() == ".docx":
        content = docx_text(path)
    else:
        content = path.read_text(encoding="utf-8-sig")
    # Numbered paragraphs such as "Prompt 1: ..." or "1. ...". Continuation lines
    # belong to the preceding prompt. If there are no numbered entries, each nonempty line is a prompt.
    starts = list(re.finditer(r"(?im)^\s*(?:prompt\s*)?(\d{1,4})\s*[.):\-]\s*", content))
    if starts:
        items = []
        for i, match in enumerate(starts):
            end = starts[i + 1].start() if i + 1 < len(starts) else len(content)
            value = content[match.end():end].strip()
            if value:
                items.append((int(match.group(1)), value))
        items.sort(key=lambda item: item[0])
        return [value for _, value in items]
    return [line.strip() for line in content.splitlines() if line.strip()]


def prompt_box(page):
    scopes = [page, *page.frames]
    for scope in scopes:
        for locator in [
            scope.get_by_role("textbox", name=re.compile(r"prompt|describe.*image|image prompt", re.I)),
            scope.locator('textarea[placeholder*="prompt" i], textarea[aria-label*="prompt" i]'),
            scope.locator('[contenteditable="true"][data-placeholder*="prompt" i], [contenteditable="true"][aria-label*="prompt" i]'),
            scope.locator('[role="textbox"][aria-label*="prompt" i]'),
            scope.locator('[contenteditable="true"]'),
            scope.locator('[contenteditable]'),
            scope.locator("textarea"),
            scope.get_by_role("textbox"),
        ]:
            try:
                for index in range(locator.count()):
                    candidate = locator.nth(index)
                    if candidate.is_visible() and candidate.is_enabled():
                        return scope, candidate
            except Exception:
                pass
    return None


def click_generate(page, box_scope, box):
    scopes = [box_scope, page, *page.frames]
    unique_scopes = []
    for scope in scopes:
        if scope not in unique_scopes:
            unique_scopes.append(scope)

    # Flow currently labels this control "Start generation". Match both
    # "generate" and "generation", then wait briefly for it to enable after fill.
    action_name = re.compile(r"send|submit|generat(?:e|ion)|create image|make image", re.I)
    action_deadline = time.monotonic() + 5
    saw_named_action = False
    while time.monotonic() < action_deadline:
        saw_named_action = False
        for scope in unique_scopes:
            try:
                buttons = scope.get_by_role("button", name=action_name)
                for index in range(buttons.count() - 1, -1, -1):
                    button = buttons.nth(index)
                    if button.is_visible():
                        saw_named_action = True
                        if button.is_enabled():
                            button.click()
                            return True
            except Exception:
                pass
        if not saw_named_action:
            break
        time.sleep(0.25)
    if saw_named_action:
        # The real generate control is present but disabled; don't click a
        # nearby settings button as a substitute.
        return False

    for scope in unique_scopes:
        for selector in [
            '[aria-label*="send" i], [title*="send" i], [data-tooltip*="send" i]',
            '[aria-label*="generate" i], [title*="generate" i], [data-tooltip*="generate" i]',
            '[aria-label*="submit" i], [title*="submit" i], [data-tooltip*="submit" i]',
        ]:
            try:
                buttons = scope.locator(f'button{selector}, [role="button"]{selector}')
                for index in range(buttons.count() - 1, -1, -1):
                    button = buttons.nth(index)
                    if button.is_visible() and button.is_enabled():
                        button.click()
                        return True
            except Exception:
                pass

    # Flow's send control is sometimes an unlabeled arrow in the prompt composer.
    # Walk upward from the editable field and click the last enabled button in
    # the nearest parent that contains composer buttons.
    container = box
    for _ in range(7):
        try:
            container = container.locator("xpath=..")
            buttons = container.locator('button, [role="button"]')
            visible = []
            for index in range(buttons.count()):
                button = buttons.nth(index)
                if button.is_visible() and button.is_enabled():
                    visible.append(button)
            if visible:
                visible[-1].click()
                return True
        except Exception:
            pass

    try:
        box.press("Control+Enter")
        return True
    except Exception:
        return False


def flow_pages(context):
    return [
        candidate for candidate in context.pages
        if "flow.google.com" in candidate.url or "labs.google/fx/tools/flow" in candidate.url
    ]


def wait_for_prompt_page(context, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for candidate in reversed(flow_pages(context)):
            result = prompt_box(candidate)
            if result is not None:
                box_scope, box = result
                return candidate, box_scope, box
        time.sleep(1)
    return None, None, None


def _download_signature(button):
    try:
        return button.evaluate("""el => {
            let node = el;
            while (node && node !== document.body) {
                const images = Array.from(node.querySelectorAll('img'));
                const sources = images.map(image => image.currentSrc || image.src).filter(Boolean);
                if (sources.length) return sources.join('|');
                node = node.parentElement;
            }
            const rect = el.getBoundingClientRect();
            return [el.getAttribute('aria-label'), el.title, Math.round(rect.x), Math.round(rect.y)].join('|');
        }""")
    except Exception:
        return None


def download_pending(page, output, pending, downloaded_signatures, status):
    if not pending:
        return 0
    saved_count = 0
    scopes = [page, *page.frames]
    for scope in scopes:
        for role in ("button", "menuitem"):
            try:
                candidates = scope.get_by_role(role, name=re.compile("download", re.I))
                for index in range(candidates.count() - 1, -1, -1):
                    button = candidates.nth(index)
                    if not button.is_visible() or not button.is_enabled():
                        continue
                    signature = _download_signature(button)
                    if signature and signature in downloaded_signatures:
                        continue
                    try:
                        with page.expect_download(timeout=700) as download_info:
                            button.click(timeout=700)
                        download = download_info.value
                        number = pending.pop(0)
                        suffix = Path(download.suggested_filename).suffix or ".png"
                        download.save_as(output / f"{number}{suffix}")
                        if signature:
                            downloaded_signatures.add(signature)
                        status(f"Saved image {number}; {len(pending)} submitted image(s) remain to download.")
                        saved_count += 1
                    except Exception:
                        continue
            except Exception:
                pass
    return saved_count


def run_batch(source: Path, output: Path, debug_endpoint: str, status=print):
    prompts = load_prompts(source)
    if not prompts:
        raise ValueError("No prompts found.")
    output.mkdir(parents=True, exist_ok=True)
    status(f"Found {len(prompts)} prompts. Saving images to {output.resolve()}")

    with sync_playwright() as p:
        deadline = time.monotonic() + 45
        last_error = None
        browser = None
        while time.monotonic() < deadline:
            try:
                browser = p.chromium.connect_over_cdp(debug_endpoint, timeout=4000)
                break
            except Exception as exc:
                last_error = exc
                time.sleep(0.75)
        if browser is None:
            raise RuntimeError(
                "Chrome did not approve the remote debugging connection. If Chrome showed an approval prompt, click Allow and retry. "
                f"Details: {last_error}"
            )
        contexts = browser.contexts
        if not contexts:
            raise RuntimeError("Chrome opened without a usable browser session. Close the Flow Bot Chrome window and try again.")
        context = contexts[0]
        pages = flow_pages(context)
        if not pages:
            raise RuntimeError("Open Google Flow in Chrome, finish signing in there, then click Continue in the app.")
        page, box_scope, box = wait_for_prompt_page(context, timeout=60)
        if page is None:
            urls = ", ".join(candidate.url for candidate in pages)
            raise RuntimeError(
                "Chrome is connected to Flow, but no image prompt field is visible. Open a Flow project and its image creation screen, "
                f"then retry. Flow tab: {urls}"
            )
        page.bring_to_front()
        status("Connected to the Flow image prompt screen.")
        pending_downloads = []
        downloaded_signatures = set()
        last_submission = None
        for number, prompt in enumerate(prompts, start=1):
            existing = next((
                path for path in output.iterdir()
                if path.is_file() and path.stem == str(number)
                and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
            ), None)
            if existing is not None:
                status(f"Skipped {number}/{len(prompts)}; {existing.name} is already saved.")
                continue
            if last_submission is not None:
                next_slot = last_submission + 10
                while time.monotonic() < next_slot:
                    time.sleep(min(0.25, max(0.05, next_slot - time.monotonic())))

            retry_started = time.monotonic()
            last_retry_status = retry_started
            while True:
                page, box_scope, box = wait_for_prompt_page(context, timeout=5)
                submitted = False
                if page is not None:
                    box.fill(prompt)
                    submitted = click_generate(page, box_scope, box)
                if submitted:
                    break
                now = time.monotonic()
                if now - retry_started > 15 * 60:
                    raise RuntimeError(
                        f"Flow did not accept prompt {number} after 15 minutes. The prompt is left in the composer so you can inspect Flow."
                    )
                if now - last_retry_status >= 30:
                    status(f"Waiting for Flow to accept prompt {number}/{len(prompts)}; retrying automatically.")
                    last_retry_status = now
                time.sleep(1)
            pending_downloads.append(number)
            last_submission = time.monotonic()
            status(f"Submitted {number}/{len(prompts)}. Next prompt in 10 seconds; {len(pending_downloads)} image(s) waiting to download.")

        last_progress = time.monotonic()
        last_status = last_progress
        while pending_downloads:
            saved_now = download_pending(page, output, pending_downloads, downloaded_signatures, status)
            if saved_now:
                last_progress = time.monotonic()
            now = time.monotonic()
            if now - last_progress > 15 * 60:
                raise RuntimeError(f"No completed download appeared for image {pending_downloads[0]} in 15 minutes. Flow is left open for you to inspect.")
            if now - last_status >= 30:
                status(f"All prompts were sent. {len(prompts) - len(pending_downloads)}/{len(prompts)} downloaded; waiting for {len(pending_downloads)} image(s) in Flow.")
                last_status = now
            time.sleep(1)
        status("All prompts completed.")
        # Leave the normal Chrome session open for the user. Playwright disconnects
        # when its context exits; it does not need to close the Chrome window.


def main():
    if len(sys.argv) < 2:
        print('This batch runner is started by Flow Image Batch after you open Flow in Chrome.')
        raise SystemExit(2)
    raise SystemExit("Start the GUI app, open Flow in its Chrome window, and click Continue.")


if __name__ == "__main__":
    main()

