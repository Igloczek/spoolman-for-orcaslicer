"""The Spoolman tab's page."""

import unittest

from spoolman_for_orcaslicer.pages import spoolman_tab_html


class SpoolmanTab(unittest.TestCase):
    def test_opens_the_address_without_a_frame(self):
        html = spoolman_tab_html("http://spoolman.test:7912")
        self.assertIn('content="0;url=http://spoolman.test:7912"', html)
        self.assertIn('href="http://spoolman.test:7912"', html)
        self.assertNotIn("<iframe", html)
        self.assertNotIn("password", html)

    def test_credentials_stay_out_of_the_page(self):
        # OrcaSlicer loads the tab with wxWebView::SetPage; Chromium (WebView2) blocks a frame whose URL
        # holds user:password, and the page source would carry them. The tab loads the bare address and
        # says how to sign in instead.
        html = spoolman_tab_html("https://me:s3cret@spoolman.test:7912/base")
        self.assertNotIn("s3cret", html)
        self.assertNotIn("me:", html)
        self.assertIn('src="https://spoolman.test:7912/base"', html)
        self.assertIn("user name and password", html)

    def test_address_that_cannot_be_read_says_so(self):
        html = spoolman_tab_html("http://me:s3cret#x@spoolman.test")
        self.assertNotIn("<iframe", html)
        self.assertNotIn("s3cret", html)
        self.assertIn("# as %23", html)

    def test_hint_without_an_address(self):
        self.assertNotIn("<iframe", spoolman_tab_html(""))


if __name__ == "__main__":
    unittest.main()
