import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import archive_worker
import db


class TestUrlValidation(unittest.TestCase):
    def test_valid_urls(self):
        self.assertTrue(db.is_valid_url("https://example.com/page"))
        self.assertTrue(db.is_valid_url("http://example.com:8080/a/b?c=1#d"))

    def test_invalid_urls(self):
        for bad in ["", None, "not-a-url", "ftp://example.com/file", "https://", "https://example.com/has space", "/relative/path"]:
            self.assertFalse(db.is_valid_url(bad), f"Expected invalid: {bad!r}")

    def test_enqueue_archives_filters_invalid_urls(self):
        mock_supa = MagicMock()
        with patch.object(db, "get_supabase", return_value=mock_supa):
            db.enqueue_archives(
                "site1",
                "abc1234",
                "https://example.com/ok",
                ["bad-url", "https://example.com/file.pdf"],
            )
        mock_supa.table.assert_called_once_with("archive_queue")
        upsert_args = mock_supa.table.return_value.upsert.call_args[0][0]
        self.assertEqual([r["url"] for r in upsert_args], ["https://example.com/ok", "https://example.com/file.pdf"])

    def test_enqueue_archives_skips_when_all_invalid(self):
        mock_supa = MagicMock()
        with patch.object(db, "get_supabase", return_value=mock_supa):
            db.enqueue_archives("site1", "abc1234", "invalid", ["also invalid"])
        mock_supa.table.assert_not_called()


class TestArchiveWorkerPrecheck(unittest.TestCase):
    def test_handle_row_rejects_invalid_url_without_capture(self):
        mock_supa = MagicMock()
        mock_capture = MagicMock()
        row = {"id": 1, "url": "not-a-url", "attempts": 0}
        with patch.object(archive_worker, "update_row") as mock_update, \
             patch.object(archive_worker, "share_result") as mock_share:
            res = archive_worker.handle_row(mock_supa, row, mock_capture)
        self.assertEqual(res, "failed")
        mock_capture.assert_not_called()
        mock_update.assert_called_once_with(mock_supa, 1, status="failed", attempts=1, last_error="Invalid URL")
        mock_share.assert_called_once()

    def test_handle_row_rejects_404_and_410_without_capture(self):
        for code in (404, 410):
            mock_supa = MagicMock()
            mock_capture = MagicMock()
            row = {"id": 2, "url": "https://example.com/missing", "attempts": 0}
            with patch.object(archive_worker, "check_url_status", return_value=code), \
                 patch.object(archive_worker, "update_row") as mock_update, \
                 patch.object(archive_worker, "share_result"):
                res = archive_worker.handle_row(mock_supa, row, mock_capture)
            self.assertEqual(res, "failed")
            mock_capture.assert_not_called()
            mock_update.assert_called_once_with(mock_supa, 2, status="failed", attempts=1, last_error=f"HTTP {code}")

    def test_handle_row_proceeds_on_200_or_500_or_none(self):
        for code in (200, 403, 500, None):
            mock_supa = MagicMock()
            mock_capture = MagicMock(return_value=("https://web.archive.org/web/1/https://example.com", None))
            row = {"id": 3, "url": "https://example.com/ok", "attempts": 0}
            with patch.object(archive_worker, "check_url_status", return_value=code), \
                 patch.object(archive_worker, "update_row"), \
                 patch.object(archive_worker, "share_result"):
                res = archive_worker.handle_row(mock_supa, row, mock_capture)
            self.assertEqual(res, "done")
            mock_capture.assert_called_once()


if __name__ == "__main__":
    unittest.main()
