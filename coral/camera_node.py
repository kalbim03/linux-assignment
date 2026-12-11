#!/usr/bin/env python3
"""
Google Coral Dev Board 카메라 스트리밍 노드 (GStreamer + MJPEG HTTP)
- 기본 장치: /dev/video1 (USB 웹캠, 640x480 YUY2 -> JPEG)
- 엔드포인트:
  - GET /health   : 카메라 노드 상태 JSON
  - GET /stream   : 실시간 MJPEG 스트림 (multipart/x-mixed-replace)
  - GET /snapshot : 최신 JPEG 프레임 1장
"""
import argparse
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402


class CoralCameraCapture:
    def __init__(self, device="/dev/video1", width=640, height=480, fps=15, quality=75):
        self.device = device
        self.width = width
        self.height = height
        self.fps = fps
        self.quality = quality

        self._cond = threading.Condition()
        self._frame = None
        self._frame_seq = 0
        self._last_frame_ts = 0.0
        self._pipeline = None
        self._running = False
        self._error = None

    def start(self):
        Gst.init(None)
        pipeline_str = (
            f"v4l2src device={self.device} ! "
            f"video/x-raw,format=YUY2,width={self.width},height={self.height},framerate={self.fps}/1 ! "
            f"videoconvert ! "
            f"jpegenc quality={self.quality} ! "
            f"appsink name=sink emit-signals=true sync=false max-buffers=1 drop=true"
        )
        self._pipeline = Gst.parse_launch(pipeline_str)
        sink = self._pipeline.get_by_name("sink")
        sink.connect("new-sample", self._on_new_sample)

        ret = self._pipeline.set_state(Gst.State.PLAYING)
        if ret == Gst.StateChangeReturn.FAILURE:
            self._error = f"Failed to start GStreamer pipeline on {self.device}"
            raise RuntimeError(self._error)
        self._running = True

    def _on_new_sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        buf = sample.get_buffer()
        ok, mapinfo = buf.map(Gst.MapFlags.READ)
        if ok:
            try:
                data = bytes(mapinfo.data)
            finally:
                buf.unmap(mapinfo)
            with self._cond:
                self._frame = data
                self._frame_seq += 1
                self._last_frame_ts = time.time()
                self._cond.notify_all()
        return Gst.FlowReturn.OK

    def get_frame(self, last_seq=0, timeout=2.0):
        with self._cond:
            if self._frame is None or self._frame_seq == last_seq:
                self._cond.wait(timeout=timeout)
            return self._frame, self._frame_seq

    def get_status(self):
        with self._cond:
            has_frame = self._frame is not None
            age = round(time.time() - self._last_frame_ts, 2) if has_frame else None
            return {
                "status": "ok" if (self._running and has_frame and (age is not None and age < 5.0)) else "degraded",
                "device": self.device,
                "width": self.width,
                "height": self.height,
                "fps": self.fps,
                "has_frame": has_frame,
                "frame_seq": self._frame_seq,
                "frame_age_sec": age,
                "error": self._error,
            }

    def stop(self):
        self._running = False
        if self._pipeline is not None:
            self._pipeline.set_state(Gst.State.NULL)
            self._pipeline = None


def make_handler(camera: CoralCameraCapture):
    class CameraHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            return

        def _send_cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/health"):
                body = json.dumps(camera.get_status()).encode("utf-8")
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/snapshot":
                frame, _ = camera.get_frame(last_seq=0, timeout=2.0)
                if not frame:
                    self.send_error(503, "Camera frame unavailable")
                    return
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(frame)))
                self.end_headers()
                self.wfile.write(frame)
                return

            if path == "/stream":
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                seq = 0
                try:
                    while True:
                        frame, seq = camera.get_frame(last_seq=seq, timeout=2.0)
                        if not frame:
                            continue
                        header = (
                            b"--frame\r\n"
                            b"Content-Type: image/jpeg\r\n"
                            + f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii")
                        )
                        self.wfile.write(header)
                        self.wfile.write(frame)
                        self.wfile.write(b"\r\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return

            self.send_error(404, "Not found")

    return CameraHandler


def main():
    parser = argparse.ArgumentParser(description="Coral Dev Board MJPEG Camera Node")
    parser.add_argument("--device", default=os.getenv("CAMERA_DEVICE", "/dev/video1"))
    parser.add_argument("--host", default=os.getenv("CAMERA_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("CAMERA_PORT", "8090")))
    parser.add_argument("--width", type=int, default=int(os.getenv("CAMERA_WIDTH", "640")))
    parser.add_argument("--height", type=int, default=int(os.getenv("CAMERA_HEIGHT", "480")))
    parser.add_argument("--fps", type=int, default=int(os.getenv("CAMERA_FPS", "15")))
    parser.add_argument("--quality", type=int, default=int(os.getenv("CAMERA_QUALITY", "75")))
    args = parser.parse_args()

    cam = CoralCameraCapture(
        device=args.device,
        width=args.width,
        height=args.height,
        fps=args.fps,
        quality=args.quality,
    )
    cam.start()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(cam))
    server.daemon_threads = True

    def _shutdown(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    print(
        f"[coral-camera] streaming {args.device} ({args.width}x{args.height}@{args.fps}fps) "
        f"on http://{args.host}:{args.port}/stream",
        flush=True,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()
        cam.stop()


if __name__ == "__main__":
    main()
