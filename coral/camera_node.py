#!/usr/bin/env python3
"""
Google Coral Dev Board Edge TPU 비전 AI + MJPEG 스트리밍 노드 (Python 3.7+ 호환)
- 기본 장치: /dev/video1 (USB 웹캠, 640x480 YUY2 -> JPEG)
- 하이브리드 AI 탐지:
  1) Coral Edge TPU (SSD MobileNet COCO): 병/컵/사람 등 실시간 객체 탐지 (~10ms)
  2) 빈 배수로 기준 배경 대비 이물질 감지 (numpy): 나뭇잎/휴지/비닐 등 소형 이물질 탐지
- 엔드포인트:
  - GET  /health       : 카메라 + Edge TPU + 이물질 감지 상태 JSON
  - GET  /stream       : 실시간 바운딩 박스 오버레이 MJPEG 스트림
  - GET  /snapshot     : 최신 오버레이 JPEG 프레임 1장
  - POST /calibrate_bg : 현재 빈 배수로 화면을 이물질 감지 기준 배경으로 저장
  - POST /clear_bg     : 기준 배경 초기화
"""
import argparse
import io
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gi
import numpy as np
from PIL import Image, ImageDraw

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

try:
    from pycoral.adapters import common as coral_common
    from pycoral.adapters import detect as coral_detect
    from pycoral.utils import dataset as coral_dataset
    from pycoral.utils import edgetpu as coral_edgetpu

    HAS_PYCORAL = True
except Exception:
    HAS_PYCORAL = False

DEFAULT_MODEL_PATH = "/usr/share/edgetpudemo/mobilenet_ssd_v1_coco_quant_postprocess_edgetpu.tflite"
DEFAULT_LABELS_PATH = "/usr/share/edgetpudemo/coco_labels.txt"
BG_REF_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bg_ref.npy")

# 흰색 플라스틱 배수로 모형 자체를 가전/변기/싱크대로 오탐하는 배경 구조물 라벨 제외
IGNORED_BG_LABELS = {
    "sink", "toilet", "refrigerator", "oven", "microwave",
    "bathtub", "bed", "couch", "dining table", "chair", "tv", "laptop", "bench",
}


def _largest_component_bbox(mask):
    """순수 파이썬 BFS로 가장 큰 단일 이물질 덩어리의 타이트한 바운딩 박스 반환 (그림자/노출 변화 분리)"""
    h, w = mask.shape
    ys, xs = np.where(mask)
    if ys.size < 8:
        return None, 0
    # 픽셀이 너무 많으면 빠르게 다운샘플링 대신 방문 배열 사용
    visited = np.zeros((h, w), dtype=np.uint8)
    best_count = 0
    best_box = None
    for idx in range(ys.size):
        sy = int(ys[idx])
        sx = int(xs[idx])
        if visited[sy, sx]:
            continue
        stack = [(sy, sx)]
        visited[sy, sx] = 1
        cnt = 0
        min_x = max_x = sx
        min_y = max_y = sy
        while stack:
            cy, cx = stack.pop()
            cnt += 1
            if cx < min_x:
                min_x = cx
            if cx > max_x:
                max_x = cx
            if cy < min_y:
                min_y = cy
            if cy > max_y:
                max_y = cy
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = 1
                    stack.append((ny, nx))
        if cnt > best_count:
            best_count = cnt
            best_box = (min_x, min_y, max_x, max_y)
    return best_box, best_count


class EdgeTpuVisionEngine:
    """Coral Edge TPU 객체 탐지 + 기준 배경 대비 이물질(DEBRIS) 감지기"""

    def __init__(self, model_path=DEFAULT_MODEL_PATH, labels_path=DEFAULT_LABELS_PATH, threshold=0.58):
        self.model_path = model_path
        self.labels_path = labels_path
        self.threshold = threshold
        self.tpu_enabled = False
        self.interpreter = None
        self.labels = {}
        self.input_size = (300, 300)
        self.tpu_error = None

        self._lock = threading.Lock()
        self._ref_gray = None
        self._calibrate_requested = False
        self._debris_streak = 0

        if os.path.exists(BG_REF_PATH):
            try:
                arr = np.load(BG_REF_PATH)
                if arr.shape == (120, 160):
                    self._ref_gray = arr.astype(np.float32)
                    print("[coral-tpu] Loaded saved background reference: {}".format(BG_REF_PATH), flush=True)
            except Exception:
                pass

        self._init_tpu()

    def _init_tpu(self):
        if not HAS_PYCORAL:
            self.tpu_error = "pycoral not installed"
            return
        if not os.path.exists(self.model_path):
            self.tpu_error = "model file not found: " + self.model_path
            return
        try:
            self.interpreter = coral_edgetpu.make_interpreter(self.model_path)
            self.interpreter.allocate_tensors()
            self.input_size = coral_common.input_size(self.interpreter)
            if os.path.exists(self.labels_path):
                self.labels = coral_dataset.read_label_file(self.labels_path)
            self.tpu_enabled = True
            print(
                "[coral-tpu] Edge TPU initialized: {} (input={})".format(self.model_path, self.input_size),
                flush=True,
            )
        except Exception as exc:
            self.tpu_enabled = False
            self.tpu_error = str(exc)
            print("[coral-tpu] Edge TPU init failed: {}".format(exc), flush=True)

    def request_bg_calibration(self):
        with self._lock:
            self._calibrate_requested = True

    def clear_bg_calibration(self):
        with self._lock:
            self._ref_gray = None
            self._calibrate_requested = False
        try:
            if os.path.exists(BG_REF_PATH):
                os.remove(BG_REF_PATH)
        except Exception:
            pass

    def is_bg_calibrated(self):
        with self._lock:
            return self._ref_gray is not None

    def analyze_and_annotate(self, raw_jpeg, quality=78):
        img = Image.open(io.BytesIO(raw_jpeg)).convert("RGB")
        w, h = img.size

        detections = []
        inference_ms = None

        # 1. Coral Edge TPU 객체 탐지
        if self.tpu_enabled and self.interpreter is not None:
            try:
                t0 = time.monotonic()
                _, scale = coral_common.set_resized_input(
                    self.interpreter, img.size, lambda size: img.resize(size, Image.BILINEAR)
                )
                self.interpreter.invoke()
                objs = coral_detect.get_objects(self.interpreter, self.threshold, scale)
                inference_ms = round((time.monotonic() - t0) * 1000.0, 1)
                for obj in objs[:10]:
                    label = str(self.labels.get(obj.id, "obj-{}".format(obj.id))).strip().lower()
                    if label in IGNORED_BG_LABELS:
                        continue
                    bbox = obj.bbox
                    x0 = max(0, int(bbox.xmin))
                    y0 = max(0, int(bbox.ymin))
                    x1 = min(w - 1, int(bbox.xmax))
                    y1 = min(h - 1, int(bbox.ymax))
                    area_ratio = ((x1 - x0) * (y1 - y0)) / float(max(1, w * h))
                    # 화면 55% 이상을 덮는 거대 박스(모형 통 자체)나 상단 고정 지지대 영역 오탐 제외
                    center_y = (y0 + y1) / 2.0
                    if area_ratio > 0.55 or (center_y < h * 0.35 and obj.score < 0.72):
                        continue
                    detections.append(
                        {
                            "label": label,
                            "score": round(float(obj.score), 2),
                            "bbox": [x0, y0, x1, y1],
                        }
                    )
            except Exception as exc:
                self.tpu_error = str(exc)

        # 2. 기준 배경 대비 소형 이물질(DEBRIS) 감지 (160x120 그레이스케일 차분 + 노이즈 완화)
        small_gray = np.asarray(img.resize((160, 120), Image.BILINEAR).convert("L"), dtype=np.float32)
        debris_detected = False
        debris_ratio_pct = 0.0
        debris_bbox = None

        with self._lock:
            if self._calibrate_requested:
                self._ref_gray = small_gray.copy()
                self._calibrate_requested = False
                try:
                    np.save(BG_REF_PATH, self._ref_gray)
                except Exception:
                    pass
            ref = self._ref_gray

        # 바닥 + 배수구 앞 관심영역(ROI): 상단 고정 지지대(0~34%)만 제외하고 돌·이물질 구역 전체 포함 (160x120 기준)
        roi_x0, roi_x1 = 22, 138
        roi_y0, roi_y1 = 42, 114
        cur_roi_raw = small_gray[roi_y0:roi_y1, roi_x0:roi_x1]

        if ref is not None:
            # USB 웹캠 자동노출(AE) 변화 보정 + 밝은 수면 반사광/거품(cur > ref) 제외,
            # 기준 바닥보다 확실히 어두운 실제 이물질(ref - cur > 48)만 감지
            ref_roi_raw = ref[roi_y0:roi_y1, roi_x0:roi_x1]
            illum_shift = float(np.median(cur_roi_raw - ref_roi_raw))
            raw_diff = np.maximum(0.0, ref_roi_raw - (cur_roi_raw - illum_shift))
            diff_thresh = 48.0
        else:
            # 기준 배경 미설정 시에도 밝은 배수로 바닥 대비 뚜렷한 어두운 이물질(돌/낙엽 등) 자동 감지
            floor_med = float(np.median(cur_roi_raw))
            raw_diff = np.maximum(0.0, floor_med - cur_roi_raw)
            diff_thresh = 54.0

        # 3x3 박스 스무딩으로 물결 반짝임·노이즈 제거
        smooth = (
            raw_diff[:-2, :-2] + raw_diff[:-2, 1:-1] + raw_diff[:-2, 2:]
            + raw_diff[1:-1, :-2] + raw_diff[1:-1, 1:-1] + raw_diff[1:-1, 2:]
            + raw_diff[2:, :-2] + raw_diff[2:, 1:-1] + raw_diff[2:, 2:]
        ) / 9.0
        roi = smooth > diff_thresh
        best_box, best_cnt = _largest_component_bbox(roi)
        debris_ratio_pct = round(float(best_cnt) * 100.0 / float(max(1, roi.size)), 1)
        raw_hit = best_box is not None and best_cnt >= 42 and 1.2 <= debris_ratio_pct <= 45.0
        if raw_hit:
            self._debris_streak = min(10, self._debris_streak + 1)
        else:
            self._debris_streak = 0
        # 3프레임 연속 감지 시에만 확정 (물 채울 때 순간 수면 굴절·거품 오탐 차단)
        if raw_hit and self._debris_streak >= 3:
            bx0, by0, bx1, by1 = best_box
            debris_detected = True
            sx = w / 160.0
            sy = h / 120.0
            debris_bbox = [
                max(0, int((bx0 + roi_x0 + 1) * sx) - 4),
                max(26, int((by0 + roi_y0 + 1) * sy) - 4),
                min(w - 1, int((bx1 + roi_x0 + 1) * sx) + 4),
                min(h - 1, int((by1 + roi_y0 + 1) * sy) + 4),
            ]

        # 3. 바운딩 박스 + 바닥 ROI 가이드 + 상단 Edge TPU HUD 오버레이
        draw = ImageDraw.Draw(img)

        # 바닥 감시 구역(ROI) 안내 테두리 (항상 은은한 파란 사각형 표시)
        sx = w / 160.0
        sy = h / 120.0
        draw.rectangle(
            [int(roi_x0 * sx), int(roi_y0 * sy), int(roi_x1 * sx), int(roi_y1 * sy)],
            outline=(56, 189, 248),
        )

        # 이물질 박스 (주황/빨강)
        if debris_detected and debris_bbox:
            x0, y0, x1, y1 = debris_bbox
            for pad in (0, 1, 2):
                draw.rectangle([x0 - pad, y0 - pad, x1 + pad, y1 + pad], outline=(255, 87, 34))
            tag = "DEBRIS {:.1f}%".format(debris_ratio_pct)
            tw = len(tag) * 7 + 10
            ty = max(28, y0 - 18)
            draw.rectangle([x0, ty, x0 + tw, ty + 16], fill=(220, 38, 38))
            draw.text((x0 + 5, ty + 3), tag, fill=(255, 255, 255))

        # Edge TPU 객체 박스 (형광 시안/초록)
        for det in detections:
            x0, y0, x1, y1 = det["bbox"]
            for pad in (0, 1):
                draw.rectangle([x0 - pad, y0 - pad, x1 + pad, y1 + pad], outline=(16, 220, 150))
            tag = "{} {}%".format(det["label"], int(det["score"] * 100))
            tw = len(tag) * 7 + 10
            ty = max(28, y0 - 18)
            draw.rectangle([x0, ty, x0 + tw, ty + 16], fill=(6, 95, 70))
            draw.text((x0 + 5, ty + 3), tag, fill=(255, 255, 255))

        # 상단 HUD 바
        draw.rectangle([0, 0, w, 24], fill=(15, 23, 42))
        tpu_txt = "EDGE TPU {:.1f}ms".format(inference_ms) if inference_ms is not None else "EDGE TPU STANDBY"
        bg_txt = (
            "DEBRIS {:.1f}%!".format(debris_ratio_pct)
            if debris_detected
            else ("BG-REF OK" if ref is not None else "BG-REF UNSET")
        )
        hud = "CORAL {} | OBJ: {} | {}".format(tpu_txt, len(detections), bg_txt)
        hud_color = (255, 130, 130) if debris_detected else (94, 234, 212)
        draw.text((8, 6), hud, fill=hud_color)

        out = io.BytesIO()
        img.save(out, format="JPEG", quality=quality)
        return out.getvalue(), {
            "tpu_enabled": self.tpu_enabled,
            "inference_ms": inference_ms,
            "detections": [{"label": d["label"], "score": d["score"]} for d in detections],
            "bg_calibrated": ref is not None,
            "debris_detected": debris_detected,
            "debris_ratio_pct": debris_ratio_pct,
        }


class CoralCameraCapture:
    def __init__(self, device="/dev/video1", width=640, height=480, fps=15, quality=75, enable_ai=True):
        self.device = device
        self.width = width
        self.height = height
        self.fps = fps
        self.quality = quality
        self.enable_ai = enable_ai

        self._raw_cond = threading.Condition()
        self._raw_frame = None
        self._raw_seq = 0

        self._cond = threading.Condition()
        self._frame = None
        self._frame_seq = 0
        self._last_frame_ts = 0.0
        self._pipeline = None
        self._running = False
        self._error = None

        self.vision = EdgeTpuVisionEngine() if enable_ai else None
        self._ai_meta = {
            "tpu_enabled": bool(self.vision and self.vision.tpu_enabled),
            "inference_ms": None,
            "detections": [],
            "bg_calibrated": False,
            "debris_detected": False,
            "debris_ratio_pct": 0.0,
        }
        self._worker_thread = None

    def start(self):
        Gst.init(None)
        pipeline_str = (
            "v4l2src device={} ! "
            "video/x-raw,format=YUY2,width={},height={},framerate={}/1 ! "
            "videoconvert ! "
            "jpegenc quality={} ! "
            "appsink name=sink emit-signals=true sync=false max-buffers=1 drop=true"
        ).format(self.device, self.width, self.height, self.fps, self.quality)
        self._pipeline = Gst.parse_launch(pipeline_str)
        sink = self._pipeline.get_by_name("sink")
        sink.connect("new-sample", self._on_new_sample)

        ret = self._pipeline.set_state(Gst.State.PLAYING)
        if ret == Gst.StateChangeReturn.FAILURE:
            self._error = "Failed to start GStreamer pipeline on {}".format(self.device)
            raise RuntimeError(self._error)
        self._running = True

        if self.enable_ai and self.vision is not None:
            self._worker_thread = threading.Thread(target=self._ai_loop, daemon=True)
            self._worker_thread.start()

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
            if self.enable_ai and self.vision is not None:
                with self._raw_cond:
                    self._raw_frame = data
                    self._raw_seq += 1
                    self._raw_cond.notify_all()
            else:
                with self._cond:
                    self._frame = data
                    self._frame_seq += 1
                    self._last_frame_ts = time.time()
                    self._cond.notify_all()
        return Gst.FlowReturn.OK

    def _ai_loop(self):
        last_seq = 0
        while self._running:
            with self._raw_cond:
                if self._raw_frame is None or self._raw_seq == last_seq:
                    self._raw_cond.wait(timeout=1.0)
                raw = self._raw_frame
                last_seq = self._raw_seq
            if not raw:
                continue
            try:
                annotated, meta = self.vision.analyze_and_annotate(raw, quality=self.quality)
                with self._cond:
                    self._frame = annotated
                    self._frame_seq += 1
                    self._last_frame_ts = time.time()
                    self._ai_meta = meta
                    self._cond.notify_all()
            except Exception as exc:
                with self._cond:
                    self._frame = raw
                    self._frame_seq += 1
                    self._last_frame_ts = time.time()
                    self._error = str(exc)
                    self._cond.notify_all()

    def calibrate_background(self):
        if self.vision is not None:
            self.vision.request_bg_calibration()
            return True
        return False

    def clear_background(self):
        if self.vision is not None:
            self.vision.clear_bg_calibration()
            return True
        return False

    def get_frame(self, last_seq=0, timeout=2.0):
        with self._cond:
            if self._frame is None or self._frame_seq == last_seq:
                self._cond.wait(timeout=timeout)
            return self._frame, self._frame_seq

    def get_status(self):
        with self._cond:
            has_frame = self._frame is not None
            age = round(time.time() - self._last_frame_ts, 2) if has_frame else None
            st = {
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
            st.update(self._ai_meta)
            return st

    def stop(self):
        self._running = False
        with self._raw_cond:
            self._raw_cond.notify_all()
        if self._pipeline is not None:
            self._pipeline.set_state(Gst.State.NULL)
            self._pipeline = None


def make_handler(camera):
    class CameraHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            return

        def _send_cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")

        def _send_json(self, code, obj):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self._send_cors()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.send_response(204)
            self._send_cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path == "/calibrate_bg":
                ok = camera.calibrate_background()
                self._send_json(200, {"ok": ok, "message": "empty drainage reference captured"})
                return
            if path == "/clear_bg":
                ok = camera.clear_background()
                self._send_json(200, {"ok": ok, "message": "reference cleared"})
                return
            self.send_error(404, "Not found")

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/health"):
                self._send_json(200, camera.get_status())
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
                            + "Content-Length: {}\r\n\r\n".format(len(frame)).encode("ascii")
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
    parser = argparse.ArgumentParser(description="Coral Dev Board Edge TPU Vision & MJPEG Camera Node")
    parser.add_argument("--device", default=os.getenv("CAMERA_DEVICE", "/dev/video1"))
    parser.add_argument("--host", default=os.getenv("CAMERA_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("CAMERA_PORT", "8090")))
    parser.add_argument("--width", type=int, default=int(os.getenv("CAMERA_WIDTH", "640")))
    parser.add_argument("--height", type=int, default=int(os.getenv("CAMERA_HEIGHT", "480")))
    parser.add_argument("--fps", type=int, default=int(os.getenv("CAMERA_FPS", "15")))
    parser.add_argument("--quality", type=int, default=int(os.getenv("CAMERA_QUALITY", "75")))
    parser.add_argument("--no-ai", action="store_true", help="Disable Edge TPU / debris overlay")
    args = parser.parse_args()

    cam = CoralCameraCapture(
        device=args.device,
        width=args.width,
        height=args.height,
        fps=args.fps,
        quality=args.quality,
        enable_ai=not args.no_ai,
    )
    cam.start()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(cam))
    server.daemon_threads = True

    def _shutdown(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    print(
        "[coral-camera] streaming {} ({}x{}@{}fps, tpu={}) on http://{}:{}/stream".format(
            args.device,
            args.width,
            args.height,
            args.fps,
            bool(cam.vision and cam.vision.tpu_enabled),
            args.host,
            args.port,
        ),
        flush=True,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()
        cam.stop()


if __name__ == "__main__":
    main()
