# myvpn

Android VPN 앱 **hivpn**에서 쓰는 VPN Gate 공개 릴레이 서버 목록(`servers.json`)을 자동으로 모으고
OpenVPN 설정을 hivpn이 받아들일 수 있게 호환성 패치해 두는 저장소입니다.

## 한눈에

```
[VPN Gate API]  ──(fetch_servers.py, GitHub Actions 6시간마다)──▶  servers.json  ──git pull──▶  Termux update.sh
   vpngate.net/api/iphone/                                     (상위 20대)                  ├─ compat 패치 확인
                                                                                             ├─ measure.py 실측 지연
                                                                                             └─ ~/storage/downloads/myvpn 로 복사
                                                                                                   │
                                                                                             hivpn 앱에서 서버 선택
```

## 파일

| 파일 | 역할 |
| --- | --- |
| `fetch_servers.py` | VPN Gate API를 받아 필터(핑 ≤ 150ms · 속도 ≥ 1Mbps · 가동 ≥ 1일) → 상위 20대를 `ping_ms` 오름차순·속도 내림차순으로 뽑고, 각 서버의 `.ovpn`(base64)에 호환성 패치를 넣어 `servers.json`에 저장 |
| `servers.json` | 봇이 자동 커밋하는 결과물. `updated`(UTC ISO) + `servers[]` |
| `measure.py` | Termux 전용. `~/.myvpn/profiles/<국가>_<IP>.ovpn`이 있는 TCP 서버에 3회 연결해 `measured_ms`를 채우고 정렬(실측 우선 → 속도) |
| `update.sh` | Termux 전용 진입점. pull → 패치 확인 → measure → Download로 복사 → 요약 출력 (5단계) |
| `hello.py` | 파이썬 동작 확인용 한 줄 스크립트 |
| `.github/workflows/refresh.yml` | `refresh-servers` — cron `0 */6 * * *`(UTC) + 수동 실행. `servers.json`이 바뀐 경우에만 `chore: refresh servers.json (with OpenVPN configs)` 커밋을 `main`에 푸시 |

## servers.json 항목

| 필드 | 설명 |
| --- | --- |
| `host` / `ip` | VPN Gate 호스트 이름·IP |
| `country` / `country_long` | 2자리 국가 코드·국가 이름 |
| `ping_ms` | VPN Gate가 보고한 핑 (ms) |
| `speed_mbps` | 보고 속도 (Mbps) |
| `score` | VPN Gate 점수 |
| `uptime_days` | 연속 가동 일수 |
| `sessions` | 접속 세션 수 |
| `openvpn_config_base64` | 호환성 패치가 들어간 `.ovpn`의 base64 |

같은 IP가 두 줄로 나올 수 있습니다(호스트 이름·설정이 다른 별개 항목).

## OpenVPN 호환성 패치 (`COMPAT_BLOCK`)

`ns-cert-type`, `verify-x509-name` 줄은 지우고 아래를 덧붙입니다.

```
data-ciphers AES-128-CBC:AES-256-CBC:AES-256-GCM
data-ciphers-fallback AES-128-CBC
auth SHA1
tls-version-min 1.0
tls-cipher DEFAULT:@SECLEVEL=0
verb 3
```

## 안전 장치 (2026-12-27)

- VPN Gate 응답이 비었거나, 필터를 통과한 서버가 `MYVPN_MIN_SERVERS`(기본 5)개 미만이면
  **`servers.json`을 덮어쓰지 않고 종료 코드 1**로 끝납니다 → Actions 실행이 빨간불로 보이고 커밋도 안 됩니다. 기존 정상 목록이 그대로 남습니다.
- `servers.json` 쓰기는 임시 파일 → `os.replace` 원자적 교체라 중간에 끊겨도 반쯤 쓴 JSON이 남지 않습니다.
- `python fetch_servers.py --dry-run` : 파일을 쓰지 않고 결과만 확인.
- `python fetch_servers.py --min-servers 10` : 최소 개수 임시 지정.

## 자주 쓰는 명령

```bash
# 로컬(Termux) 갱신
bash ~/myvpn/update.sh

# 서버 목록만 미리보기 (Linux/PC)
python3 fetch_servers.py --dry-run

# Actions에서 지금 한 번 갱신
gh workflow run refresh-servers -R mdkdw1-ui/myvpn
```

## 주의

- `refresh.yml`은 `.github/workflows/` 아래라 GitHub App 토큰(워크플로 권한 없음)으로는 수정 푸시가 거부됩니다. 워크플로를 바꾸려면 GitHub 웹에서 직접 편집해야 합니다.
- `measure.py`는 `~/myvpn/servers.json`과 `~/.myvpn/profiles` 경로를 가정합니다(Termux 기준).
