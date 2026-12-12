"""Where a redirect may lead: never out of http(s), never from https to http (task 325)."""

# The rule is one private function of the fetch; these tests pin it directly.
# pyright: reportPrivateUsage=false

import unittest

from maxd.net.fetch import FetchError, _next_url


class RedirectRuleTests(unittest.TestCase):
    """A redirect never leaves http(s), and never drops https."""

    def test_https_to_http_is_refused(self) -> None:
        with self.assertRaises(FetchError) as caught:
            _next_url("https://a.test/x", "http://a.test/y")
        self.assertIn("https to http", str(caught.exception))

    def test_another_scheme_is_refused(self) -> None:
        with self.assertRaises(FetchError):
            _next_url("https://a.test/x", "file:///etc/passwd")

    def test_a_relative_location_is_joined(self) -> None:
        self.assertEqual(_next_url("https://a.test/x/y", "/z"), "https://a.test/z")

    def test_an_https_location_keeps_the_scheme(self) -> None:
        self.assertEqual(_next_url("https://a.test/x", "https://b.test/y"), "https://b.test/y")
