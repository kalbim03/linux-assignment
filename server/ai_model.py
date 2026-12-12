"""
Isolation Forest 기반 배수로 수위 이상 탐지 모델
기획안 6-④ 핵심 특징(Feature) 5종 반영:
  1. water_depth_cm     : 현재 수위
  2. rate_cm_per_min    : 수위 상승·하강 속도
  3. rolling_mean_cm    : 최근 평균 수위
  4. rolling_std_cm     : 수위 변동성
  5. drainage_deviation : 정상 배수 패턴과의 차이
"""
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import joblib
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from server.config import Config

FEATURE_NAMES = [
    "water_depth_cm",
    "rate_cm_per_min",
    "rolling_mean_cm",
    "rolling_std_cm",
    "drainage_deviation",
]


def extract_features(current_depth: float, recent_depths: List[float], interval_sec: float = 5.0) -> Dict[str, float]:
    """직전 이력(recent_depths)과 현재 수위로부터 5가지 특징 벡터 계산"""
    window = (recent_depths[-5:] if recent_depths else []) + [current_depth]
    prev_depth = recent_depths[-1] if recent_depths else current_depth

    delta_depth = current_depth - prev_depth
    # 1~2초 주기 초음파 센서 미세 노이즈가 분당 속도로 60배 증폭되는 현상 완화:
    # 기존 절벽식(0.75cm 기준 급점프) 대신 소프트 데드밴드 + 단기 추세 블렌딩 적용
    if interval_sec <= 2.0:
        deadband = 1.2
        if abs(delta_depth) <= deadband:
            effective_delta = 0.0
        else:
            effective_delta = float(np.sign(delta_depth) * (abs(delta_depth) - deadband))
        # 최근 3샘플 이상 있으면 단발 1초 수면 반사 스파이크를 억제하기 위해 구간 추세와 블렌딩
        if len(recent_depths) >= 2:
            trend_delta = (current_depth - recent_depths[-2]) / 2.0
            if abs(trend_delta) <= deadband:
                trend_delta = 0.0
            effective_delta = 0.4 * effective_delta + 0.6 * trend_delta
    else:
        effective_delta = delta_depth

    rate_cm_per_min = (effective_delta / max(interval_sec, 1.0)) * 60.0
    rolling_mean = float(np.mean(window))
    rolling_std = float(np.std(window))
    # 저수위(5cm 미만)에서 물 표면 초음파 미세 반사(±1cm)가 std/deviation을 부풀려 AI 점수가 널뛰는 현상 완화
    if interval_sec <= 2.0 and rolling_mean < 5.0 and rolling_std < 0.85:
        rolling_std = round(rolling_std * 0.25, 3)

    # 정상 배수 패턴 대비 편차:
    # 수위가 일정 수준(>= 6cm) 이상인데 하강하지 않고 정체되거나 급변할수록 편차가 커짐
    if prev_depth >= 6.0:
        expected_next = max(1.0, prev_depth * 0.96)
        drainage_deviation = abs(current_depth - expected_next)
    else:
        drainage_deviation = abs(effective_delta)

    return {
        "delta_depth_cm": round(delta_depth, 3),
        "water_depth_cm": round(current_depth, 3),
        "rate_cm_per_min": round(rate_cm_per_min, 3),
        "rolling_mean_cm": round(rolling_mean, 3),
        "rolling_std_cm": round(rolling_std, 3),
        "drainage_deviation": round(drainage_deviation, 3),
    }


def generate_normal_baseline_dataset(n_samples: int = 800, seed: int = 42) -> np.ndarray:
    """
    실험 데이터 수집 전 초기 모델 학습용 정상 배수 패턴 합성 데이터 생성
    (실제 배수로 모형 정상 실험 데이터 확보 후 train_from_db()로 재학습 가능)
    """
    rng = np.random.default_rng(seed)
    rows: List[List[float]] = []

    depth = 0.0
    history: List[float] = [0.0] * 5

    for i in range(n_samples):
        cycle = i // 60
        phase = i % 60
        # 정상 강우 (15cm 물통 기준): 완전 건조(0cm) + 평시 저수위(~1.8cm) + 약한 비(~6.5cm) + 강한 비(~9.5cm) 완만 상승·배수
        peak_cm = 9.5 if (cycle % 2 == 1) else 6.5
        if phase < 14:
            # 완전 건조 / 바닥 상태 (0.0 cm 유지)
            depth = 0.0 if (phase % 3 != 0) else max(0.0, rng.normal(0.15, 0.12))
            feat = extract_features(depth, history, interval_sec=5.0)
            rows.append([feat[name] for name in FEATURE_NAMES])
            history.append(depth)
            if len(history) > 10:
                history.pop(0)
            continue
        elif phase < 22:
            # 평상시 저수위 유지 (1.0 ~ 2.5 cm)
            target = 1.8 + rng.normal(0, 0.2)
        elif phase < 38:
            # 정상 강우 유입 (완만한 상승: ~0.25~0.50 cm/5s)
            target = min(peak_cm, depth + rng.uniform(0.25, 0.50))
        else:
            # 정상 배수 (완만한 자연 하강 후 0cm 복귀)
            target = max(0.0, depth - rng.uniform(0.25, 0.45))

        depth = max(0.0, target + rng.normal(0, 0.12))
        feat = extract_features(depth, history, interval_sec=5.0)
        rows.append([feat[name] for name in FEATURE_NAMES])
        history.append(depth)
        if len(history) > 10:
            history.pop(0)

    return np.array(rows, dtype=float)


class DrainageAnomalyDetector:
    def __init__(self, model_path: Optional[str] = None):
        self.model_path = Path(model_path or Config.MODEL_PATH)
        self.pipeline: Optional[Pipeline] = None
        self.load_or_train()

    def load_or_train(self) -> None:
        if self.model_path.exists():
            self.pipeline = joblib.load(self.model_path)
        else:
            self.train_and_save(generate_normal_baseline_dataset())

    def train_and_save(self, X_normal: np.ndarray, contamination: float = 0.03) -> None:
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        pipeline = Pipeline(
            steps=[
                ("scaler", StandardScaler()),
                (
                    "iforest",
                    IsolationForest(
                        n_estimators=150,
                        contamination=contamination,
                        random_state=42,
                    ),
                ),
            ]
        )
        pipeline.fit(X_normal)
        # 다중 프로세스(gunicorn 워커 + 수집기) 동시 실행 시 파일 손상 방지를 위한 원자적 저장
        tmp_path = self.model_path.with_name(f"{self.model_path.name}.{os.getpid()}.tmp")
        joblib.dump(pipeline, tmp_path)
        os.replace(tmp_path, self.model_path)
        self.pipeline = pipeline

    def predict(self, features: Dict[str, float]) -> Tuple[float, bool]:
        """
        반환값: (anomaly_score, is_anomaly)
        - anomaly_score: 0~100 스케일 직관적 이상 점수 (높을수록 비정상)
        - is_anomaly: Isolation Forest 이상 판정 여부
        """
        assert self.pipeline is not None
        x = np.array([[features[name] for name in FEATURE_NAMES]], dtype=float)
        # decision_function: 양수=정상, 음수=이상
        raw_score = float(self.pipeline.decision_function(x)[0])

        # 0~100 직관 점수로 정규화:
        # - decision_function == 0.0 은 정확히 65.0점(차트 판정 기준선)에 일치 (판정 경계 불변)
        # - 정상 구간(raw_score > 0)은 0~65점에 넓게 펼쳐 완전 건조/평시 상태가 5~18점대로 직관 표시
        scale = 620.0 if raw_score > 0.0 else 320.0
        normalized_score = float(np.clip(65.0 - raw_score * scale, 0.0, 100.0))
        is_anomaly = normalized_score >= 65.0
        return round(normalized_score, 2), is_anomaly
