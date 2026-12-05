import logging
import os
import random
import tempfile
import time
from string import ascii_uppercase
from unittest import TestCase
from unittest.mock import MagicMock, patch

from minigalaxy.constants import DOWNLOAD_CHUNK_SIZE
from minigalaxy.download import Download, DownloadType
from minigalaxy.download_manager import DownloadManager, DownloadState


class TestDownloadManager(TestCase):

    def setUp(self):
        self.session = MagicMock()
        self.config_mock = MagicMock()
        self.config_mock.paused_downloads = {}
        self.config_mock.max_parallel_game_downloads = 4
        self.download_request = MagicMock()
        self.download_request.__enter__.return_value = self.download_request

        self.session.get.return_value = self.download_request

        self.chunks = [
            bytes(random.choices(ascii_uppercase.encode('utf-8'), k=DOWNLOAD_CHUNK_SIZE)),
            bytes(random.choices(ascii_uppercase.encode('utf-8'), k=DOWNLOAD_CHUNK_SIZE)),
            bytes(random.choices(ascii_uppercase.encode('utf-8'), k=DOWNLOAD_CHUNK_SIZE))
        ]

        self.download_request.iter_content.return_value = [*self.chunks]
        self.download_request.headers.get.return_value = len(self.chunks) * DOWNLOAD_CHUNK_SIZE
        self.download_manager = DownloadManager(self.session, self.config_mock)
        self.download_manager.fork_listener = False

    def tearDown(self):
        TestCase.tearDown(self)
        self.download_manager.shutdown()

    def _wait_until(self, predicate, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def _game_download(self, finish_func=None, cancel_func=None):
        return Download(
            "example.com", tempfile.mktemp(), DownloadType.GAME,
            finish_func if finish_func is not None else MagicMock(),
            MagicMock(),
            cancel_func if cancel_func is not None else MagicMock(),
        )

    def test_download_operation(self):
        progress_func = MagicMock()
        finish_func = MagicMock()
        cancel_func = MagicMock()

        temp_file = tempfile.mktemp()
        download = Download("example.com", temp_file, DownloadType.GAME, finish_func, progress_func, cancel_func)
        self.download_manager._DownloadManager__download_operation(download, 0, "wb")

        expected = b''.join(self.chunks)
        with open(temp_file) as content:
            actual = content.read().encode('utf-8')
            self.assertEqual(expected, actual)

        # Clean up temp_file
        os.remove(temp_file)
        self.assertFalse(os.path.isfile(temp_file))

        self.download_request.headers.get.assert_called_once()
        self.download_request.iter_content.assert_called_once()

        # 0 at begin, 33, 66, 100
        self.assertEqual(3 + 1, progress_func.call_count)
        self.assertEqual(0, finish_func.call_count)
        self.assertEqual(0, cancel_func.call_count)

    def test_download_operation_still_downloads_without_content_length(self):
        self.download_request.headers.get.side_effect = TypeError

        progress_func = MagicMock()
        finish_func = MagicMock()
        cancel_func = MagicMock()

        temp_file = tempfile.mktemp()
        download = Download("example.com", temp_file, DownloadType.GAME, finish_func, progress_func, cancel_func)
        self.download_manager._DownloadManager__download_operation(download, 0, "wb")

        expected = b''.join(self.chunks)
        with open(temp_file) as content:
            actual = content.read().encode('utf-8')
            self.assertEqual(expected, actual)

        # Clean up temp_file
        os.remove(temp_file)
        self.assertFalse(os.path.isfile(temp_file))

        self.download_request.headers.get.assert_called_once()
        self.download_request.iter_content.assert_called_once()

        # 0, 50 (hard-coded), 100 (done)
        self.assertEqual(3, progress_func.call_count)
        self.assertEqual(0, finish_func.call_count)
        self.assertEqual(0, cancel_func.call_count)

    def test_download_operation_cancel_download(self):
        self.download_request.headers.get.side_effect = TypeError

        progress_func = MagicMock()
        finish_func = MagicMock()
        cancel_func = MagicMock()

        temp_file = tempfile.mktemp()
        download = Download("example.com", temp_file, DownloadType.GAME, finish_func, progress_func, cancel_func)
        self.download_manager._add_to_active_downloads(download)
        self.download_manager.cancel_download(download)
        self.download_manager._DownloadManager__download_operation(download, 0, "wb")

        expected = self.chunks[0]
        with open(temp_file) as content:
            actual = content.read().encode('utf-8')
            self.assertEqual(expected, actual)

        # Clean up temp_file
        os.remove(temp_file)
        self.assertFalse(os.path.isfile(temp_file))

        self.download_request.headers.get.assert_called_once()
        self.download_request.iter_content.assert_called_once()

        self.assertEqual(1, progress_func.call_count)
        self.assertEqual(0, finish_func.call_count)
        self.assertEqual(0, cancel_func.call_count)

    def test_cancel_download(self):
        progress_func = MagicMock()
        finish_func = MagicMock()
        finish_func.side_effect = lambda: logging.info("download finished")
        cancel_func = MagicMock()
        cancel_func.side_effect = lambda: logging.info(str(time.time()) + " download cancel received")

        temp_file = tempfile.mktemp()
        download = Download("example.com", temp_file, DownloadType.GAME, finish_func, progress_func, cancel_func)

        self.download_manager.download(download)

        self.download_manager.cancel_download(download)
        print(str(time.time()) + " assert")
        cancel_func.assert_called_once()
        self.assertFalse(download in self.download_manager.active_downloads)
        for d in self.download_manager.queued_downloads.values():
            self.assertNotEqual(download, d)
        self.assertFalse(os.path.isfile(temp_file))

    def test_worker_survives_unexpected_error(self):
        """An OSError used to kill the worker, stranding the download silently.

        save_file.write() raising OSError (disk full) is not a RequestException,
        so nothing caught it: no FAILED notification, no deregistration, and the
        row stayed on the downloads page forever.
        """
        cancel_func = MagicMock()
        download = self._game_download(cancel_func=cancel_func)
        self.download_request.iter_content.side_effect = OSError(28, "No space left on device")

        self.download_manager.download(download)
        self.assertTrue(self._wait_until(lambda: download.terminal_state is not None))

        self.assertEqual(DownloadState.FAILED, download.terminal_state)
        self.assertTrue(download.error)
        cancel_func.assert_called_once()
        self.assertFalse(download in self.download_manager.active_downloads)

        # the worker must still be usable afterwards
        finish_func = MagicMock()
        follow_up = self._game_download(finish_func=finish_func)
        self.download_request.iter_content.side_effect = None
        self.download_request.iter_content.return_value = [*self.chunks]
        self.download_manager.download(follow_up)
        self.assertTrue(self._wait_until(lambda: follow_up.terminal_state is not None))
        self.assertEqual(DownloadState.COMPLETED, follow_up.terminal_state)
        finish_func.assert_called_once()

    @patch("minigalaxy.download_manager.DOWNLOAD_STALL_TIMEOUT", 0)
    @patch("minigalaxy.download_manager.DOWNLOAD_STALL_MIN_BYTES", 100 * 1024 * 1024)
    @patch("minigalaxy.download_manager.DOWNLOAD_ATTEMPTS", 1)
    def test_stalled_transfer_fails(self):
        download = self._game_download()

        self.download_manager.download(download)
        self.assertTrue(self._wait_until(lambda: download.terminal_state is not None))

        self.assertEqual(DownloadState.FAILED, download.terminal_state)
        self.assertIn("stalled", download.error)

    @patch("minigalaxy.download_manager.DOWNLOAD_ATTEMPTS", 1)
    def test_truncated_transfer_is_a_failure(self):
        download = self._game_download()
        # the response claims 10 MB but only delivers the 3 synthetic chunks
        self.download_request.headers.get.return_value = 10 * DOWNLOAD_CHUNK_SIZE

        self.download_manager.download(download)
        self.assertTrue(self._wait_until(lambda: download.terminal_state is not None))

        self.assertEqual(DownloadState.FAILED, download.terminal_state)
        self.assertIn("stopped after", download.error)

    @patch("minigalaxy.download_manager.DOWNLOAD_ATTEMPTS", 1)
    def test_empty_response_is_a_failure(self):
        download = self._game_download()
        self.download_request.headers.get.return_value = 0
        self.download_request.iter_content.return_value = []

        self.download_manager.download(download)
        self.assertTrue(self._wait_until(lambda: download.terminal_state is not None))

        self.assertEqual(DownloadState.FAILED, download.terminal_state)
        self.assertIn("returned no data", download.error)

    def test_requeued_download_completes(self):
        """A requeued download must start a fresh life cycle, not inherit its old state."""
        finish_func = MagicMock()
        download = self._game_download(finish_func=finish_func)
        download.terminal_state = DownloadState.REQUEUE

        self.download_manager.download(download)
        self.assertTrue(
            self._wait_until(lambda: download.terminal_state == DownloadState.COMPLETED)
        )

        self.assertEqual(DownloadState.COMPLETED, download.terminal_state)
        self.assertIsNone(download.cancel_reason)
        finish_func.assert_called_once()

    def test_cancel_queued_download_does_not_block(self):
        """Draining the queue must not use empty()+get(), which can block forever."""
        download = self._game_download()
        self.download_manager.download(download)
        started = time.monotonic()
        self.download_manager.cancel_download(download)
        self.assertLess(time.monotonic() - started, 5.0)
