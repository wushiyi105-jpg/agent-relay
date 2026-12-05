import unittest
from app import domain


class AgentRelayTest(unittest.TestCase):
    def test_routes_by_skill(self):
        result = domain.create({"goal": "g", "roles": "r: search\nw: write", "tasks": "a | search\nb | write"})
        self.assertEqual([a["owner"] for a in result["assignments"]], ["r", "w"])
        self.assertEqual(result["status"], "routed")

    def test_unassigned_is_partial(self):
        result = domain.create({"goal": "g", "roles": "r: search", "tasks": "a | write"})
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["unassigned"]), 1)
