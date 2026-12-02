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
    rate_cm_per_min = (delta_depth / max(interval_sec, 1.0)) * 60.0
    rolling_mean = float(np.mean(window))
    rolling_std = float(np.std(window))

    # 정상 배수 패턴 대비 편차:
    # 수위가 일정 수준(>= 6cm) 이상인데 하강하지 않고 정체되거나 급변할수록 편차가 커짐
    expected_next = max(1.0, prev_depth * 0.96) if prev_depth >= 6.0 else prev_depth
    drainage_deviation = abs(current_depth - expected_next)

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

    depth = 2.0
    history: List[float] = [2.0] * 5

    for i in range(n_samples):
        cycle = i // 60
        phase = i % 60
        # 정상 강우도 약한 비(~8cm)부터 강한 비(~14cm)까지 완만 상승·완만 배수 패턴을 포함
        peak_cm = 14.0 if (cycle % 2 == 1) else 9.5
        if phase < 12:
            # 평상시 저수위 유지 (1.5 ~ 3.5 cm)
            target = 2.2 + rng.normal(0, 0.18)
        elif phase < 32:
            # 정상 강우 유입 (완만한 상승: ~0.4~0.75 cm/5s)
            target = min(peak_cm, depth + rng.uniform(0.38, 0.72))
        else:
            # 정상 배수 (완만한 자연 하강: ~0.35~0.65 cm/5s)
            target = max(2.0, depth - rng.uniform(0.35, 0.65))

        depth = max(0.5, target + rng.normal(0, 0.10))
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
        pred = int(self.pipeline.predict(x)[0])  # 1: normal, -1: anomaly

        # 0~100 직관 점수로 정규화 (raw_score 0.0 ≈ 50점, 음수일수록 100에 근접)
        normalized_score = float(np.clip((0.15 - raw_score) / 0.35 * 100.0, 0.0, 100.0))
        is_anomaly = (pred == -1) or (normalized_score >= 65.0)
        return round(normalized_score, 2), is_anomaly
