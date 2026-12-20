"""An error answer from a server (401, 404, 503...) is closed once its status is read: urllib hands back the error
as an open response, and leaving it to the garbage collector holds a connection per error (the daily run asks Spark 1
and X often enough to matter)."""
import email.message
import io
import unittest
import urllib.error
from unittest import mock

from model_radar import tester
from model_radar.net import Fetcher, FetchError


def error(url, code):
    return urllib.error.HTTPError(url, code, "error", email.message.Message(), io.BytesIO(b"error body"))


class ClosedTests(unittest.TestCase):
    def test_a_web_lookup_closes_the_error_answer(self):
        raised = []

        def opener(req, timeout):
            raised.append(error(req.full_url, 404))
            raise raised[-1]
        with self.assertRaises(FetchError) as caught:
            Fetcher(pause_s=0, opener=opener).get_json("https://publish.x.com/oembed?url=x")
        self.assertEqual(caught.exception.status, 404)
        self.assertTrue(raised[0].fp.closed)

    def test_a_machine_check_closes_the_error_answer(self):
        raised = []

        def opener(req, timeout):
            raised.append(error(req.full_url, 401))
            raise raised[-1]
        with self.assertRaises(FetchError) as caught:
            Fetcher(pause_s=0, opener=opener, local_hosts={"127.0.0.1"}).get_local_json("http://127.0.0.1:9/v1/models")
        self.assertEqual(caught.exception.status, 401)
        self.assertTrue(raised[0].fp.closed)

    def test_the_testing_downloader_closes_the_error_answer_after_reading_it(self):
        for opener, url in (("open_following", "https://huggingface.co/api/models/x"),
                            ("open_local", "http://127.0.0.1:18892/v1/models")):
            exc = error(url, 404)
            with mock.patch(f"model_radar.net.{opener}", side_effect=exc) as used:
                status, body = tester.urllib_http("GET", url)
            self.assertTrue(used.called, opener)  # the transport's own opener, so the test never goes online
            self.assertEqual((status, body), (404, b"error body"))
            self.assertTrue(exc.fp.closed)


if __name__ == "__main__":
    unittest.main()
