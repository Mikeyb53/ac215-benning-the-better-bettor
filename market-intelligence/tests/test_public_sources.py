from __future__ import annotations

import unittest
from unittest.mock import patch

from market_intelligence.public_sources import (
    PublicSourceError,
    canonicalize_public_url,
    fetch_public_article,
    resolve_public_addresses,
)


class PublicUrlTests(unittest.TestCase):
    def test_canonicalizes_host_and_removes_tracking_parameters(self):
        self.assertEqual(
            canonicalize_public_url(
                "HTTPS://Example.COM/article?utm_source=feed&id=7#story"
            ),
            "https://example.com/article?id=7",
        )

    def test_rejects_non_https_and_embedded_credentials(self):
        for url in (
            "http://example.com/",
            "https://user:password@example.com/",
            "https://example.com/?access_token=secret",
            "https://localhost/",
            "https://example.com:8443/",
        ):
            with self.subTest(url=url):
                with self.assertRaises(PublicSourceError):
                    canonicalize_public_url(url)

    @patch("market_intelligence.public_sources.socket.getaddrinfo")
    def test_rejects_private_and_loopback_dns_results(self, getaddrinfo):
        getaddrinfo.return_value = [
            (2, 1, 6, "", ("127.0.0.1", 443)),
        ]
        with self.assertRaisesRegex(PublicSourceError, "non-public"):
            resolve_public_addresses("example.com")

    @patch("market_intelligence.public_sources.socket.getaddrinfo")
    def test_accepts_public_dns_results(self, getaddrinfo):
        getaddrinfo.return_value = [
            (2, 1, 6, "", ("8.8.8.8", 443)),
        ]
        self.assertEqual(resolve_public_addresses("example.com"), ["8.8.8.8"])

    @patch("market_intelligence.public_sources.resolve_public_addresses")
    def test_fetch_rechecks_redirect_target_before_requesting(self, resolve):
        resolve.side_effect = [
            ["8.8.8.8"],
            PublicSourceError("The source hostname resolved to a non-public address."),
        ]
        with patch("market_intelligence.public_sources.requests.Session") as session_type:
            session = session_type.return_value
            session.get.return_value.status_code = 302
            session.get.return_value.headers = {"Location": "https://internal.example/"}
            session.get.return_value.is_redirect = True
            session.get.return_value.is_permanent_redirect = False

            with self.assertRaisesRegex(PublicSourceError, "non-public"):
                fetch_public_article("https://example.com/")

            self.assertEqual(session.get.call_count, 1)
            session.get.return_value.close.assert_called_once()

    @patch("market_intelligence.public_sources.resolve_public_addresses")
    def test_extracts_html_text_without_script_content(self, resolve):
        resolve.return_value = ["8.8.8.8"]
        with patch("market_intelligence.public_sources.requests.Session") as session_type:
            response = session_type.return_value.get.return_value
            response.is_redirect = False
            response.is_permanent_redirect = False
            response.ok = True
            response.status_code = 200
            response.headers = {"Content-Type": "text/html; charset=utf-8"}
            response.encoding = "utf-8"
            response.iter_content.return_value = [
                b"<title>Team report</title><script>secret()</script>"
                b"<p>Quarterback is questionable.</p>"
            ]

            article = fetch_public_article("https://example.com/report")

        self.assertEqual(article.title, "Team report")
        self.assertIn("Quarterback is questionable.", article.text)
        self.assertNotIn("secret()", article.text)
        self.assertEqual(article.final_url, "https://example.com/report")

    def _fetch_html(self, resolve, html):
        resolve.return_value = ["8.8.8.8"]
        with patch("market_intelligence.public_sources.requests.Session") as session_type:
            response = session_type.return_value.get.return_value
            response.is_redirect = False
            response.is_permanent_redirect = False
            response.ok = True
            response.status_code = 200
            response.headers = {"Content-Type": "text/html"}
            response.encoding = "utf-8"
            response.iter_content.return_value = [html]
            return fetch_public_article("https://example.com/report")

    @patch("market_intelligence.public_sources.resolve_public_addresses")
    def test_falls_back_to_structured_data(self, resolve):
        article = self._fetch_html(
            resolve,
            b'<script type="application/ld+json">{"@type":"NewsArticle",'
            b'"headline":"RB exits game","description":"Running back left after one carry."}'
            b'</script><meta property="og:description" content="Meta summary text.">',
        )
        self.assertEqual(article.title, "RB exits game")
        self.assertIn("Running back left after one carry.", article.text)

    @patch("market_intelligence.public_sources.resolve_public_addresses")
    def test_empty_page_error_is_actionable(self, resolve):
        with self.assertRaises(PublicSourceError) as ctx:
            self._fetch_html(resolve, b"<html><body></body></html>")
        self.assertIn("paste the text", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
