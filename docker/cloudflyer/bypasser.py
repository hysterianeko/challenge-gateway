"""Cloudflyer 1.0.5 compatibility patch for nested Turnstile widgets."""
# Modified 2026-12-07; see LICENSE.cloudflyer and TURNSTILE_PATCH.md.

import logging
import json
import time
from contextlib import closing

import requests
import websocket

from DrissionPage import ChromiumPage
from DrissionPage.errors import PageDisconnectedError
from DrissionPage.items import ChromiumElement

logger = logging.getLogger(__name__)


def _dom_nodes(node):
    yield node
    for child in node.get("children", []) + node.get("shadowRoots", []):
        yield from _dom_nodes(child)
    if node.get("contentDocument"):
        yield from _dom_nodes(node["contentDocument"])


def _is_checkbox(node):
    attributes = node.get("attributes", [])
    attrs = dict(zip(attributes[::2], attributes[1::2]))
    return node.get("nodeName") == "INPUT" and attrs.get("type") == "checkbox"


class _CDPCheckbox:
    def __init__(self, driver, x, y):
        self.driver = driver
        self.x = x
        self.y = y

    def click(self):
        # Send real mouse events through the main page, avoiding stale iframe
        # element objects after Turnstile replaces its cross-origin document.
        for event, extra in (
            ("mouseMoved", {}),
            ("mousePressed", {"button": "left", "clickCount": 1}),
            ("mouseReleased", {"button": "left", "clickCount": 1}),
        ):
            self.driver.run_cdp("Input.dispatchMouseEvent", type=event, x=self.x, y=self.y, **extra)


class CloudflareBypasser:
    def __init__(self, driver: ChromiumPage, max_retries=-1):
        self.driver = driver
        self.max_retries = max_retries

    def _locate_cdp_checkbox(self):
        address = self.driver.browser.address
        targets = requests.get(f"http://{address}/json/list", timeout=2).json()
        document = self.driver.run_cdp("DOM.getDocument", depth=-1, pierce=True)["root"]
        for frame in (n for n in _dom_nodes(document) if n.get("nodeName") == "IFRAME"):
            target = next((t for t in targets if t.get("id") == frame.get("frameId") and t.get("type") == "iframe"), None)
            if not target:
                # Same-process frames expose their document in the main target.
                for node in _dom_nodes(frame.get("contentDocument") or {}):
                    if _is_checkbox(node):
                        quad = self.driver.run_cdp("DOM.getBoxModel", backendNodeId=node["backendNodeId"])["model"]["border"]
                        return _CDPCheckbox(self.driver, sum(quad[::2]) / 4, sum(quad[1::2]) / 4)
                continue

            with closing(websocket.create_connection(target["webSocketDebuggerUrl"], timeout=2, suppress_origin=True)) as connection:
                sequence = 0

                def call(method, params):
                    nonlocal sequence
                    sequence += 1
                    connection.send(json.dumps({"id": sequence, "method": method, "params": params}))
                    while True:
                        reply = json.loads(connection.recv())
                        if reply.get("id") == sequence:
                            if reply.get("error"):
                                return None
                            return reply.get("result")

                child_document = call("DOM.getDocument", {"depth": -1, "pierce": True})
                if not child_document:
                    continue
                for node in _dom_nodes(child_document["root"]):
                    if not _is_checkbox(node):
                        continue
                    box = call("DOM.getBoxModel", {"backendNodeId": node["backendNodeId"]})
                    # Hidden checkboxes have no box after verification succeeds.
                    if not box:
                        continue
                    inner = box["model"]["border"]
                    outer = self.driver.run_cdp("DOM.getBoxModel", backendNodeId=frame["backendNodeId"])["model"]["content"]
                    return _CDPCheckbox(self.driver, outer[0] + sum(inner[::2]) / 4, outer[1] + sum(inner[1::2]) / 4)
        return None

    def _search_shadow_tree(self, ele: ChromiumElement, selector: str):
        """Search light and shadow DOM without assuming a fixed widget depth."""
        if not ele:
            return None

        match = ele.ele(selector, timeout=0)
        if match:
            return match

        shadow = ele.shadow_root
        if shadow:
            match = shadow.ele(selector, timeout=0)
            if match:
                return match
            for child in shadow.children():
                match = self._search_shadow_tree(child, selector)
                if match:
                    return match

        for child in ele.children():
            match = self._search_shadow_tree(child, selector)
            if match:
                return match
        return None

    def search_recursively_shadow_root_with_iframe(self, ele: ChromiumElement):
        return self._search_shadow_tree(ele, "tag:iframe")

    def search_recursively_shadow_root_with_cf_input(self, ele: ChromiumElement):
        return self._search_shadow_tree(ele, "css:input[type=checkbox]")

    def _button_in_widget(self, widget: ChromiumElement):
        iframe = self.search_recursively_shadow_root_with_iframe(widget)
        if not iframe:
            return None
        body = iframe.ele("tag:body", timeout=0)
        return self.search_recursively_shadow_root_with_cf_input(body)

    def locate_cf_button(self):
        if hasattr(self.driver, "run_cdp"):
            return self._locate_cdp_checkbox()
        for ele in self.driver.eles("tag:input"):
            attrs = ele.attrs
            if attrs.get("type") == "hidden" and "turnstile" in attrs.get("name", ""):
                # The iframe's shadow host can be a sibling of the response input.
                button = self._button_in_widget(ele.parent())
                if button:
                    return button

        # Managed challenges can omit the response input until the widget loads.
        return self._button_in_widget(self.driver.ele("tag:body", timeout=0))

    def click_verification_button(self):
        try:
            button = self.locate_cf_button()
            if button:
                logger.info("Verification button found. Attempting to click.")
                button.click()
            else:
                logger.debug("Verification button not found yet.")
        except Exception as exc:
            if isinstance(exc, PageDisconnectedError):
                raise
            logger.warning(f"Error clicking verification button: {exc}")

    def is_bypassed(self):
        try:
            return "just a moment" not in self.driver.title.lower()
        except Exception as exc:
            if isinstance(exc, PageDisconnectedError):
                raise
            logger.error(f"Error checking page title: {exc}")
            return False

    def bypass(self):
        try_count = 0
        while not self.is_bypassed():
            if 0 < self.max_retries + 1 <= try_count:
                logger.info("Exceeded maximum retries. Bypass failed.")
                break
            logger.debug(f"Attempt {try_count + 1}: Verification page detected. Trying to bypass...")
            self.click_verification_button()
            try_count += 1
            time.sleep(2)
        logger.debug("Bypass successful." if self.is_bypassed() else "Bypass failed.")
