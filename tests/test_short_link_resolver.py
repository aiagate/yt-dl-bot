import unittest
from unittest.mock import call, patch

from yt_dl_bot.short_link_resolver import resolve_short_link


class ShortLinkResolverTest(unittest.TestCase):
    def test_resolves_relative_redirects_only_through_approved_hosts(self):
        with patch("yt_dl_bot.short_link_resolver._redirect_location") as get_location:
            get_location.side_effect = [
                "/next?token=value",
                "https://other.example.org/b",
                "https://youtu.be/abcdefghijk?t=20",
            ]
            result = resolve_short_link(
                "https://short.example.com/a#example",
                ("short.example.com", "other.example.org"),
            )

        self.assertEqual(result, "https://youtu.be/abcdefghijk?t=20")
        self.assertEqual(
            [entry.args[0].geturl() for entry in get_location.call_args_list],
            [
                "https://short.example.com/a",
                "https://short.example.com/next?token=value",
                "https://other.example.org/b",
            ],
        )

    def test_rejects_unapproved_destinations_and_redirect_cycles(self):
        for location in (
            "http://127.0.0.1/private",
            "https://short.example.com.attacker.example/a",
            "https://short.example.com:1234/a",
            "https://short.example.com/a#new-fragment",
        ):
            with (
                self.subTest(location=location),
                patch(
                    "yt_dl_bot.short_link_resolver._redirect_location", return_value=location
                ) as get_location,
            ):
                result = resolve_short_link("https://short.example.com/a", ("short.example.com",))
                self.assertIsNone(result)
                get_location.assert_called_once()

    def test_reads_location_header_without_reading_response_body(self):
        with patch("yt_dl_bot.short_link_resolver.HTTPSConnection") as connect:
            connection = connect.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 302
            response.getheader.return_value = "https://www.twitch.tv/videos/123"

            result = resolve_short_link(
                "https://short.example.com/a?token=1", ("short.example.com",)
            )

        self.assertEqual(result, "https://www.twitch.tv/videos/123")
        self.assertEqual(connect.call_args_list, [call("short.example.com", timeout=5)])
        connection.request.assert_called_once_with("GET", "/a?token=1")
        connection.close.assert_called_once()
        response.read.assert_not_called()
