"""
AI 이상 탐지(Isolation Forest) vs 단순 임계값(15cm) 정량 비교 검증 스크립트
기획안 8절 평가 지표 출력: 정확도(Accuracy), 정밀도(Precision), 재현율(Recall), 오탐률(FPR)
실행: python -m scripts.evaluate_ai
"""
import numpy as np
from sklearn.metrics import confusion_matrix

from server.ai_model import DrainageAnomalyDetector, extract_features


def build_evaluation_scenarios(seed: int = 7):
    rng = np.random.default_rng(seed)
    samples = []  # (features_dict, ground_truth_anomaly: 0 or 1, scenario_name)

    def run_seq(depths, label, name):
        hist = [depths[0]] * 5
        for d in depths:
            feat = extract_features(float(d), hist, interval_sec=5.0)
            samples.append((feat, label, name))
            hist.append(float(d))
            if len(hist) > 10:
                hist.pop(0)

    # 1. 정상 배수 (완만 상승 후 완만 하강)
    normal_depths = (
        list(2.5 + rng.normal(0, 0.15, 20))
        + list(np.linspace(2.5, 10.5, 16) + rng.normal(0, 0.15, 16))
        + list(np.linspace(10.5, 2.5, 20) + rng.normal(0, 0.15, 20))
    )
    run_seq(normal_depths, 0, "normal")

    # 2. 급격한 수위 상승 (5초당 +3~4cm 급증)
    rapid = [3.0, 6.8, 10.9, 15.2, 19.4, 22.8, 24.5]
    run_seq(rapid[1:], 1, "rapid_rise")

    # 3. 배수 지연 (임계값 15cm 미만인 12~13.5cm에서 장시간 정체 - 단순 임계값은 놓침!)
    delay = list(13.2 + rng.normal(0, 0.08, 12))
    run_seq(delay, 1, "drainage_delay")

    # 4. 불규칙한 수위 변동 (막힘·와류 등으로 급격한 출렁임)
    irregular = [5.0, 11.2, 4.1, 12.8, 3.9, 13.5, 6.2, 14.0]
    run_seq(irregular[1:], 1, "irregular")

    return samples


def calc_metrics(y_true, y_pred):
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    acc = (tp + tn) / max(tp + tn + fp + fn, 1)
    prec = tp / max(tp + fp, 1)
    rec = tp / max(tp + fn, 1)
    fpr = fp / max(fp + tn, 1)
    return {"accuracy": acc, "precision": prec, "recall": rec, "fpr": fpr, "tp": tp, "fp": fp, "fn": fn, "tn": tn}


def main():
    detector = DrainageAnomalyDetector()
    samples = build_evaluation_scenarios()

    y_true = [s[1] for s in samples]
    y_ai = []
    y_thresh = []

    for feat, _, _ in samples:
        _, is_anom = detector.predict(feat)
        y_ai.append(1 if is_anom else 0)
        y_thresh.append(1 if feat["water_depth_cm"] >= 15.0 else 0)

    m_ai = calc_metrics(y_true, y_ai)
    m_th = calc_metrics(y_true, y_thresh)

    print("=== AI(Isolation Forest) vs 단순 임계값(15cm) 성능 비교 ===")
    print(f"총 평가 샘플 수: {len(samples)} (정상 {y_true.count(0)} / 이상 {y_true.count(1)})\n")
    print(f"{'지표':<16} {'Isolation Forest':>18} {'단순 임계값(15cm)':>18}")
    print("-" * 54)
    print(f"{'정확도(Accuracy)':<14} {m_ai['accuracy']*100:>17.1f}% {m_th['accuracy']*100:>17.1f}%")
    print(f"{'정밀도(Precision)':<14} {m_ai['precision']*100:>17.1f}% {m_th['precision']*100:>17.1f}%")
    print(f"{'재현율(Recall)':<15} {m_ai['recall']*100:>17.1f}% {m_th['recall']*100:>17.1f}%")
    print(f"{'오탐률(FPR)':<16} {m_ai['fpr']*100:>17.1f}% {m_th['fpr']*100:>17.1f}%")
    print("-" * 54)
    print(
        f"AI 혼동행렬(TP/FP/FN/TN): {m_ai['tp']}/{m_ai['fp']}/{m_ai['fn']}/{m_ai['tn']} | "
        f"임계값(TP/FP/FN/TN): {m_th['tp']}/{m_th['fp']}/{m_th['fn']}/{m_th['tn']}"
    )


if __name__ == "__main__":
    main()
