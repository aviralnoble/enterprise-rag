
import csv
import tempfile
import unittest
from pathlib import Path

from evaluation import (
    evaluate_query,
    calculate_aggregate_metrics,
    write_csv,
)


class TestRetrievalEvaluation(unittest.TestCase):

    @staticmethod
    def make_results(document_ids):
        """Create deterministic ranked retrieval results."""
        return [
            {
                "rank": rank,
                "document_id": document_id,
                "cosine_distance": round(rank * 0.1, 3),
                "metadata": {},
            }
            for rank, document_id in enumerate(
                document_ids, start=1
            )
        ]

    def test_relevant_document_at_rank_one(self):
        results = self.make_results(
            ["DOC-001", "DOC-002", "DOC-003",
             "DOC-004", "DOC-005"]
        )

        details, summary = evaluate_query(
            "Q01", ["DOC-001"], results
        )

        self.assertEqual(summary["hit_at_1"], 1)
        self.assertEqual(summary["hit_at_3"], 1)
        self.assertEqual(summary["hit_at_5"], 1)
        self.assertEqual(summary["reciprocal_rank"], 1.0)
        self.assertTrue(details[0]["relevant"])

    def test_relevant_document_at_rank_four(self):
        results = self.make_results(
            ["DOC-001", "DOC-002", "DOC-003",
             "DOC-004", "DOC-005"]
        )

        _, summary = evaluate_query(
            "Q02", ["DOC-004"], results
        )

        self.assertEqual(summary["hit_at_1"], 0)
        self.assertEqual(summary["hit_at_3"], 0)
        self.assertEqual(summary["hit_at_5"], 1)
        self.assertEqual(summary["reciprocal_rank"], 0.25)

    def test_relevant_document_not_retrieved(self):
        results = self.make_results(
            ["DOC-001", "DOC-002", "DOC-003",
             "DOC-004", "DOC-005"]
        )

        _, summary = evaluate_query(
            "Q03", ["DOC-010"], results
        )

        self.assertEqual(summary["hit_at_1"], 0)
        self.assertEqual(summary["hit_at_3"], 0)
        self.assertEqual(summary["hit_at_5"], 0)
        self.assertEqual(summary["reciprocal_rank"], 0.0)
        self.assertEqual(summary["first_relevant_rank"], "")

    def test_multiple_relevant_documents(self):
        results = self.make_results(
            ["DOC-001", "DOC-002", "DOC-003",
             "DOC-004", "DOC-005"]
        )

        details, summary = evaluate_query(
            "Q04", ["DOC-003", "DOC-005"], results
        )

        self.assertEqual(summary["hit_at_1"], 0)
        self.assertEqual(summary["hit_at_3"], 1)
        self.assertEqual(summary["hit_at_5"], 1)
        self.assertAlmostEqual(
            summary["reciprocal_rank"], 1 / 3
        )

        relevant_ids = [
            result["retrieved_doc_id"]
            for result in details
            if result["relevant"]
        ]

        self.assertEqual(
            relevant_ids, ["DOC-003", "DOC-005"]
        )

    def test_empty_expected_ids_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_query(
                "Q05", [],
                self.make_results(["DOC-001"])
            )

    def test_aggregate_metrics(self):
        summaries = [
            {
                "hit_at_1": 1,
                "hit_at_3": 1,
                "hit_at_5": 1,
                "reciprocal_rank": 1.0,
            },
            {
                "hit_at_1": 0,
                "hit_at_3": 0,
                "hit_at_5": 1,
                "reciprocal_rank": 0.25,
            },
            {
                "hit_at_1": 0,
                "hit_at_3": 0,
                "hit_at_5": 0,
                "reciprocal_rank": 0.0,
            },
        ]

        aggregate = calculate_aggregate_metrics(
            summaries
        )

        self.assertEqual(aggregate["query_count"], 3)
        self.assertAlmostEqual(
            aggregate["hit_at_1"], 1 / 3
        )
        self.assertAlmostEqual(
            aggregate["hit_at_3"], 1 / 3
        )
        self.assertAlmostEqual(
            aggregate["hit_at_5"], 2 / 3
        )
        self.assertAlmostEqual(
            aggregate["mrr"], 1.25 / 3
        )

    def test_empty_aggregate_rejected(self):
        with self.assertRaises(ValueError):
            calculate_aggregate_metrics([])

    def test_csv_export(self):
        rows = [
            {
                "query_id": "Q01",
                "rank": 1,
                "retrieved_doc_id": "DOC-001",
                "relevant": True,
            }
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "test_results.csv"

            write_csv(output_path, rows)

            self.assertTrue(output_path.exists())

            with output_path.open(
                "r", encoding="utf-8", newline=""
            ) as file:
                saved_rows = list(csv.DictReader(file))

            self.assertEqual(len(saved_rows), 1)
            self.assertEqual(
                saved_rows[0]["retrieved_doc_id"],
                "DOC-001"
            )
            self.assertEqual(
                saved_rows[0]["relevant"], "True"
            )


if __name__ == "__main__":
    unittest.main()
