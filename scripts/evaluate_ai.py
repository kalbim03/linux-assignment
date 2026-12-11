"""
AI 이상 탐지(Isolation Forest) vs 단순 임계값(15cm / 데이터셋 최적 임계값) 정량 비교 검증 스크립트
기획안 8절 평가 지표 출력: 정확도(Accuracy), 정밀도(Precision), 재현율(Recall), 오탐률(FPR)
실행: python -m scripts.evaluate_ai
"""
import numpy as np
from sklearn.metrics import confusion_matrix

from server.ai_model import (
    DrainageAnomalyDetector,
    extract_features,
    generate_normal_baseline_dataset,
)


def build_evaluation_scenarios(seed: int = 7):
    """
    정상 수위 범위(최대 ~14cm 완만 상승·배수)와 비정상 패턴(15cm 미만 배수 지연·불규칙·초기 급상승)의
    수위 대역이 겹치도록 설계하여, 단순 수위 임계값만으로 구분할 수 없는 패턴 탐지 능력을 공정하게 검증
    """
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

    # 1. 정상 배수 (평시 저수위 + 완만한 강우 상승 최대 13.8cm 후 완만 배수)
    normal_depths = (
        list(2.5 + rng.normal(0, 0.12, 18))
        + list(np.linspace(2.5, 13.8, 22) + rng.normal(0, 0.12, 22))
        + list(np.linspace(13.8, 2.5, 24) + rng.normal(0, 0.12, 24))
    )
    run_seq(normal_depths, 0, "normal")

    # 2. 급격한 수위 상승 (5초당 +3.5~4.5cm 급증 - 낮은 수위 구간 포함)
    rapid = [3.0, 6.9, 11.1, 15.4, 19.6, 23.0, 24.8]
    run_seq(rapid[1:], 1, "rapid_rise")

    # 3. 배수 지연 (정상 강우 최대치 13.8cm보다 낮은 11.5~12.2cm에서 배수 없이 장시간 정체)
    delay = list(12.0 + rng.normal(0, 0.06, 12))
    run_seq(delay, 1, "drainage_delay")

    # 4. 불규칙한 수위 변동 (정상 범위 내 4~13cm 구간에서 급격한 출렁임)
    irregular = [5.0, 11.2, 4.1, 12.6, 3.9, 13.1, 6.2, 12.8]
    run_seq(irregular[1:], 1, "irregular")

    return samples


def calc_metrics(y_true, y_pred):
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    acc = (tp + tn) / max(tp + tn + fp + fn, 1)
    prec = tp / max(tp + fp, 1)
    rec = tp / max(tp + fn, 1)
    fpr = fp / max(fp + tn, 1)
    f1 = (2 * prec * rec) / max(prec + rec, 1e-9)
    return {
        "accuracy": acc,
        "precision": prec,
        "recall": rec,
        "fpr": fpr,
        "f1": f1,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
    }


def find_optimal_threshold(depths, y_true):
    best_th = 15.0
    best_m = None
    for th in np.arange(3.0, 25.0, 0.5):
        y_pred = [1 if d >= th else 0 for d in depths]
        m = calc_metrics(y_true, y_pred)
        if best_m is None or m["f1"] > best_m["f1"]:
            best_m = m
            best_th = float(th)
    return best_th, best_m


def main():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmpdir:
        detector = DrainageAnomalyDetector(model_path=str(Path(tmpdir) / "eval_iforest.joblib"))
        # 서비스 모델 파일을 덮어쓰지 않고 임시 경로에서 평가 수행
        detector.train_and_save(generate_normal_baseline_dataset())
        samples = build_evaluation_scenarios()

        y_true = [s[1] for s in samples]
        depths = [s[0]["water_depth_cm"] for s in samples]
        y_ai = []
        y_thresh_15 = []

        for feat, _, _ in samples:
            _, is_anom = detector.predict(feat)
            y_ai.append(1 if is_anom else 0)
            y_thresh_15.append(1 if feat["water_depth_cm"] >= 15.0 else 0)

    m_ai = calc_metrics(y_true, y_ai)
    m_th15 = calc_metrics(y_true, y_thresh_15)
    opt_th, m_opt = find_optimal_threshold(depths, y_true)

    print("=== AI(Isolation Forest) vs 단순 임계값(15cm / 최적 임계값) 성능 비교 ===")
    print(f"총 평가 샘플 수: {len(samples)} (정상 {y_true.count(0)} / 이상 {y_true.count(1)})\n")
    print(f"{'지표':<16} {'Isolation Forest':>16} {'고정 임계값(15cm)':>17} {f'최적 임계값({opt_th:.1f}cm)':>18}")
    print("-" * 71)
    print(f"{'정확도(Accuracy)':<14} {m_ai['accuracy']*100:>15.1f}% {m_th15['accuracy']*100:>16.1f}% {m_opt['accuracy']*100:>17.1f}%")
    print(f"{'정밀도(Precision)':<14} {m_ai['precision']*100:>15.1f}% {m_th15['precision']*100:>16.1f}% {m_opt['precision']*100:>17.1f}%")
    print(f"{'재현율(Recall)':<15} {m_ai['recall']*100:>15.1f}% {m_th15['recall']*100:>16.1f}% {m_opt['recall']*100:>17.1f}%")
    print(f"{'F1 점수':<16} {m_ai['f1']*100:>15.1f}% {m_th15['f1']*100:>16.1f}% {m_opt['f1']*100:>17.1f}%")
    print(f"{'오탐률(FPR)':<16} {m_ai['fpr']*100:>15.1f}% {m_th15['fpr']*100:>16.1f}% {m_opt['fpr']*100:>17.1f}%")
    print("-" * 71)
    print(
        f"AI 혼동행렬(TP/FP/FN/TN): {m_ai['tp']}/{m_ai['fp']}/{m_ai['fn']}/{m_ai['tn']} | "
        f"최적임계값({opt_th:.1f}cm): {m_opt['tp']}/{m_opt['fp']}/{m_opt['fn']}/{m_opt['tn']}"
    )
    print("\n* 참고: 본 결과는 초기 합성 데이터 기반 기준선 검증이며, 실물 배수로 모형 실험 데이터 확보 후")
    print("  `python -m scripts.train_from_db`로 재학습하여 최종 보고서 지표를 산출합니다.")


if __name__ == "__main__":
    main()
