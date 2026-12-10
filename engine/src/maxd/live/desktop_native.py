"""On-demand macOS ScreenCaptureKit and VideoToolbox adapter (PyObjC)."""

# basedpyright: reportAny=false, reportExplicitAny=false, reportUntypedBaseClass=false

import logging
import threading
import time
from collections.abc import Callable
from importlib import import_module
from typing import Any, cast

from maxd.live.desktop_capture import DesktopLiveError
from maxd.live.desktop_frames import DesktopPicture, desktop_size
from maxd.live.desktop_lifetime import EncodeSlot, SampleHealth

CM = import_module("CoreMedia")
SCK = import_module("ScreenCaptureKit")
VT = import_module("VideoToolbox")
Quartz = import_module("Quartz")
objc = import_module("objc")
NSObject = import_module("Foundation").NSObject

FPS = 36
AVERAGE_BITRATE = 1_500_000
_LIMIT_BYTES_PER_SECOND = 220_000
_PIXEL_FORMAT = 875704438  # 420v, native bi-planar YUV for the hardware encoder.
_ANSWER_SECONDS = 5
_USER_DECLINED = -3801
_LOG = logging.getLogger(__name__)

# Pass the session as its CF type, not an opaque pointer, for property configuration.
objc.registerCFSignature(  # type: ignore[attr-defined]
    "VTCompressionSessionRef", b"^{OpaqueVTCompressionSession=}", VT.VTCompressionSessionGetTypeID()
)


def _unavailable(message: str) -> DesktopLiveError:
    return DesktopLiveError("desktop_unavailable", message)


def _permission() -> DesktopLiveError:
    return DesktopLiveError(
        "screen_recording_required", "Allow Screen Recording for Max on the Mac."
    )


def _require_display() -> None:
    session = Quartz.CGSessionCopyCurrentDictionary()
    if session is None:
        raise _unavailable("No Mac desktop session is available.")
    if session.get("CGSSessionScreenIsLocked"):
        raise DesktopLiveError("desktop_locked", "Unlock the Mac to watch its desktop.")
    if Quartz.CGDisplayIsAsleep(Quartz.CGMainDisplayID()):
        raise DesktopLiveError("display_asleep", "Wake the Mac display to watch its desktop.")
    if not Quartz.CGPreflightScreenCaptureAccess():
        raise _permission()


def _check_error(error: Any, message: str) -> None:
    if error is not None:
        status = int(error.code())
        _LOG.warning("desktop_native_rejected", extra={"status": status, "operation": message})
        if status == _USER_DECLINED:
            raise _permission()
        raise _unavailable(message)


def _response(action: Callable[[Callable[[Any], None]], None], message: str) -> None:
    done = threading.Event()
    reply: list[Any] = []

    def complete(error: Any) -> None:
        reply.append(error)
        done.set()

    action(complete)
    if not done.wait(_ANSWER_SECONDS):
        raise TimeoutError(message)
    _check_error(reply[0], message)


def _main_display() -> tuple[Any, tuple[int, int]]:
    done = threading.Event()
    reply: list[tuple[Any, Any]] = []

    def complete(content: Any, error: Any) -> None:
        reply.append((content, error))
        done.set()

    SCK.SCShareableContent.getShareableContentWithCompletionHandler_(complete)
    if not done.wait(_ANSWER_SECONDS):
        raise _unavailable("The Mac did not list its displays.")
    content, error = reply[0]
    _check_error(error, "The Mac could not list its displays.")
    main_id = Quartz.CGMainDisplayID()
    if content is not None:
        for display in content.displays():
            if display.displayID() == main_id:
                mode = Quartz.CGDisplayCopyDisplayMode(main_id)
                return display, (
                    int(Quartz.CGDisplayModeGetPixelWidth(mode)),
                    int(Quartz.CGDisplayModeGetPixelHeight(mode)),
                )
    raise _unavailable("The main Mac display is unavailable.")


def _encoder(width: int, height: int) -> Any:
    status, session = VT.VTCompressionSessionCreate(
        None, width, height, CM.kCMVideoCodecType_H264, None, None, None, None, None, None
    )
    if status != 0:
        raise _unavailable("The Mac could not make an H.264 encoder.")
    try:
        properties = {
            VT.kVTCompressionPropertyKey_RealTime: True,
            VT.kVTCompressionPropertyKey_ProfileLevel: VT.kVTProfileLevel_H264_High_AutoLevel,
            VT.kVTCompressionPropertyKey_AllowFrameReordering: False,
            VT.kVTCompressionPropertyKey_MaxKeyFrameIntervalDuration: 2,
            VT.kVTCompressionPropertyKey_AverageBitRate: AVERAGE_BITRATE,
            VT.kVTCompressionPropertyKey_ExpectedFrameRate: FPS,
            VT.kVTCompressionPropertyKey_DataRateLimits: [_LIMIT_BYTES_PER_SECOND, 1],
        }
        for key, value in properties.items():
            if VT.VTSessionSetProperty(session, key, value) != 0:
                raise _unavailable("The Mac refused a live H.264 setting.")
        if VT.VTCompressionSessionPrepareToEncodeFrames(session) != 0:
            raise _unavailable("The Mac could not prepare its H.264 encoder.")
    except BaseException:
        VT.VTCompressionSessionInvalidate(session)
        raise
    return session


class _StreamOutput(NSObject):
    def stream_didOutputSampleBuffer_ofType_(self, _stream: Any, sample: Any, kind: int) -> None:
        capture = cast(_Capture | None, self.capture)
        if capture is not None and kind == SCK.SCStreamOutputTypeScreen:
            capture.sample(sample)

    def stream_didStopWithError_(self, _stream: Any, error: Any) -> None:
        capture = cast(_Capture | None, self.capture)
        if capture is not None:
            capture.stream_stopped(int(error.code()) if error is not None else 0)


class _Capture:
    _stream: Any
    _output: Any

    def __init__(
        self,
        maximum: tuple[int, int],
        deliver: Callable[[DesktopPicture], None],
        failed: Callable[[DesktopLiveError], None],
    ) -> None:
        _require_display()
        display, pixels = _main_display()
        self._width, self._height = desktop_size(pixels, maximum)
        self._deliver = deliver
        self._failed = failed
        self._key = threading.Event()
        self._key.set()
        self._shutdown = threading.Event()
        self._stopped_by_mac = threading.Event()
        self._sample_lock = threading.Lock()
        self._sample: Any = None
        self._health = SampleHealth(_ANSWER_SECONDS)
        self._slots = threading.BoundedSemaphore(2)
        self._wall_anchor = time.time_ns() - time.monotonic_ns()
        self._worker = threading.Thread(target=self._pulse, name="max-desktop-encoder", daemon=True)
        self._started = False
        self._encoder = _encoder(self._width, self._height)
        try:
            self._stream, self._output = self._screen_stream(display)
        except BaseException:
            VT.VTCompressionSessionInvalidate(self._encoder)
            raise

    def _screen_stream(self, display: Any) -> tuple[Any, Any]:
        config = SCK.SCStreamConfiguration.alloc().init()
        config.setWidth_(self._width)
        config.setHeight_(self._height)
        config.setMinimumFrameInterval_(CM.CMTimeMake(1, FPS))
        config.setPixelFormat_(_PIXEL_FORMAT)
        config.setShowsCursor_(True)
        config.setQueueDepth_(3)
        content = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(display, [])
        output = _StreamOutput.alloc().init()
        output.capture = self
        stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(
            content, config, output
        )
        added, error = stream.addStreamOutput_type_sampleHandlerQueue_error_(
            output, SCK.SCStreamOutputTypeScreen, None, None
        )
        if not added:
            output.capture = None
            _check_error(error, "The Mac refused to capture the display.")
            raise _unavailable("The Mac refused to capture the display.")
        return stream, output

    def start(self) -> None:
        self._started = True
        try:
            _response(
                self._stream.startCaptureWithCompletionHandler_, "Screen capture did not start."
            )
        except TimeoutError as error:
            raise _unavailable(str(error)) from error
        self._worker.start()

    def sample(self, sample: Any) -> None:
        if self._shutdown.is_set():
            return
        attachments = CM.CMSampleBufferGetSampleAttachmentsArray(sample, False)
        status = attachments[0].get(SCK.SCStreamFrameInfoStatus) if attachments else None
        with self._sample_lock:
            if self._shutdown.is_set():
                return
            if status == SCK.SCFrameStatusIdle:
                # A live but unchanged display can still use the last complete image.
                self._health.observe(time.monotonic())
            elif status is None or status == SCK.SCFrameStatusComplete:
                self._health.observe(time.monotonic())
                self._sample = sample

    def request_key(self) -> None:
        self._key.set()

    def _pulse(self) -> None:
        """Encode the newest complete sample, including repeats on an idle display."""
        interval = 1 / FPS
        due = time.monotonic()
        first_frame_deadline = due + _ANSWER_SECONDS
        try:
            while not self._shutdown.is_set():
                with objc.autorelease_pool():
                    self._encode_latest(first_frame_deadline)
                due += interval
                now = time.monotonic()
                if due <= now:
                    due = now + interval
                self._shutdown.wait(due - now)
        except DesktopLiveError as error:
            self._fail(error)
        except Exception:
            _LOG.exception("desktop_live_native_capture_failed")
            self._fail(_unavailable("The Mac could not capture a live desktop frame."))

    def _encode_latest(self, first_frame_deadline: float) -> None:
        _require_display()
        with self._sample_lock:
            sample = self._sample
            stale = self._health.stale(time.monotonic())
        if sample is not None:
            if stale:
                raise _unavailable("The Mac stopped delivering desktop frames.")
            self._submit(sample)
        elif time.monotonic() >= first_frame_deadline:
            raise _unavailable("The Mac did not deliver a desktop frame.")

    def _submit(self, sample: Any) -> None:
        pixels = CM.CMSampleBufferGetImageBuffer(sample)
        if pixels is None or not self._slots.acquire(blocking=False):
            return
        forced = self._key.is_set()
        if forced:
            self._key.clear()
        options = {VT.kVTEncodeFrameOptionKey_ForceKeyFrame: True} if forced else None
        slot = EncodeSlot(self._slots.release)
        start = time.monotonic_ns()
        stamp = (self._wall_anchor + start) // 1_000_000

        def finished(status: int, _flags: int, output: Any) -> None:
            if not slot.finish():
                return
            if forced and output is None:
                self._key.set()
            if not self._shutdown.is_set():
                self._encoded(status, output, stamp, (time.monotonic_ns() - start) / 1e6)

        try:
            status = VT.VTCompressionSessionEncodeFrameWithOutputHandler(
                self._encoder,
                pixels,
                CM.CMTimeMake(start // 1000, 1_000_000),
                CM.kCMTimeInvalid,
                options,
                None,
                finished,
            )[0]
        except Exception:
            slot.finish()
            raise
        if status != 0:
            slot.finish()
            _LOG.error("desktop_live_encode_rejected", extra={"status": status})
            self._fail(_unavailable("The H.264 encoder rejected a desktop frame."))

    def _encoded(self, status: int, output: Any, stamp: int, elapsed: float) -> None:
        if status != 0:
            _LOG.error("desktop_live_encode_failed", extra={"status": status})
            self._fail(_unavailable("The Mac could not encode a live desktop frame."))
            return
        if output is None:
            return
        try:
            _require_display()
            block = CM.CMSampleBufferGetDataBuffer(output)
            length = CM.CMBlockBufferGetDataLength(block)
            copied, data = CM.CMBlockBufferCopyDataBytes(block, 0, length, None)
            if copied != 0:
                raise _unavailable("The Mac could not read an encoded desktop frame.")
            attachments = CM.CMSampleBufferGetSampleAttachmentsArray(output, False)
            key = not (attachments and attachments[0].get(CM.kCMSampleAttachmentKey_NotSync))
            config = b""
            if key:
                atoms = CM.CMFormatDescriptionGetExtension(
                    CM.CMSampleBufferGetFormatDescription(output),
                    CM.kCMFormatDescriptionExtension_SampleDescriptionExtensionAtoms,
                )
                config = bytes(atoms["avcC"])
            self._deliver(
                DesktopPicture(
                    self._width, self._height, stamp, bool(key), config, bytes(data), elapsed
                )
            )
        except DesktopLiveError as error:
            self._fail(error)
        except Exception:
            _LOG.exception("desktop_live_native_frame_invalid")
            self._fail(_unavailable("The Mac returned an unreadable desktop frame."))

    def stream_stopped(self, code: int) -> None:
        self._stopped_by_mac.set()
        self._fail(
            _permission()
            if code == _USER_DECLINED
            else _unavailable("The Mac stopped screen capture.")
        )

    def _fail(self, error: DesktopLiveError) -> None:
        if not self._shutdown.is_set():
            self._shutdown.set()
            self._failed(error)

    def _detach(self) -> None:
        removed, error = self._stream.removeStreamOutput_type_error_(
            self._output, SCK.SCStreamOutputTypeScreen, None
        )
        if not removed:
            _check_error(error, "The Mac did not detach the desktop capture output.")
            raise _unavailable("The Mac did not detach the desktop capture output.")

    def close(self) -> None:
        self._shutdown.set()
        with objc.autorelease_pool():
            if self._stream is None:
                return
            self._output.capture = None
            with self._sample_lock:
                self._sample = None
            try:
                # Ask the OS to stop before waiting on any encoder work.
                if self._started and not self._stopped_by_mac.is_set():
                    _response(
                        self._stream.stopCaptureWithCompletionHandler_,
                        "Screen capture did not stop.",
                    )
            finally:
                try:
                    self._detach()
                except Exception:
                    _LOG.exception("desktop_live_output_detach_failed")
                self._stream = self._output = None
                if self._worker.ident is not None:
                    self._worker.join()
                VT.VTCompressionSessionInvalidate(self._encoder)
                self._encoder = None


def open_desktop(
    maximum: tuple[int, int],
    deliver: Callable[[DesktopPicture], None],
    failed: Callable[[DesktopLiveError], None],
) -> _Capture:
    # asyncio's executor threads live beyond a viewer and do not inherit an
    # autorelease pool. Drain framework temporaries, not only Python refs.
    with objc.autorelease_pool():
        capture = _Capture(maximum, deliver, failed)
        try:
            capture.start()
        except BaseException:
            try:
                capture.close()
            except Exception:
                _LOG.exception("desktop_live_open_cleanup_failed")
            raise
        return capture
