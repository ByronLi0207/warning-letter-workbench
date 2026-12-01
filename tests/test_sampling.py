import unittest
from io import StringIO

from eval.sample import draw_sample, read_population


class SamplingTests(unittest.TestCase):
    def test_draw_is_reproducible_across_population_order_and_duplicates(self):
        first = draw_sample(["c", "a", "b", "a"], 2, 123)
        second = draw_sample(["a", "b", "c"], 2, 123)

        self.assertEqual(first, second)
        self.assertEqual(first["source_urls"], ["b", "c"])
        self.assertEqual(first["population_size"], 3)

    def test_draw_rejects_size_above_unique_population(self):
        with self.assertRaises(ValueError):
            draw_sample(["a", "a", "b"], 3, 123)

    def test_draw_rejects_source_with_a_trailing_newline(self):
        with self.assertRaises(ValueError):
            draw_sample(["a\n"], 1, 123)

    def test_manifest_population_includes_urls_selected_before_download(self):
        manifest = StringIO('{"selected_urls":["a","b"], "documents":1, "failed":[{"source_url":"b"}]}')

        self.assertEqual(list(read_population(manifest, manifest=True)), ["a", "b"])
