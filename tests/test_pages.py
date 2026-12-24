"""The Spoolman tab's page."""

import unittest

from spoolman_for_orcaslicer.pages import spoolman_tab_html


class SpoolmanTab(unittest.TestCase):
    def test_opens_the_address_without_a_frame(self):
        # On Windows the tab's HTML has no origin, and a page framed in it gets no localStorage: Spoolman
        # then shows "500 Internal Error" (#38).
        html = spoolman_tab_html("http://spoolman.test:7912")
        self.assertIn('content="0;url=http://spoolman.test:7912"', html)
        self.assertIn('href="http://spoolman.test:7912"', html)
        self.assertNotIn("<iframe", html)
        self.assertNotIn("password", html)

    def test_address_with_a_login_opens_without_it_after_a_note(self):
        html = spoolman_tab_html("https://me:s3cret@spoolman.test:7912/base?a=1&b=2")
        self.assertNotIn("s3cret", html)
        self.assertNotIn("me:", html)
        self.assertNotIn("<iframe", html)
        self.assertRegex(html, r'content="[1-9]\d*;url=https://spoolman\.test:7912/base\?a=1&amp;b=2"')
        self.assertIn('href="https://spoolman.test:7912/base?a=1&amp;b=2"', html)
        self.assertIn("user name and password", html)

    def test_address_that_cannot_be_read_says_so(self):
        html = spoolman_tab_html("http://me:s3cret#x@spoolman.test")
        self.assertNotIn("http-equiv", html)
        self.assertNotIn("s3cret", html)
        self.assertIn("# as %23", html)

    def test_hint_without_an_address(self):
        self.assertNotIn("http-equiv", spoolman_tab_html(""))


if __name__ == "__main__":
    unittest.main()
