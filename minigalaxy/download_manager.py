"""
A DownloadManager that provides an interface to manage and retry downloads.

First, you need to create a Download object, then pass the Download object to the
DownloadManager to download it.

Example:
>>> import os
>>> from minigalaxy.download import Download, DownloadType
>>> from minigalaxy.download_manager import DownloadManager
>>> def your_function():
>>>   image_url = "https://www.gog.com/bundles/gogwebsitestaticpages/images/icon_section1-header.png"
>>>   thumbnail = os.path.join(".", "{}.jpg".format("test-icon"))
>>>   download = Download(image_url, thumbnail, DownloadType.THUMBNAIL, finish_func=lambda x: print("Done downloading {}!".format(x))) # noqa: E501
>>>   DownloadManager.download(download)
>>> your_function() # doctest: +SKIP
"""
import logging
import os
import shutil
import time
import threading
import queue
import weakref

from concurrent.futures.thread import ThreadPoolExecutor
from enum import Enum
from minigalaxy.config import Config, UI_DOWNLOAD_THREADS
from minigalaxy.constants import (
    DOWNLOAD_ATTEMPTS,
    DOWNLOAD_CHUNK_SIZE,
    DOWNLOAD_CONNECT_TIMEOUT,
    DOWNLOAD_READ_TIMEOUT,
    DOWNLOAD_RETRY_DELAY,
    DOWNLOAD_STALL_MIN_BYTES,
    DOWNLOAD_STALL_TIMEOUT,
    MINIMUM_RESUME_SIZE,
)
from minigalaxy.download import Download, DownloadType
from requests import Session
from requests.exceptions import RequestException

module_logger = logging.getLogger("minigalaxy.download_manager")


class DownloadStalled(RequestException):
    """The transfer kept the socket alive but stopped making real progress."""


class IncompleteTransfer(RequestException):
    """The response ended before the advertised number of bytes arrived."""


class QueuedDownloadItem:
    """
    Wrap downloads in a simple class so we can manage when to download them
    """

    def __init__(self, download, priority=1):
        """
        Create a QueuedDownloadItem with a given download and priority level
        """
        self.priority = priority
        self.item = download
        self.queue_time = time.time()

    def __lt__(self, other):
        """
        Only compare QueuedDownloadItems on their priority level and
        time added to the queue.
        Later versions might use other factors (size, download type, etc.)
        For example, frontends might want to prioritize items and other small assets.
        """
        if self.priority != other.priority:
            return self.priority < other.priority
        else:
            return self.queue_time < other.queue_time


class DownloadState(Enum):
    """This enum represents the various states that a Download goes through in DownloadManager"""

    QUEUED = 1  # Download request is put into the queue of pending downloads
    STARTED = 2  # The download url response is now actively being streamed into save_location
    PROGRESS = 3  # An active download made measurable progress
    COMPLETED = 4  # Download has completed without errors
    PAUSED = 5  # Download put on hold, will not go to active downloads unless specifically forced to
    STOPPED = 6  # Download was stopped. Does not prevent regular restart by calling download()
    FAILED = 7  # Active downloaded stopped because of an error
    CANCELED = 8  # Download was stopped, all partial progress and state info about it deleted
    REQUEUE = 9  # Internal state to stop active and immediately requeue again


class DownloadManager:
    """
    A DownloadManager that provides an interface to manage and retry downloads.

    First, you need to create a Download object, then pass the Download object to the
    DownloadManager download or download_now method to download it.
    """

    CANCEL_STATES = [
        DownloadState.PAUSED,
        DownloadState.STOPPED,
        DownloadState.FAILED,
        DownloadState.CANCELED,
        DownloadState.REQUEUE
    ]

    STATE_DOWNLOAD_CALLBACKS = {
        DownloadState.COMPLETED: lambda d, *a: d.finish(),
        DownloadState.CANCELED: lambda d, *a: d.cancel(),
        DownloadState.FAILED: lambda d, *a: d.cancel(),
        DownloadState.STOPPED: lambda d, *a: d.cancel(),
        DownloadState.PROGRESS: lambda d, state, percent: d.set_progress(percent)
    }

    def __init__(self, session: Session, config: Config):
        """
        Create a new DownloadManager Object

        Args:
            This initializer takes no arguments
        """
        self.session = session
        self.config = config

        # A queue for small frontend assets (thumbnails, icons)
        self.__asset_queue = queue.PriorityQueue()

        # A queue for games and other long-running downloads
        self.__game_queue = queue.PriorityQueue()

        # The queues and associated limits
        self.queues = {
            self.__asset_queue: UI_DOWNLOAD_THREADS,
            self.__game_queue: config.max_parallel_game_downloads
        }

        self.__cancel = {}
        # Weak so completed downloads do not accumulate here for the process lifetime
        self.__cleaned = weakref.WeakSet()
        self.workers = {}
        # The list of currently active downloads
        # These are items not in the queue, but currently being downloaded
        self._active_downloads_data = {}
        self.active_downloads_lock = threading.RLock()

        # to keep track and prevent re-queueing, because queue.get() would empty it otherwise
        self.queued_downloads = {}

        # members related to download change listener
        self.download_list_change_listener = []
        self.listener_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="download_listener")
        self.fork_listener = True

        self.logger = logging.getLogger("minigalaxy.download_manager.DownloadManager")

        for q, number_threads in self.queues.items():
            self.workers[q] = []
            self.__initialize_workers(q, number_threads)

    @property
    def active_downloads(self):
        """produces a simple list view of the all currently active downloads"""
        with self.active_downloads_lock:
            result = []
            for d in self._active_downloads_data.values():
                result.append(d['download'])
            return result

    def __initialize_workers(self, queue, num_workers):
        for i in range(num_workers):
            download_thread = threading.Thread(target=lambda: self.__download_thread(queue))
            download_thread.start()
            self.workers[queue].append(download_thread)

    def add_active_downloads_listener(self, listener):
        if listener not in self.download_list_change_listener:
            self.download_list_change_listener.append(listener)
            self.listener_thread.submit(self.__init_new_listener, listener)

    def remove_active_downloads_listener(self, listener):
        if listener in self.download_list_change_listener:
            self.download_list_change_listener.remove(listener)

    def __init_new_listener(self, listener):
        self.logger.debug("initialize new download listener")
        with self.active_downloads_lock:
            for download in self.active_downloads:
                self.__call_listener_failsafe(listener, DownloadState.STARTED, download)

            for download in self.queued_downloads:
                self.__call_listener_failsafe(listener, DownloadState.QUEUED, download)

    def __notify_listeners(self, change: DownloadState, download, additional_params=[], download_params=[], forked=None):
        """helper function to notify listeners of changes to the active download list
        Will be used for each atomic add/remove action in the list of active downloads"""
        if not change:
            return

        # must differentiate from False to get default
        if forked is None:
            forked = not self.fork_listener
        if not self.listener_thread:
            # listener thread has been shutdown already, run the notification in the current thread
            forked = True

        if forked:
            self.logger.debug('[%s] NOTIFY:%s - %s, params:%s',
                              threading.current_thread().name, change, download.filename(), download_params)
            for listener in self.download_list_change_listener:
                self.__call_listener_failsafe(listener, change, download, *additional_params)
            self.__download_callback(download, change, *download_params, forked=forked)
        else:
            self.listener_thread.submit(self.__notify_listeners,
                                        change, download,
                                        additional_params=additional_params,
                                        download_params=download_params,
                                        forked=True)

    def __call_listener_failsafe(self, listener, *parameters):
        try:
            listener(*parameters)
        except Exception:
            self.logger.exception("Error while trying to notify listener:")

    def download(self, download, restart_paused=False):
        """
        Add a download or list of downloads to the queue for downloading
        You can download a single Download or a list of Downloads

        Args:
            A single Download or a list of Download objects
        """
        if isinstance(download, Download):
            download = [download]

        paused_downloads = self.config.paused_downloads
        # Assume we've received a list of downloads
        for d in download:
            file = d.save_location
            if self.__is_pending(d):
                # ignore if the file is already pending
                continue

            if d.save_location in paused_downloads:
                self.logger.debug("Download [%s] is paused currently", file)
                if restart_paused:
                    self.config.remove_paused_download(file)
                else:
                    self.__notify_listeners(DownloadState.PAUSED, d)
                    # let paused downloads at least display a rough estimate of where they are
                    self.__notify_listeners(DownloadState.PROGRESS, d, download_params=[paused_downloads[file]])
                    continue

            self.put_in_proper_queue(d)

    def put_in_proper_queue(self, download):
        """Put the download in the proper queue"""

        self.__notify_listeners(DownloadState.QUEUED, download)
        self.__add_to_queued_list(download)

        if download.download_type in [DownloadType.GAME, DownloadType.GAME_UPDATE, DownloadType.GAME_DLC]:
            # Add game types downloads to the game queue
            self.__game_queue.put(QueuedDownloadItem(download, 1))
        else:
            # Add other items to the asset queue
            self.__asset_queue.put(QueuedDownloadItem(download, 0))

    def adjust_game_workers(self, new_amount, stop_active=False):
        """
        This method allows to dynamically change the number of download threads used by the game queue.
        The new number is compared against the current value set in config, afterwards the config value is updated.
          1. When greater, new threads are spawned for this queue.
          2. When smaller, idle threads will orderly terminate until len(workers[game_queue]) == new_amount (TBD)
          2a. Threads which are currently busy will only be actively stopped when stop_active=True is given. (TBD)
              In that case, the download with the least amount of progress is stopped and requeued afterwards
        """

        difference = new_amount - self.config.max_parallel_game_downloads
        if difference == 0 or new_amount < 1:
            return

        self.config.max_parallel_game_downloads = new_amount
        self.queues[self.__game_queue] = new_amount
        if difference > 0:
            self.__initialize_workers(self.__game_queue, difference)
            return

        if not stop_active:
            return

        with self.active_downloads_lock:
            downloads_on_queue = self.__get_active_from_queue(self.__game_queue)
            if len(downloads_on_queue) > new_amount:
                # when stop_active=True, sort by progress and stop the lowest until
                # max workers is reached
                downloads_on_queue.sort(key=lambda d: d.current_progress)
                to_stop = downloads_on_queue[0:abs(difference)]
                self.cancel_download(to_stop, DownloadState.REQUEUE)

    def download_now(self, download):
        """
        Download an item with a higher priority
        Any item with the download_now priority set will get downloaded
        before other items.

        This is useful for things like thumbnails and icons that are important
        for UX responsiveness.

        Args:
            The Download to download
        """
        self.__asset_queue.put(QueuedDownloadItem(download, 0))

    def cancel_download(self, downloads, cancel_state=DownloadState.CANCELED):
        """
        Cancel a download or a list of downloads

        Args:
            A single Download or a list of Download objects
        """
        # Make sure we're always dealing with a list
        if isinstance(downloads, Download):
            downloads = [downloads]

        # Create a dictionary with the keys that are the downloads and the value is True
        # We use this to test for downloads more efficiently
        download_dict = dict(zip(downloads, [True] * len(downloads)))

        self.__cancel_paused_downloads(download_dict, cancel_state)
        self.__cancel_stopped_downloads(download_dict, cancel_state)

        # Next, loop through the downloads queued for download, comparing them to the
        # cancel list
        self.cancel_queued_downloads(download_dict, cancel_state)

        # This follows the previous logic
        # First cancel all the active downloads
        self.cancel_current_downloads(download_dict, cancel_state)

    def cancel_current_downloads(self, download_dict=None, cancel_state=DownloadState.CANCELED):
        """Cancel the current downloads"""

        if not download_dict:
            download_dict = self.active_downloads

        with self.active_downloads_lock:
            for download in self.active_downloads:
                if download in download_dict:
                    self.logger.debug("Canceling download: %s", download.save_location)
                    # mark it for canceling
                    self.__request_download_cancel(download, cancel_state)

    def cancel_queued_downloads(self, download_dict, cancel_state=DownloadState.CANCELED):
        """
        Cancel selected downloads in the queue
        This is called by cancel_download

        Args:
          download_dict is a dictionary of downloads to cancel with values True
        """
        for download in download_dict.keys():
            self.logger.debug("download: {}".format(download))
            for download_queue in self.queues:
                self.__split_queue_for_cancel(download_queue, download, cancel_state)

    def __split_queue_for_cancel(self, download_queue, download, cancel_state):
        """Cancel matching queued items, keeping the rest in their original order.

        Uses get_nowait() throughout: empty()+get() can block forever when a
        worker takes the last item in between the two calls.
        """
        kept = queue.PriorityQueue()
        while True:
            try:
                queued_download = download_queue.get_nowait()
            except queue.Empty:
                break

            item = queued_download.item
            # Test a Download against a QueuedDownloadItem
            should_cancel = download == item or download.save_location == item.save_location
            if should_cancel:
                self.__request_download_cancel(download, cancel_state)
                self.__notify_listeners(cancel_state, download)
            else:
                kept.put(queued_download)
            # Mark the task as "done" to keep counts correct so
            # we can use join() or other functions later
            download_queue.task_done()

        while True:
            try:
                download_queue.put(kept.get_nowait())
            except queue.Empty:
                break

    def cancel_all_downloads(self, cancel_state=DownloadState.CANCELED):
        """Cancel all current downloads queued"""

        self.logger.debug("Canceling all downloads")
        for download_queue in self.queues:
            self.logger.debug("queue length: {}".format(download_queue.qsize()))
            while True:
                try:
                    download = download_queue.get_nowait().item
                except queue.Empty:
                    break
                self.logger.debug("canceling another download: {}".format(download.save_location))
                self.__request_download_cancel(download, cancel_state)
                self.__notify_listeners(cancel_state, download)
                # Mark the task as "done" to keep counts correct so
                # we can use join() or other functions later
                download_queue.task_done()

        self.cancel_current_downloads(cancel_state=cancel_state)

    def shutdown(self):
        with self.active_downloads_lock:
            self.listener_thread.shutdown(cancel_futures=True)
            self.listener_thread = None
            for download_queue in self.queues:
                # Set max_workers per queue to zero.
                # Every download thread will then just die normally after its current wait
                self.queues[download_queue] = 0
            self.cancel_all_downloads(DownloadState.STOPPED)

    def __cancel_paused_downloads(self, downloads, cancel_state=DownloadState.CANCELED):
        paused_downloads = self.config.paused_downloads
        for d in downloads:
            if d.save_location in paused_downloads:
                self.__request_download_cancel(d, cancel_state)
                self.__notify_listeners(cancel_state, d)

    def __cancel_stopped_downloads(self, downloads, cancel_state=DownloadState.CANCELED):
        # this method is pointless for other stop states
        if cancel_state not in [DownloadState.CANCELED, DownloadState.PAUSED]:
            return

        for d in downloads:
            if self.__get_cancel_state(d) is DownloadState.STOPPED:
                self.__request_download_cancel(d, cancel_state)
                self.__notify_listeners(cancel_state, d)

    def __download_thread(self, download_queue):
        """
        The main DownloadManager thread calls this when it is created.
        It checks the queue, starting new downloads when they are available.
        Users of this library should not need to call this.
        """
        while True:
            if download_queue in self.queues:
                max_workers = self.queues[download_queue]
                if len(self.workers[download_queue]) > max_workers:
                    self.logger.debug("Shutting down worker %s because there are more then allowed",
                                      threading.current_thread().ident)
                    self.workers[download_queue].remove(threading.current_thread())
                    # The number of workers was reduced and the current thread is idle:
                    # Exit the thread in an orderly way
                    return

            try:
                download = download_queue.get(block=True, timeout=0.3).item
            except queue.Empty:
                # happens all the time
                continue

            self.__run_download(download, download_queue)

    def __run_download(self, download, download_queue):
        """Run one download and guarantee it reaches exactly one terminal state.

        Nothing may escape this method: an exception used to kill the worker
        thread outright, which left the download registered forever with no
        completion or failure notification, freezing it on the downloads page.
        """
        result, error = DownloadState.FAILED, ""
        if download.terminal_state is not None:
            # a requeued download starts a fresh life cycle
            download.cancel_reason = None if download.terminal_state == DownloadState.REQUEUE else download.cancel_reason
            download.terminal_state = None
            download.error = ""
        try:
            with self.active_downloads_lock:
                self._add_to_active_downloads(download, download_queue)
                self.__remove_from_queued_list(download)

            self.__notify_listeners(DownloadState.STARTED, download)
            result, error = self.__download_file(download)
        except Exception:
            self.logger.exception("Download worker error for %s", download.filename())
            if self.__cancel_requested(download):
                # a user cancel outranks an unexpected crash
                result = self.__get_cancel_state(download) or DownloadState.CANCELED
            else:
                result, error = DownloadState.FAILED, "Unexpected error while downloading"
        finally:
            try:
                if download.terminal_state is None:
                    download.terminal_state = result
                    download.error = error or ""
                    self.__notify_listeners(
                        result, download, additional_params=[error] if error else []
                    )
                    self._remove_from_active_downloads(download)
                    self.__cleanup_meta(download, result)
            except Exception:
                # Nothing may escape here: it would kill the worker and leave the
                # download registered with no terminal state, forever.
                self.logger.exception("Could not finish download %s", download.filename())
            finally:
                # keep queue counts correct so join() and friends stay usable
                download_queue.task_done()

    def __download_file(self, download):
        """
        Attempt to download a file, retrying transient network failures.

        Called by __run_download. Returns the terminal DownloadState and an
        error message; it never raises.
        """
        last_error = ""
        try:
            self.__prepare_location(download.save_location)
            # clear flags from previous attempts
            self.__clear_cancel_state(download)
        except Exception as error:
            self.logger.exception("Could not prepare %s", download.save_location)
            return DownloadState.FAILED, str(error)

        download_attempts = DOWNLOAD_ATTEMPTS
        result = None
        while 0 < download_attempts:
            try:
                start_point, download_mode = self.__get_start_point_and_download_mode(download)
                result = self.__download_operation(
                    download, start_point, download_mode, announce_start=download_attempts == DOWNLOAD_ATTEMPTS
                )
                self.logger.debug("Returning result from _download_operation: {}".format(result))
                break
            except RequestException as e:
                result = DownloadState.FAILED
                self.logger.error("Received error downloading file [%s]: %s", download.url, e)
                last_error = str(e)  # FIXME: need a way to remove token from error
                if download_attempts > 1:
                    # only sleep when there are retries left
                    time.sleep(DOWNLOAD_RETRY_DELAY)
            download_attempts -= 1

        # Successful downloads
        if result is DownloadState.COMPLETED:
            self.logger.debug("Download[%s] finished, thread %s", download.filename(), threading.get_ident())

        # Unsuccessful downloads and cancels
        if not result and self.__cancel_requested(download):
            result = self.__get_cancel_state(download)
            self.logger.debug("Download was canceled: {}, reason: {}".format(download.save_location, str(result)))
            return result, ""
        if not result:
            result = DownloadState.FAILED
        return result, last_error

    def __prepare_location(self, save_location):
        """
        Make sure the download directory exists and the file doesn't already exist

        Args:
            A filename string, where the download should be saved
        """
        # Make sure the directory exists
        save_directory = os.path.dirname(save_location)
        os.makedirs(save_directory, mode=0o755, exist_ok=True)

        # Fail if the file already exists
        if os.path.isdir(save_location):
            shutil.rmtree(save_location)
            self.logger.debug("{} is a directory. Will remove it, to make place for installer.".format(save_location))

    def __get_start_point_and_download_mode(self, download):
        """
        Resume the previous download if possible

        Args:
            The Download to download
        """
        start_point = 0
        download_mode = 'wb'
        if os.path.isfile(download.save_location):
            if self.__is_same_download_as_before(download):
                self.logger.debug("Resuming download {}".format(download.save_location))
                download_mode = 'ab'
                start_point = os.stat(download.save_location).st_size
            else:
                os.remove(download.save_location)
        return start_point, download_mode

    def __download_operation(self, download, start_point, download_mode, announce_start=True):
        """
        Download the file
        This is called by __download_file to actually perform the download

        Args:
            The Download to download
            The start point in the download, specified in bytes
            The file mode to save the file as.
              For example, "wb" to create a new file
              or "ab" to append to a file for download resumes
            Whether to announce zero progress. Suppressed on retries so the bar
            does not jump back to the start every attempt.
        """
        resume_header = {'Range': 'bytes={}-'.format(start_point)}
        timeout = (DOWNLOAD_CONNECT_TIMEOUT, DOWNLOAD_READ_TIMEOUT)
        with self.session.get(download.url, headers=resume_header, stream=True, timeout=timeout) as download_request:
            # stop retries when 404 is received
            if download_request.status_code == 404:
                return DownloadState.FAILED

            downloaded_size = start_point
            if announce_start:
                self.__notify_listeners(DownloadState.PROGRESS, download, download_params=[0])
            file_size = self.__handle_download_size(download_request, download, downloaded_size)

            if file_size == downloaded_size:
                if file_size == 0:
                    raise IncompleteTransfer(f"{download.filename()} returned no data")
                self.__notify_listeners(DownloadState.PROGRESS, download, download_params=[100])
                return DownloadState.COMPLETED

            current_progress = 0
            window_start, window_bytes = time.monotonic(), downloaded_size
            with open(download.save_location, download_mode) as save_file:
                for chunk in download_request.iter_content(chunk_size=DOWNLOAD_CHUNK_SIZE):
                    save_file.write(chunk)
                    downloaded_size += len(chunk)
                    if self.__cancel_requested(download):
                        return None

                    current_progress = self.__update_download_progress(downloaded_size, file_size, current_progress, download)
                    window_start, window_bytes = self.__check_stall(
                        download, downloaded_size, window_start, window_bytes
                    )

        if file_size and downloaded_size < file_size:
            raise IncompleteTransfer(
                f"{download.filename()} stopped after {downloaded_size} of {file_size} bytes"
            )
        if not file_size:
            self.__notify_listeners(DownloadState.PROGRESS, download, download_params=[100])
        return DownloadState.COMPLETED

    def __check_stall(self, download, downloaded_size, window_start, window_bytes):
        """Abort a transfer that is not shifting enough bytes per stall window.

        A plain "time since the last chunk" check is not enough: a server that
        drips a few bytes at a time keeps resetting it while making no real
        progress, and the downloads page would sit there forever.
        """
        now = time.monotonic()
        if now - window_start < DOWNLOAD_STALL_TIMEOUT:
            return window_start, window_bytes
        if downloaded_size - window_bytes < DOWNLOAD_STALL_MIN_BYTES:
            raise DownloadStalled(
                f"{download.filename()} stalled: less than "
                f"{DOWNLOAD_STALL_MIN_BYTES // 1024} KiB in {DOWNLOAD_STALL_TIMEOUT}s"
            )
        return now, downloaded_size

    def __handle_download_size(self, request, download, downloaded_size):
        file_size = None
        try:
            file_size = int(request.headers.get('content-length'))
            if file_size and downloaded_size > 0:
                # we are resuming a partial file. file_size from content-length
                # will not include what we requested to skip over
                file_size += downloaded_size
        except (ValueError, TypeError):
            if download.expected_size:
                self.logger.warning("Couldn't get file size for %s. Use download.expected_size=%s.",
                                    download.save_location, download.expected_size)
                file_size = download.expected_size
            else:
                self.logger.error(f"Couldn't get file size for {download.save_location}. No progress will be shown.")

        if file_size != download.expected_size:
            # update expected_size in download with real values
            download.expected_size = file_size
        return file_size

    def __update_download_progress(self, current_size, total_size, last_progress_value, download):
        if total_size is None:
            # keep progress at 50 percent for files with unknown size.
            # this is rough, but better than no feedback at all
            progress = 50
        else:
            progress = int(current_size / total_size * 100)

        if progress > last_progress_value:
            self.logger.debug('%s: %d / %s * 100 = %s (previous=%s)',
                              download.filename(), current_size, total_size, progress, last_progress_value)
            self.__notify_listeners(DownloadState.PROGRESS, download, download_params=[progress])
            return progress
        else:
            return last_progress_value

    def __is_same_download_as_before(self, download):
        """
        Return true if the download is the same as an item with the same save_location already downloaded.

        Args:
            The Download to check
        """
        file_stats = os.stat(download.save_location)
        # Don't resume for very small files
        if file_stats.st_size < MINIMUM_RESUME_SIZE:
            return False

        size_to_check = DOWNLOAD_CHUNK_SIZE * 5
        # Check first part of the file
        resume_header = {'Range': 'bytes=0-{}'.format(size_to_check - 1)}  # range header is index-0-based
        with self.session.get(download.url, headers=resume_header, stream=True, timeout=30) as download_request:
            if not download_request.ok:
                '''
                Response is not ok, so we can't download the file.
                Raise an error instead of returning False to prevent the potentially correct partial files from being deleted.
                '''
                download_request.raise_for_status()

            content_length = int(download_request.headers.get('content-length'))
            if content_length > size_to_check or download_request.status_code != 206:  # 206: partial content
                self.logger.debug("%s: server does not support http header 'Range' - need to restart download")
                return False

            for chunk in download_request.iter_content(chunk_size=size_to_check):
                with open(download.save_location, "rb") as file:
                    file_content = file.read(size_to_check)
                    return file_content == chunk

    def __download_callback(self, download, state, *params, forked=False):
        """encapsulates invocation of callbacks on Download to assure uniform threading and
        error safeguarding to not kill download threads by uncaught exceptions"""
        if state in DownloadManager.STATE_DOWNLOAD_CALLBACKS:
            if forked:
                callback = DownloadManager.STATE_DOWNLOAD_CALLBACKS[state]
                self.__call_listener_failsafe(callback, download, state, *params)
            else:
                self.listener_thread.submit(self.__download_callback, download, state, *params, forked=True)

    def __is_pending(self, download):
        file = download.save_location
        with self.active_downloads_lock:
            # ignore if the file is already pending
            return file in self._active_downloads_data or file in self.queued_downloads

    def _add_to_active_downloads(self, download, on_queue=None):
        if not on_queue:
            on_queue = self.__game_queue
        with self.active_downloads_lock:
            self._active_downloads_data[download.save_location] = {
                'download': download,
                'queue': on_queue
            }

    def _remove_from_active_downloads(self, download):
        """Remove a download from the list of active downloads"""
        with self.active_downloads_lock:
            save_loc = download.save_location
            if save_loc in self._active_downloads_data:
                self.logger.debug("Removing download %s from active downloads list", save_loc)
                del self._active_downloads_data[save_loc]
            else:
                self.logger.debug("Didn't find download %s in active downloads list", save_loc)

    def __get_active_from_queue(self, queue):
        """Goes through all active downloads and collects all are active in workers from the given queue"""
        with self.active_downloads_lock:
            result = []
            for d in self._active_downloads_data.values():
                if queue == d['queue']:
                    result.append(d['download'])
            return result

    def __add_to_queued_list(self, download):
        with self.active_downloads_lock:
            self.queued_downloads[download.save_location] = download

    def __remove_from_queued_list(self, download):
        with self.active_downloads_lock:
            if download.save_location in self.queued_downloads:
                del self.queued_downloads[download.save_location]

    def __request_download_cancel(self, download, cancel_type=DownloadState.CANCELED):
        """used to separate data structure of self.__cancel from the logic procedure of flagging a download for cancel"""
        if not self.__is_cancel_type(cancel_type):
            raise ValueError(str(cancel_type) + " is not a valid cancel reason")

        self.__cancel[download] = cancel_type
        download.cancel_reason = cancel_type  # temporary addition for feedback by side_effect for LibraryEntry
        with self.active_downloads_lock:
            is_active = download in self.active_downloads
            never_started = download.save_location in self.queued_downloads

        # Active downloads are cleaned up by __run_download once the worker notices
        # the cancel flag. Only downloads that will never be picked up need cleaning
        # here -- otherwise a cancel racing a finished download deletes the file.
        if never_started and not is_active and self.__is_cancel_type(cancel_type):
            self.__cleanup_meta(download, cancel_type)

        # must come after __cleanup_meta, because that might clear the pause flag
        if cancel_type == DownloadState.PAUSED:
            self.config.add_paused_download(download.save_location, download.current_progress)

    def __cancel_requested(self, download):
        return download in self.__cancel

    def __clear_cancel_state(self, download):
        if download in self.__cancel:
            del self.__cancel[download]

    def __get_cancel_state(self, download):
        return self.__cancel.get(download, None)

    def __cleanup_meta(self, download, last_state):
        """depending on the end state of a download, we might want to keep/remove a different set of state data
        about a download. That is what this method controls"""
        # Guard against double cleanup: it can be reached both from
        # __request_download_cancel and from the worker funnel, and on REQUEUE it
        # re-enqueues, which must not happen twice.
        with self.active_downloads_lock:
            if download in self.__cleaned:
                return
            self.__cleaned.add(download)
        self.logger.debug('Cleaning up meta data for: %s', download.filename())
        if last_state in [DownloadState.CANCELED]:
            self.__clear_cancel_state(download)
            if os.path.isfile(download.save_location):
                os.remove(download.save_location)

        if self.__is_cancel_type(last_state) and last_state is not DownloadState.PAUSED:
            self.config.remove_paused_download(download.save_location)

        self.__remove_from_queued_list(download)

        if last_state == DownloadState.REQUEUE:
            with self.active_downloads_lock:
                self.__cleaned.discard(download)
            self.download(download)

    def __is_cancel_type(self, state: DownloadState):
        return state in DownloadManager.CANCEL_STATES
