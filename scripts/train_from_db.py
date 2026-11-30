"""
실물 배수로 모형에서 수집된 정상(NORMAL) 실측 데이터를 DB(MariaDB/SQLite)에서 불러와
Isolation Forest 모델을 재학습하는 스크립트.

사용 예:
  python -m scripts.train_from_db
  python -m scripts.train_from_db --device-id esp32-drain-01 --contamination 0.03
  python -m scripts.train_from_db --start "2026-12-01 10:00:00" --end "2026-12-01 12:00:00"
"""
import argparse
from typing import List
import numpy as np

from server.ai_model import DrainageAnomalyDetector, FEATURE_NAMES
from server.config import Config
from server.db import Database


def fetch_normal_features(
    db: Database,
    device_id: str,
    start: str = "",
    end: str = "",
    include_all_ok: bool = False,
) -> np.ndarray:
    clauses = ["device_id = %s", "sensor_status = 'ok'", "water_depth_cm IS NOT NULL"]
    params: List[object] = [device_id]

    if not include_all_ok:
        clauses.append("status_label = 'NORMAL'")
    if start:
        clauses.append("measured_at >= %s")
        params.append(start)
    if end:
        clauses.append("measured_at <= %s")
        params.append(end)

    sql = (
        f"SELECT {', '.join(FEATURE_NAMES)} FROM water_level_logs "
        f"WHERE {' AND '.join(clauses)} ORDER BY id ASC"
    )

    with db._connect() as conn:
        cur = conn.cursor()
        cur.execute(db._ph(sql), tuple(params))
        rows = [db._row_to_dict(r) for r in cur.fetchall()]

    valid_rows = [
        [float(r[name]) for name in FEATURE_NAMES]
        for r in rows
        if all(r.get(name) is not None for name in FEATURE_NAMES)
    ]
    return np.array(valid_rows, dtype=float)


def main() -> None:
    parser = argparse.ArgumentParser(description="DB 실측 정상 데이터 기반 Isolation Forest 재학습")
    parser.add_argument("--device-id", default=Config.DEFAULT_DEVICE_ID)
    parser.add_argument("--start", default="", help="학습 데이터 시작 시각 (YYYY-MM-DD HH:MM:SS)")
    parser.add_argument("--end", default="", help="학습 데이터 종료 시각 (YYYY-MM-DD HH:MM:SS)")
    parser.add_argument("--contamination", type=float, default=0.03, help="이상치 비율 추정값")
    parser.add_argument("--min-samples", type=int, default=30, help="최소 필요 정상 샘플 수")
    parser.add_argument(
        "--include-all-ok",
        action="store_true",
        help="초기 정상 실험 구간 전체(sensor_status='ok')를 정상 데이터로 간주하여 학습",
    )
    args = parser.parse_args()

    db = Database()
    X = fetch_normal_features(
        db=db,
        device_id=args.device_id,
        start=args.start,
        end=args.end,
        include_all_ok=args.include_all_ok,
    )

    print(f"[INFO] DB 백엔드: {db.backend} | 대상 장치: {args.device_id}")
    print(f"[INFO] 조회된 정상 특징 샘플 수: {len(X)}개")

    if len(X) < args.min_samples:
        print(
            f"[WARN] 정상 샘플이 최소 기준({args.min_samples}개) 미만입니다. "
            "정상 배수 실험 데이터를 더 수집한 뒤 다시 실행하거나 --min-samples 값을 조정하세요."
        )
        return

    detector = DrainageAnomalyDetector()
    detector.train_and_save(X, contamination=args.contamination)

    means = np.mean(X, axis=0)
    stds = np.std(X, axis=0)
    print(f"[OK] 실측 데이터 {len(X)}건으로 Isolation Forest 재학습 및 저장 완료 -> {detector.model_path}")
    print("\n--- 학습 데이터 특징 요약 ---")
    for name, m, s in zip(FEATURE_NAMES, means, stds):
        print(f"  {name:<20}: 평균 {m:>7.3f} / 표준편차 {s:>6.3f}")
    print("\n※ Raspberry Pi 서비스 반영: sudo systemctl restart drainage-collector drainage-web")


if __name__ == "__main__":
    main()
