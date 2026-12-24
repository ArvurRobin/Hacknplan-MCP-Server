"""Sorts the game design model and writes it as a document."""

from __future__ import annotations

import unittest
from unittest import mock

from hacknplan_mcp import text
from hacknplan_mcp.errors import InvalidInputError
from tests.tool_test import ToolTest


class DesignModelTest(ToolTest):
    """A small model: Weapons with two elements inside, and Dragon."""

    def setUp(self):
        super().setUp()
        add = self.api.add_element
        self.weapons = add("Weapons", index=0)
        self.rifle = add("Rifle", index=0, parentId=self.weapons, description="Loud")
        self.bow = add("Bow", index=1, parentId=self.weapons)
        self.scope = add("Scope", index=2, parentId=self.weapons)
        self.dragon = add("Dragon", index=1)

    def order(self) -> list[str]:
        """Return the names from top to bottom, without the task counts."""
        lines = self.run_tool("get_design_model").splitlines()
        return [line.strip(" -").partition(" (id")[0] for line in lines]

    def test_new_order_and_undo(self):
        answer = self.run_tool("order_design_elements", elements=["Scope", "Bow"])
        self.assertIn("New order: Scope, Bow, Rifle", answer)
        self.assertEqual(self.order(), ["Weapons", "Scope", "Bow", "Rifle", "Dragon"])
        self.run_tool("undo_change")
        self.assertEqual(self.order(), ["Weapons", "Rifle", "Bow", "Scope", "Dragon"])

    def test_top_level(self):
        self.run_tool("order_design_elements", elements=["Dragon"])
        self.assertEqual(self.order()[0], "Dragon")

    def test_only_neighbors_can_be_sorted(self):
        with self.assertRaisesRegex(InvalidInputError, "same parent"):
            self.run_tool("order_design_elements", elements=["Dragon", "Bow"])

    def test_document(self):
        answer = self.run_tool("get_design_model", as_document=True)
        self.assertIn("# Weapons (Object)\n\n(no description)\n\n## Rifle", answer)
        self.assertIn("## Rifle (Object)\n\nLoud", answer)
        answer = self.run_tool("get_design_model", as_document=True, element="Rifle")
        self.assertIn("Design element Rifle:\n# Rifle (Object)\n\nLoud", answer)
        self.assertNotIn("Bow", answer)

    def test_document_in_parts(self):
        with mock.patch.object(text, "MAX_TEXT_LENGTH", 20):
            answer = self.run_tool("get_design_model", as_document=True)
            self.assertIn("[Continue with start=20]", answer)
            answer = self.run_tool("get_design_model", as_document=True, start=20)
            self.assertIn("characters 20 to 40", answer)

    def test_document_if_the_list_has_no_descriptions(self):
        original_request = self.api.request

        def request(method, path, body=None):
            answer = original_request(method, path, body)
            if path.endswith("/designelements"):
                for entry in answer[0]["children"]:
                    entry["description"] = None
            return answer

        with mock.patch.object(self.api, "request", request):
            answer = self.run_tool("get_design_model", as_document=True)
        self.assertIn("Loud", answer)

    def test_progress_with_contents(self):
        self.run_tool("get_progress", design_element="Weapons")
        self.assertEqual(self.api.queries[-1][1], {})
        self.run_tool(
            "get_progress", design_element="Weapons", include_child_elements=True
        )
        self.assertEqual(self.api.queries[-1][1], {"includeChildren": "true"})


if __name__ == "__main__":
    unittest.main()
