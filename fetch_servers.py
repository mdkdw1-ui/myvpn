#!/usr/bin/env python3
"""VPN Gate 서버 목록 수집 + OpenVPN 설정 호환성 패치 후 servers.json 저장.

사용법:
  python fetch_servers.py            # servers.json 갱신 (Actions 자동 실행과 동일)
  python fetch_servers.py --dry-run  # 파일은 쓰지 않고 결과만 출력

안전 장치:
  - VPN Gate 응답이 비었거나 필터를 통과한 서버가 MIN_SERVERS 개 미만이면
    servers.json 을 덮어쓰지 않고 종료 코드 1로 끝난다(기존 정상 목록 보존).
  - 쓰기는 임시 파일 → 원자적 교체라 중간에 끊겨도 반쯤 쓴 JSON 이 남지 않는다.
"""
import argparse
import base64
import csv
import io
import json
import os
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API           = "https://www.vpngate.net/api/iphone/"
MIN_SPEED     = 1_000_000      # 1 Mbps
MAX_PING      = 150            # ms
MIN_UPTIME_MS = 86_400_000     # 1일 이상
TOP_N         = 20
RETRIES       = 3
# 이보다 적게 걸러지면 VPN Gate 쪽 일시 장애로 보고 기존 servers.json 을 지킨다.
MIN_SERVERS   = max(1, int(os.environ.get("MYVPN_MIN_SERVERS", "5")))
REQUEST_TIMEOUT = 30

COMPAT_BLOCK = """

# ===== myvpn compatibility patch =====
data-ciphers AES-128-CBC:AES-256-CBC:AES-256-GCM
data-ciphers-fallback AES-128-CBC
auth SHA1
tls-version-min 1.0
tls-cipher DEFAULT:@SECLEVEL=0
verb 3
"""

DROP_PREFIXES = (
    "ns-cert-type",
    "verify-x509-name",
)


def fetch_text(url, timeout=REQUEST_TIMEOUT):
    last_err = None
    for i in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "myvpn/0.2"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            last_err = e
            print(f"retry {i+1}/{RETRIES}: {e}", file=sys.stderr)
            time.sleep(2 * (i + 1))
    raise SystemExit(f"fetch failed: {last_err}")


def parse(text):
    lines = [ln for ln in text.splitlines() if ln and not ln.startswith("*")]
    if not lines:
        return []
    header = lines[0].lstrip("#")
    return list(csv.DictReader(io.StringIO("\n".join([header] + lines[1:]))))


def to_int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


def patch_openvpn_config(b64_str):
    """base64 .ovpn → 호환성 패치 → base64."""
    try:
        decoded = base64.b64decode(b64_str).decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"  ! decode failed: {e}", file=sys.stderr)
        return None

    if not decoded.strip():
        return None

    kept = []
    for line in decoded.splitlines():
        stripped = line.strip().lower()
        if any(stripped.startswith(p) for p in DROP_PREFIXES):
            continue
        kept.append(line)

    patched = "\n".join(kept) + COMPAT_BLOCK
    return base64.b64encode(patched.encode("utf-8")).decode("utf-8")


def filter_servers(rows):
    out = []
    for r in rows:
        ping      = to_int(r.get("Ping"), 9999)
        speed     = to_int(r.get("Speed"), 0)
        uptime_ms = to_int(r.get("Uptime"), 0)
        raw_b64   = (r.get("OpenVPN_ConfigData_Base64") or "").strip()

        if ping <= 0 or ping > MAX_PING:   continue
        if speed < MIN_SPEED:              continue
        if uptime_ms < MIN_UPTIME_MS:      continue
        if not raw_b64:                    continue

        patched = patch_openvpn_config(raw_b64)
        if not patched:
            continue

        out.append({
            "host": r.get("HostName", ""),
            "ip":   r.get("IP", ""),
            "country": r.get("CountryShort", ""),
            "country_long": r.get("CountryLong", ""),
            "ping_ms": ping,
            "speed_mbps": round(speed / 1_000_000, 2),
            "score": to_int(r.get("Score")),
            "uptime_days": round(uptime_ms / 86_400_000, 1),
            "sessions": to_int(r.get("NumVpnSessions")),
            "openvpn_config_base64": patched,
        })

    out.sort(key=lambda s: (s["ping_ms"], -s["speed_mbps"]))
    return out[:TOP_N]


def write_atomic(out_path: Path, text: str):
    """같은 디렉터리에 임시 파일 → os.replace 로 원자적 교체."""
    fd, tmp_name = tempfile.mkstemp(prefix=".servers.", suffix=".json.tmp", dir=str(out_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_name, 0o644)   # mkstemp 는 0600 → 평소 권한으로
        os.replace(tmp_name, out_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(description="VPN Gate 서버 목록 갱신")
    ap.add_argument("--dry-run", action="store_true", help="servers.json 을 쓰지 않고 결과만 출력")
    ap.add_argument("--min-servers", type=int, default=MIN_SERVERS,
                    help=f"이 개수 미만이면 기존 servers.json 유지 후 실패 (기본 {MIN_SERVERS})")
    args = ap.parse_args(argv)

    try:
        text = fetch_text(API)
    except SystemExit as e:
        print(f"ERROR: {e} — 기존 servers.json 을 유지합니다", file=sys.stderr)
        return 1

    rows = parse(text)
    print(f"total: {len(rows)}", file=sys.stderr)
    filtered = filter_servers(rows)
    print(f"passed: {len(filtered)}", file=sys.stderr)

    if len(filtered) < max(1, args.min_servers):
        print(
            f"ERROR: 통과 서버 {len(filtered)}개 < 최소 {args.min_servers}개 — "
            f"VPN Gate 응답 이상으로 보고 servers.json 을 덮어쓰지 않습니다",
            file=sys.stderr,
        )
        return 1

    out_path = Path(__file__).resolve().parent / "servers.json"
    payload = json.dumps({
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "servers": filtered,
    }, ensure_ascii=False, indent=2)

    if args.dry_run:
        print(f"dry-run: would write {len(payload)} chars -> {out_path}", file=sys.stderr)
    else:
        write_atomic(out_path, payload)
        print(f"written: {out_path}", file=sys.stderr)

    for s in filtered:
        print(
            f"  {s['country']:3} {s['ip']:16} "
            f"ping={s['ping_ms']:>3}ms "
            f"speed={s['speed_mbps']:>7.1f}M "
            f"uptime={s['uptime_days']:>5}d",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
