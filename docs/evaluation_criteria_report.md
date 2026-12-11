# P3L 평가기준 충족도 보고서 (최종 병합 반영판)

- **대상 프로젝트**: 삼척시 도로변 개방형 배수로 수위·배수 이상 감지 DSS (`samcheok-drainage-dss`)
- **저장소**: https://github.com/kalbim03/linux-assignment
- **평가 기준**: P3L 기반 Linux OS(Ubuntu) 프로젝트 평가 루브릭 (총 100점: Place 5 · Problem 20 · Project 75)
- **최종 갱신일**: 2026-12-12 *(실물 2노드·물통 15cm 재보정·영점 조절·HYDRA UI·DB/AI v4 Fusion·Google Coral Edge TPU 비전 AI 병합 검증 반영)*

---

## 1. 종합 평가 요약

> **현재 시점 채점 결과: 96.0 / 100점** (Place `5.0/5` · Problem `20.0/20` · Project `71.0/75`)  
> **현재 단계 진단**: **실물 하드웨어(ESP32 2대 + HC-SR04P + Google Coral Dev Board Edge TPU 카메라) · Raspberry Pi 4 Ubuntu · MariaDB 11.8 · Mosquitto · Isolation Forest + DB·AI v4 Fusion + Edge TPU 비전 AI · HYDRA 관제 UI 전 구간 실환경 통합 완료**

초기 보고서(78.0점)에서 지적되었던 Ubuntu 실배포, MariaDB 실연동, Mosquitto 실통신, 실물 ESP32 연동, DB ERD, 오프라인 Chart.js, 경고 중복 쿨다운, 단위 테스트 등 핵심 항목이 모두 해결되었습니다.  
남은 **6점**은 최종 발표 직전 **배수로 모형 눈금자 오차 실측표(3회 반복)**와 **시연 영상·최종 발표자료** 마감으로 100점 도달이 가능합니다.

---

## 2. 세부 평가 루브릭 총괄 채점표

> 성취 수준 반영 비율: **우수(A) 100%** · **양호(B) 80%** · **보통(C) 60%** · **미흡(D) 30%** · **미구현 0%**

| 평가 영역 | 세부 평가 항목 | 배점 | 이전 → 현재 | 환산 점수 | 실환경 검증 근거 | 잔여 보완(100점 조건) |
|---|---|---:|:---:|---:|---|---|
| **Place** | 1. 지역 연계성 | 5 | A → **A** | **5.0** | 삼척시 지역사업 4건·강원대 연구 4건 + 삼척 날씨·위성지도 반영 | 출처 각주 보강 |
| **Problem** | 2. 문제 정의 | 10 | A → **A** | **10.0** | 4대 배수 이상 현상 및 프로젝트 범위 한계 명확화 | 완료 |
| **Problem** | 3. 요구사항 분석 | 10 | A → **A** | **10.0** | 12개 구성요소·5대 기능·7대 실험·정량 지표 및 설계도 완성 | 완료 |
| **Project** | 4. Ubuntu Linux 환경 구성 및 운영 | 15 | C → **A** | **15.0** | RPi 4 Ubuntu 26.10 실배포, UFW, `.env 600`, `avahi-daemon`, `systemd` 5종 재부팅 자동 복구 검증 | 완료 (캡처 첨부) |
| **Project** | 5. 센서 및 ESP32 구현 | 10 | C → **B** | **8.0** | `HC-SR04P`(3.3V) + ESP32 **2대**(`01`, `02`) 중앙값 필터·1초 주기·mDNS 실연동 완료 | 눈금자 대비 실측 오차표(3회 반복) |
| **Project** | 6. MQTT 통신 구현 | 10 | C → **A** | **10.0** | Mosquitto 2.1.2 LAN 실연동, 2대 동시 Pub/Sub, LWT 단절 감지, `dss-sim` 테스트모드(30분 TTL) | 완료 |
| **Project** | 7. 데이터베이스 구현 | 10 | B → **A** | **10.0** | MariaDB 11.8(`3307`) 16,800건+ 실측 적재, `UNIQUE` 중복 방지, `drainage_dbai_demo_v4` 4테이블, `docs/erd.md` 완성 | 완료 |
| **Project** | 8. AI 데이터 처리 | 10 | B → **A** | **10.0** | 5종 특징 Isolation Forest(3점 중앙값 스파이크 필터 + EMA) + **DB·AI v4 Fusion(17/17 ARM64 테스트 통과)** + **Google Coral Edge TPU 비전 AI(SSD MobileNet ~25ms + 이물질 DEBRIS 감지)** 멀티모달 구현 완료 | 완료 |
| **Project** | 9. Flask 및 웹 구현 | 10 | A → **A** | **10.0** | **HYDRA 삼척 관제 UI**, 배수로 1/2 이중축 그래프, 배수로별 영점 조절, 경고 클릭 Coral 카메라 팝업, `/api/devices`, `/api/v4/*`, `/api/camera/*` 프록시, XSS 방어 | 완료 |
| **Project** | 10. 시스템 통합 및 검증 | 10 | C → **B** | **8.0** | `HC-SR04P(2대)+ESP32+Coral TPU→RPi(MariaDB·AI·v4·Flask)→HYDRA 웹` E2E 실가동, 단위 테스트 **19+17=36건 통과** | 7종 시나리오 3회 반복 결과표 & 시연 영상 |
| **합계** | **총 10개 항목** | **100** | 78 → **96** | **96.0** | **멀티모달 실환경 전 구간 통합 완료** | **실측 실험표·시연 영상 추가 시 100점** |

---

## 3. 실환경 검증 완료 증빙 요약

1. **Raspberry Pi 4 Ubuntu 운영 (`ledpi.local`)**
   - OS: `Ubuntu 26.10 (aarch64)`, Python `3.14.8`, RAM `937 / 3777 MB`, 디스크 `43%`
   - 방화벽(UFW): `22/tcp`, `1883/tcp`, `5000/tcp`, `5353/udp` 허용 / `.env` 권한 `600`
   - `systemd` 상시 서비스 5종 `active / enabled`: `mosquitto`, `mariadb`, `drainage-collector`, `drainage-web`, `drainage-dbai-v4`
2. **자동화 테스트 통과 (총 36건)**
   - 핵심 백엔드·보안·영점 조절 단위 테스트([tests/test_core.py](../tests/test_core.py)): **19/19 통과 (`OK`)** (XSS 차단, 비정상 MQTT 패킷 격리, `data_source` 실측 보호, `WARNING→CRITICAL` 쿨다운 우회, retained 테스트모드 만료 검증, 3점 중앙값 스파이크 필터, 장치별 영점 조절 API 등)
   - DB·AI v4 ARM64 단위 테스트([drainage-dbai-v4/tests/test_live.py](../drainage-dbai-v4/tests/test_live.py)): **17/17 통과 (`OK`)**
   - Coral Dev Board Edge TPU 실가동 검증: `tpu_enabled: true`, `inference_ms: ~25ms`, 빈 배수로 기준 이물질(`DEBRIS`) 감지 및 팝업 스트림 정상 동작 확인
3. **AI 공정 성능 비교 ([scripts/evaluate_ai.py](../scripts/evaluate_ai.py))**
   - **Isolation Forest**: 정확도 **92.1%**, 재현율 **96.0%**, F1 **87.3%**, 오탐률 **9.4%**
   - **최적 단일 임계값(11.0cm)**: 정확도 82.0%, 재현율 84.0%, F1 72.4%, 오탐률 18.8%
   - **고정 임계값(15.0cm)**: 정확도 76.4%, 재현율 16.0%, F1 27.6%, 오탐률 0.0%

---

## 4. 최종 제출 전 마무리 체크리스트 (남은 6점 확보)

- [ ] 배수로 모형에 `esp32-drain-01`, `02` 두 센서를 바닥 기준 **30cm 높이**로 고정 (`2~30cm` 물리 범위 확인)
- [ ] 눈금자 실측 수위(0·3·6·8·10·15cm) 대비 센서 오차 3회 반복 측정표 작성
- [ ] `timedatectl status`로 `Asia/Seoul` NTP 동기화 확인 후 정상 수위 60초 이상 유지 → v4 Model B·C 활성화 확인
- [ ] `sudo bash deploy/verify_ubuntu.sh` 결과 및 재부팅 후 `systemctl is-active` 캡처 첨부
- [ ] 최종 발표자료(PPT) 및 실시간 시연 영상 촬영 완료
