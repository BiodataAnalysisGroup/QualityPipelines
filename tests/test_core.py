import json
from datetime import datetime
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from resqui.core import CheckResult, Context, Summary


class TestCheckResult(unittest.TestCase):
    def test_defaults(self):
        r = CheckResult()
        self.assertEqual(r.process, "Undefined process")
        self.assertEqual(r.status_id, "missing")
        self.assertEqual(r.output, "missing")
        self.assertEqual(r.evidence, "missing")
        self.assertFalse(r.success)

    def test_bool_false_when_not_successful(self):
        self.assertFalse(bool(CheckResult(success=False)))

    def test_bool_true_when_successful(self):
        self.assertTrue(bool(CheckResult(success=True)))

    def test_custom_fields(self):
        r = CheckResult(
            process="my-tool",
            status_id="passing",
            output="ok",
            evidence="https://example.com",
            success=True,
        )
        self.assertEqual(r.process, "my-tool")
        self.assertEqual(r.status_id, "passing")
        self.assertTrue(r.success)


class TestContext(unittest.TestCase):
    def test_defaults_are_none(self):
        ctx = Context()
        self.assertIsNone(ctx.github_token)
        self.assertIsNone(ctx.dashverse_token)

    def test_tokens_stored(self):
        ctx = Context(github_token="gh-abc", dashverse_token="dv-xyz")
        self.assertEqual(ctx.github_token, "gh-abc")
        self.assertEqual(ctx.dashverse_token, "dv-xyz")


class TestSummary(unittest.TestCase):
    def _make_summary(self, **kwargs):
        defaults = dict(
            author="Alice",
            email="alice@example.com",
            project_name="myproject",
            repo_url="https://github.com/user/myproject",
            software_version="1.0.0",
            branch_hash_or_tag="main",
        )
        defaults.update(kwargs)
        return Summary(**defaults)

    def test_to_json_is_valid_json(self):
        s = self._make_summary()
        data = json.loads(s.to_json())
        self.assertIsInstance(data, dict)

    def test_to_json_contains_required_keys(self):
        s = self._make_summary()
        data = json.loads(s.to_json())
        self.assertEqual(data["@type"], "SoftwareQualityAssessment")
        self.assertIn("assessedSoftware", data)
        self.assertIn("checks", data)
        self.assertIn("dateCreated", data)

    def test_assessed_software_fields(self):
        s = self._make_summary(
            project_name="myproject",
            repo_url="https://github.com/user/myproject",
            software_version="2.3.0",
        )
        data = json.loads(s.to_json())
        sw = data["assessedSoftware"]
        self.assertEqual(sw["name"], "myproject")
        self.assertEqual(sw["url"], "https://github.com/user/myproject")
        self.assertEqual(sw["softwareVersion"], "2.3.0")

    def test_no_checks_by_default(self):
        s = self._make_summary()
        data = json.loads(s.to_json())
        self.assertEqual(data["checks"], [])

    def test_add_indicator_result(self):
        s = self._make_summary()
        indicator = {"@id": "https://w3id.org/everse/i/indicators/license"}
        plugin = MagicMock()
        plugin.name = "HowFairIs"
        plugin.version = "0.1.0"
        plugin.id = "https://w3id.org/everse/tools/howfairis"
        result = CheckResult(
            process="howfairis",
            status_id="passing",
            output="has license",
            evidence="LICENSE",
            success=True,
        )
        s.add_indicator_result(indicator, plugin, result)

        data = json.loads(s.to_json())
        self.assertEqual(len(data["checks"]), 1)
        check = data["checks"][0]
        self.assertEqual(check["@type"], "CheckResult")
        self.assertEqual(
            check["assessesIndicator"]["@id"],
            "https://w3id.org/everse/i/indicators/license",
        )
        self.assertEqual(
            check["checkingSoftware"],
            {
                "@type": "schema:SoftwareApplication",
                "@id": "https://w3id.org/everse/tools/howfairis",
                "name": "HowFairIs",
                "version": "0.1.0",
            },
        )
        self.assertEqual(check["status"]["@id"], "passing")
        self.assertNotIn("raw_value", check)
        self.assertNotIn("threshold", check)

    def test_add_indicator_result_with_raw_value_and_threshold(self):
        s = self._make_summary()
        plugin = MagicMock()
        plugin.name = "pyscn"
        plugin.version = "0.5.2"
        plugin.id = None
        result = CheckResult(output="false", raw_value="25.4", threshold="20")
        s.add_indicator_result({"@id": "https://example.org/i"}, plugin, result)

        check = json.loads(s.to_json())["checks"][0]
        self.assertEqual(check["raw_value"], "25.4")
        self.assertEqual(check["threshold"], "20")
        self.assertNotIn("@id", check["checkingSoftware"])

    def test_to_json_follows_rsqa_0_0_3(self):
        data = json.loads(self._make_summary().to_json())
        self.assertEqual(data["@context"], "https://w3id.org/everse/rsqa/0.0.3")
        self.assertEqual(data["name"], "Quality assessment for myproject")
        self.assertIn("description", data)
        self.assertIn("creator", data)
        self.assertNotIn("author", data)
        self.assertEqual(
            data["license"],
            {"@id": "https://creativecommons.org/publicdomain/zero/1.0/"},
        )
        created = datetime.fromisoformat(data["dateCreated"])
        self.assertIsNotNone(created.tzinfo)
        self.assertIn("T", data["dateCreated"])

    def test_write_creates_file(self):
        s = self._make_summary()
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        s.write(path)
        with open(path) as f:
            data = json.load(f)
        self.assertEqual(data["@type"], "SoftwareQualityAssessment")

    def _plugin(self, name="HowFairIs", version="0.1.0"):
        plugin = MagicMock()
        plugin.name = name
        plugin.version = version
        plugin.id = None
        return plugin

    def test_passing_result_has_pass_outcome(self):
        s = self._make_summary()
        s.add_indicator_result(
            {"@id": "https://w3id.org/everse/i/indicators/license"},
            self._plugin(),
            CheckResult(status_id="schema:CompletedActionStatus", success=True),
        )
        check = json.loads(s.to_json())["checks"][0]
        self.assertEqual(check["outcome"], "pass")

    def test_failing_result_has_fail_outcome_even_if_status_completed(self):
        # Plugins report CompletedActionStatus when the check *ran*; whether
        # the indicator is satisfied lives in CheckResult.success.
        s = self._make_summary()
        s.add_indicator_result(
            {"@id": "https://w3id.org/everse/i/indicators/license"},
            self._plugin(),
            CheckResult(status_id="schema:CompletedActionStatus", success=False),
        )
        check = json.loads(s.to_json())["checks"][0]
        self.assertEqual(check["outcome"], "fail")

    def test_add_not_run_records_the_check_with_reason(self):
        s = self._make_summary()
        s.add_not_run(
            {"@id": "https://w3id.org/everse/i/indicators/has_ci_tests"},
            self._plugin("OpenSSFScorecard", "5.0.0"),
            "Docker is not available",
        )
        check = json.loads(s.to_json())["checks"][0]
        self.assertEqual(check["outcome"], "not_run")
        self.assertEqual(check["status"]["@id"], "schema:FailedActionStatus")
        self.assertEqual(
            check["assessesIndicator"]["@id"],
            "https://w3id.org/everse/i/indicators/has_ci_tests",
        )
        self.assertEqual(check["checkingSoftware"]["name"], "OpenSSFScorecard")
        self.assertIn("Docker is not available", check["evidence"])

    def test_outcome_counts(self):
        s = self._make_summary()
        ind = {"@id": "https://example.org/i"}
        s.add_indicator_result(ind, self._plugin(), CheckResult(success=True))
        s.add_indicator_result(ind, self._plugin(), CheckResult(success=True))
        s.add_indicator_result(ind, self._plugin(), CheckResult(success=False))
        s.add_not_run(ind, self._plugin(), "boom")
        self.assertEqual(s.outcome_counts(), {"pass": 2, "fail": 1, "not_run": 1})

    def test_outcome_counts_empty(self):
        s = self._make_summary()
        self.assertEqual(s.outcome_counts(), {"pass": 0, "fail": 0, "not_run": 0})

    def test_upload_calls_api_client(self):
        s = self._make_summary()
        with patch("resqui.core.APIClient") as MockAPIClient:
            mock_api = MagicMock()
            MockAPIClient.return_value = mock_api
            s.upload(dashverse_token="tok-123")
            MockAPIClient.assert_called_once_with("tok-123", None)
            mock_api.post.assert_called_once()
            payload = json.loads(mock_api.post.call_args[0][0])
            self.assertEqual(payload["@type"], "SoftwareQualityAssessment")

    def test_upload_sends_only_fields_dashverse_can_store(self):
        s = self._make_summary()
        s.add_indicator_result(
            {"@id": "https://w3id.org/everse/i/indicators/license"},
            self._plugin(),
            CheckResult(success=True),
        )
        with patch("resqui.core.APIClient") as MockAPIClient:
            s.upload(dashverse_token="tok-123")
            payload = json.loads(MockAPIClient.return_value.post.call_args[0][0])
        full = json.loads(s.to_json())
        self.assertIn("description", full)
        self.assertNotIn("name", payload)
        self.assertNotIn("description", payload)
        self.assertEqual(payload["checks"], full["checks"])
        self.assertEqual(payload["creator"], full["creator"])
