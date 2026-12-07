"""Regression fixtures for the old and current Turnstile DOM layouts."""

import importlib.util
from pathlib import Path
import unittest


MODULE_PATH = Path(__file__).resolve().parents[1] / "docker/cloudflyer/bypasser.py"
spec = importlib.util.spec_from_file_location("patched_bypasser", MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Element:
    def __init__(self, tag="div", children=(), shadow=None, attrs=None):
        self.tag = tag
        self._children = list(children)
        self.shadow_root = shadow
        self.attrs = attrs or {}
        self._parent = None
        for child in self._children:
            child._parent = self

    def children(self):
        return self._children

    def parent(self):
        return self._parent

    def ele(self, selector, timeout=0):
        for child in self._children:
            if selector == "tag:iframe" and child.tag == "iframe":
                return child
            if selector == "tag:body" and child.tag == "body":
                return child
            if selector == "css:input[type=checkbox]" and child.tag == "input" and child.attrs.get("type") == "checkbox":
                return child
            match = child.ele(selector, timeout=timeout)
            if match:
                return match
        return None


class Driver(Element):
    def __init__(self, body, inputs):
        super().__init__(children=[body])
        self.inputs = inputs

    def eles(self, selector):
        return self.inputs


class WidgetTests(unittest.TestCase):
    def test_closed_shadow_and_frame_documents_are_visited(self):
        checkbox = {"nodeName": "INPUT", "attributes": ["type", "checkbox"]}
        document = {"nodeName": "DIV", "shadowRoots": [{"nodeName": "#document-fragment", "children": [{"nodeName": "IFRAME", "contentDocument": {"nodeName": "#document", "children": [checkbox]}}]}]}
        self.assertEqual([node for node in module._dom_nodes(document) if module._is_checkbox(node)], [checkbox])

    def make_widget(self, nested):
        checkbox = Element("input", attrs={"type": "checkbox"})
        # Include a hidden input to ensure the locator selects the checkbox.
        frame_body = Element("body", shadow=Element(children=[Element("input", attrs={"type": "hidden"}), checkbox]))
        iframe = Element("iframe", children=[frame_body])
        response = Element("input", attrs={"type": "hidden", "name": "cf-turnstile-response"})
        shadow = Element(children=[iframe])
        if nested:
            widget = Element(children=[Element(children=[Element(shadow=shadow)]), response])
        else:
            widget = Element(children=[response], shadow=shadow)
        return Driver(Element("body", children=[widget]), [response]), checkbox

    def test_current_nested_shadow_host(self):
        driver, checkbox = self.make_widget(nested=True)
        self.assertIs(module.CloudflareBypasser(driver).locate_cf_button(), checkbox)

    def test_legacy_shadow_host(self):
        driver, checkbox = self.make_widget(nested=False)
        self.assertIs(module.CloudflareBypasser(driver).locate_cf_button(), checkbox)

    def test_widget_not_loaded_yet(self):
        response = Element("input", attrs={"type": "hidden", "name": "cf-turnstile-response"})
        driver = Driver(Element("body", children=[Element(children=[response])]), [response])
        self.assertIsNone(module.CloudflareBypasser(driver).locate_cf_button())

    def test_managed_challenge_without_response_input(self):
        driver, checkbox = self.make_widget(nested=True)
        driver.inputs = []
        self.assertIs(module.CloudflareBypasser(driver).locate_cf_button(), checkbox)


if __name__ == "__main__":
    unittest.main()
