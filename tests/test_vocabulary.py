import unittest
from unittest.mock import patch

import requests

from resqui import vocabulary

from resqui.vocabulary import (
    fetch_indicator_id_by_abbreviation,
    fetch_known_indicator_ids,
    is_known_indicator_id,
)


class TestVocabulary(unittest.TestCase):
    def test_fetches_known_ids_from_everse_api(self):
        known_ids = fetch_known_indicator_ids()
        self.assertIsInstance(known_ids, frozenset)
        self.assertGreater(len(known_ids), 0)
        self.assertTrue(
            all(
                uid.startswith("https://w3id.org/everse/i/indicators/")
                for uid in known_ids
            )
        )

    def test_missing_sentinel_is_always_known(self):
        self.assertTrue(is_known_indicator_id("missing"))

    def test_known_id_from_vocabulary(self):
        known_ids = fetch_known_indicator_ids()
        sample_id = next(iter(known_ids))
        self.assertTrue(is_known_indicator_id(sample_id))

    def test_unknown_id_is_rejected(self):
        self.assertFalse(
            is_known_indicator_id("https://w3id.org/everse/i/indicators/citation")
        )

    def test_known_license_and_citation_ids(self):
        self.assertTrue(
            is_known_indicator_id(
                "https://w3id.org/everse/i/indicators/software_has_license"
            )
        )
        self.assertTrue(
            is_known_indicator_id(
                "https://w3id.org/everse/i/indicators/software_has_citation"
            )
        )
        self.assertTrue(
            is_known_indicator_id("https://w3id.org/everse/i/indicators/has_ci_tests")
        )


    def test_fetches_id_by_abbreviation(self):
        by_abbreviation = fetch_indicator_id_by_abbreviation()
        self.assertEqual(
            by_abbreviation["software_has_license"],
            "https://w3id.org/everse/i/indicators/software_has_license",
        )
        self.assertEqual(
            by_abbreviation["software_has_citation"],
            "https://w3id.org/everse/i/indicators/software_has_citation",
        )



class TestVocabularyUnavailable(unittest.TestCase):
    def setUp(self):
        patcher = patch.multiple(
            vocabulary, _vocabulary_cache=None, _vocabulary_unavailable=False
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_failed_fetch_is_not_retried_for_each_indicator(self):
        with patch(
            "resqui.vocabulary.requests.get",
            side_effect=requests.ConnectionError("unreachable"),
        ) as get:
            for name in ("a", "b", "c"):
                self.assertTrue(
                    is_known_indicator_id(f"https://w3id.org/everse/i/indicators/{name}")
                )
        self.assertEqual(get.call_count, 1)

    def test_unexpected_response_is_treated_as_unavailable(self):
        with patch("resqui.vocabulary.requests.get") as get:
            get.return_value.json.return_value = {"unexpected": []}
            self.assertTrue(
                is_known_indicator_id("https://w3id.org/everse/i/indicators/x")
            )
        self.assertIsNone(vocabulary._vocabulary_cache)


if __name__ == "__main__":
    unittest.main()
