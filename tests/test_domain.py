import unittest

from app import domain


class AgentRelayTest(unittest.TestCase):
    def test_routes_by_skill(self):
        created = domain.create({"goal": "g", "roles": "r: search\nw: write", "tasks": "a | search\nb | write"})
        result = domain.manual_route(created)
        self.assertEqual([a["owner"] for a in result["assignments"]], ["r", "w"])
        self.assertEqual(result["status"], "routed")
        self.assertEqual(len(result["handoffs"]), 1)

    def test_create_is_only_local_draft(self):
        result = domain.create({"goal": "g", "roles": "r: search", "tasks": "a | search"})
        self.assertEqual(result["status"], "draft")
        self.assertEqual(result["plan_source"], "local-draft")
        self.assertFalse(result["authoritative"])
        self.assertEqual(result["checks"][0]["status"], "block")
        with self.assertRaises(ValueError):
            domain.act({"result": result}, "merge", {"note": "a=done"})

    def test_unassigned_is_partial(self):
        result = domain.manual_route(domain.create({"goal": "g", "roles": "r: search", "tasks": "a | write"}))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["unassigned"]), 1)

    def test_duplicate_skill_candidates_are_conflicts(self):
        result = domain.manual_route(
            domain.create({"goal": "g", "roles": "r: search\nw: search", "tasks": "a | search"})
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["conflicts"][0]["candidates"], ["r", "w"])

    def test_same_owner_does_not_create_handoff(self):
        result = domain.manual_route(
            domain.create({"goal": "g", "roles": "r: search,write", "tasks": "a | search\nb | write"})
        )
        self.assertEqual(result["handoffs"], [])

    def test_apply_plan_uses_model_owner_and_validates_candidates(self):
        draft = domain.create({"goal": "g", "roles": "r: search\nw: search", "tasks": "a | search\nb | audit"})
        applied = domain.apply_plan(
            draft,
            {
                "assignments": [{"task": "a", "owner": "w", "reason": "模型选择 w"}],
                "note": "模型规划",
            },
        )
        self.assertEqual(applied["assignments"][0]["owner"], "w")
        self.assertEqual(applied["assignments"][0]["candidates"], ["r", "w"])
        self.assertEqual(applied["plan_source"], "model")
        self.assertTrue(applied["authoritative"])
        self.assertEqual(applied["status"], "partial")
        self.assertEqual(applied["unassigned"][0]["task"], "b")

    def test_apply_plan_rejects_missing_unknown_duplicate_and_bad_owner(self):
        draft = domain.create({"goal": "g", "roles": "r: search\nw: write", "tasks": "a | search\nb | write"})
        cases = [
            {"assignments": [{"task": "a", "owner": "r"}]},
            {"assignments": [{"task": "a", "owner": "r"}, {"task": "b", "owner": "w"}, {"task": "x", "owner": "r"}]},
            {"assignments": [{"task": "a", "owner": "r"}, {"task": "a", "owner": "r"}, {"task": "b", "owner": "w"}]},
            {"assignments": [{"task": "a", "owner": "r"}, {"task": "b", "owner": "r"}]},
        ]
        for data in cases:
            with self.assertRaises(ValueError):
                domain.apply_plan(draft, data)

    def test_merge_only_counts_known_tasks(self):
        created = domain.create({"goal": "g", "roles": "r: search\nw: write", "tasks": "a | search\nb | write"})
        merged = domain.act(
            {"result": domain.manual_route(created)},
            "merge",
            {"note": "a=done\nunknown=ignore"},
        )
        self.assertEqual(merged["coverage"], 0.5)
        self.assertEqual(merged["unknown_results"], ["unknown"])
        self.assertEqual(merged["status"], "partial")

    def test_all_capabilities_are_structured(self):
        created = domain.manual_route(
            domain.create(
                {"goal": "竞品分析", "roles": "r: search\nw: write", "tasks": "收资料 | search\n写结论 | write"}
            )
        )
        judge = domain.capability(created, "judge")
        self.assertIn(judge["verdict"], {"ready", "review", "blocked"})
        explain = domain.capability(created, "explain")
        self.assertEqual(explain["bottleneck"], "r")
        generate = domain.capability(created, "generate")
        self.assertTrue(generate["handoffs"])
        observe = domain.capability(created, "observe", {"output": "收资料=已收"})
        self.assertEqual(observe["coverage"], 0.5)
        self.assertTrue(observe["authoritative"])

    def test_observe_does_not_invent_coverage(self):
        created = domain.manual_route(
            domain.create({"goal": "g", "roles": "r: search", "tasks": "a | search\nb | search"})
        )
        observed = domain.capability(created, "observe", {"output": "a=done\nmissing=no"})
        self.assertEqual(observed["status"], "unverified")
        self.assertEqual(observed["merged"], {"a": "done"})
        self.assertEqual(observed["missing"], ["b"])
        self.assertEqual(observed["unknown"], ["missing"])

    def test_invalid_role_and_task_inputs(self):
        with self.assertRaises(ValueError):
            domain.create({"goal": "g", "roles": "bad", "tasks": "a | search"})
        with self.assertRaises(ValueError):
            domain.create({"goal": "g", "roles": "r: search", "tasks": "a"})
        with self.assertRaises(ValueError):
            domain.create({"goal": "g", "roles": "r: search", "tasks": "a | search\na | search"})


if __name__ == "__main__":
    unittest.main()
