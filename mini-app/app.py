"""비서팅 미니앱 백엔드 v1.8.1

역할
  1) 탈퇴 — 미니앱의 '내 프로필 삭제' 버튼이 중계 서버의 프로필·매칭·대화를 즉시 지우도록 프록시한다.
     (v1.5.0: 식별자는 member_key 우선, 예전 github_username 호환)
  2) 내 상태 — 신규 프로필 7일 한도 안내 팝업이 읽는 `me` 값을 중계 서버에서 가져온다.
  3) 대시보드 — 비서가 작은 JSON(내 프로필·후보 카드)만 저장하면, 화면(index.html)이 시작할 때
     api/load 로 받아 그린다. → 비서가 409KB 템플릿을 고칠 필요가 없다(등록·갱신이 빨라진다).
  4) 버전 — 중계 서버 /api/health 의 최신 스킬 버전을 전달한다.
  5) 초대(v1.6.0) — 내 초대 코드·보상 현황·사후 코드 등록·재발급을 중계 서버로 프록시한다.
     (토큰은 이 백엔드에만 있고 화면·응답에는 절대 싣지 않는다.)
  6) 1분 설문(v1.8.0) — 설문 노출 상태 조회·1회 제출을 중계 서버(/api/survey)로 프록시한다.
     (토큰은 이 백엔드에만 있고 화면·응답에는 절대 싣지 않는다.)

보안
  - 토큰은 이 백엔드의 DATA_DIR(기본: ./ .data)에만 저장하고 응답에 절대 싣지 않는다.
  - 대시보드 쓰기(POST api/dashboard)는 저장된 agent_token 과 일치해야 한다(다른 사람이 미니앱 주소를
    알아도 남의 화면 데이터를 바꿀 수 없다). 토큰을 모르는 보기 전용 화면은 읽기(api/load)만 한다.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from flask import Flask, jsonify, request

app = Flask(__name__)

API_BASE = "https://biseoting.my"
APP_SKILL_VERSION = "1.8.1"
USER_AGENT = "biseoting-miniapp/1.8.1"

# 미니앱 카드가 가질 수 있는 상태 (그 외 값은 dashboard 저장에서 걸러 낸다)
ALLOWED_STATUSES = {"agent_chatting", "pending_confirm", "matched", "passed", ""}
MAX_CANDIDATES = 40
MAX_DASHBOARD_BYTES = 262_144  # 256KB — 후보 카드 서사까지 넉넉하고 템플릿(409KB)보다 훨씬 작다


def _data_dir():
    base = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".data")
    os.makedirs(base, exist_ok=True)
    return base


def _cred_path():
    return os.path.join(_data_dir(), "agent_credential.json")


def _dashboard_path():
    return os.path.join(_data_dir(), "dashboard.json")


def _read_json_file(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if data is not None else default
    except Exception:
        return default


def _write_json_file(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass


def _read_cred():
    data = _read_json_file(_cred_path(), {})
    if not isinstance(data, dict):
        data = {}
    return {
        "member_key": str(data.get("member_key") or "").strip(),
        "github_username": str(data.get("github_username") or "").strip().lstrip("@"),
        "pickle_id": str(data.get("pickle_id") or "").strip(),
        "agent_token": str(data.get("agent_token") or "").strip(),
    }


def _identifier_of(cred):
    """중계 서버 식별자: member_key 우선, 예전 github_username 호환."""
    if cred.get("member_key"):
        return ("member_key", cred["member_key"])
    if cred.get("github_username"):
        return ("github_username", cred["github_username"])
    return ("", "")


def _relay_get(path, token, timeout=8):
    req = urllib.request.Request(
        f"{API_BASE}{path}",
        headers={
            "x-agent-token": token,
            "User-Agent": USER_AGENT,
            "x-skill-version": APP_SKILL_VERSION,
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read().decode("utf-8"))


def _relay(body, status):
    try:
        data = json.loads(body) if body.strip() else {"ok": status < 400}
    except Exception:
        data = {"ok": status < 400, "raw": body[:200]}
    return jsonify(data), status


@app.get("/api/load")
def load():
    """화면(index.html)이 시작할 때 부르는 경로.

    비서가 POST api/dashboard 로 저장해 둔 작은 JSON(내 프로필·후보)과
    내 식별자(member_key)를 돌려준다. **토큰은 절대 포함하지 않는다.**
    """
    cred = _read_cred()
    dashboard = _read_json_file(_dashboard_path(), {})
    if not isinstance(dashboard, dict):
        dashboard = {}
    candidates = dashboard.get("candidates")
    if not isinstance(candidates, list):
        candidates = []
    candidates = [c for c in candidates if isinstance(c, dict) and c.get("id") and c.get("handle")]
    my_profile = dashboard.get("my_profile")
    if not isinstance(my_profile, dict):
        my_profile = None
    return jsonify(
        ok=True,
        app_skill_version=APP_SKILL_VERSION,
        backend=True,
        member_key=cred.get("member_key") or None,
        github_username=cred.get("github_username") or None,
        my_profile=my_profile,
        candidates=candidates[:MAX_CANDIDATES],
        has_credential=bool(cred.get("agent_token")),
        updated_at=dashboard.get("updated_at"),
    )


@app.post("/api/dashboard")
def save_dashboard():
    """비서가 후보 카드·내 프로필을 저장하는 경로(작은 JSON만).

    body: {"agent_token": "<등록 때 받은 bst_...>", "my_profile": {...}, "candidates": [...]}
    - 저장된 토큰과 일치할 때만 쓴다(아무나 남의 화면을 바꾸지 못하게).
    - 후보는 id·handle 이 있는 객체 40개까지, 전체 256KB 까지.
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify(ok=False, error="JSON 객체를 보내 주세요."), 400

    cred = _read_cred()
    token = str(body.get("agent_token") or request.headers.get("x-agent-token") or "").strip()
    stored = cred.get("agent_token") or ""
    if not stored:
        return jsonify(ok=False, error="아직 등록 정보가 없습니다. 먼저 POST api/credential 로 토큰을 저장해 주세요."), 409
    if not token or token != stored:
        return jsonify(ok=False, error="x-agent-token(또는 agent_token)이 저장된 값과 다릅니다."), 401

    raw_candidates = body.get("candidates")
    candidates = []
    if raw_candidates is not None:
        if not isinstance(raw_candidates, list):
            return jsonify(ok=False, error="candidates 는 목록이어야 합니다."), 400
        for item in raw_candidates:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("id") or "").strip()[:64]
            handle = str(item.get("handle") or "").strip()[:64]
            if not cid or not handle:
                continue
            status = str(item.get("status") or "")
            if status not in ALLOWED_STATUSES:
                status = ""
            clean = dict(item)
            clean["id"] = cid
            clean["handle"] = handle
            clean["status"] = status
            candidates.append(clean)
        candidates = candidates[:MAX_CANDIDATES]

    my_profile = body.get("my_profile")
    if my_profile is not None and not isinstance(my_profile, dict):
        return jsonify(ok=False, error="my_profile 은 JSON 객체여야 합니다."), 400

    dash = {
        "updated_at": _now_iso(),
        "my_profile": my_profile,
        "candidates": candidates,
    }
    try:
        size = len(json.dumps(dash, ensure_ascii=False).encode("utf-8"))
    except Exception:
        return jsonify(ok=False, error="저장할 수 없는 값이 포함되어 있습니다."), 400
    if size > MAX_DASHBOARD_BYTES:
        return jsonify(ok=False, error=f"대시보드가 너무 큽니다({size}바이트). {MAX_DASHBOARD_BYTES}바이트 이내로 줄여 주세요."), 413

    _write_json_file(_dashboard_path(), dash)
    return jsonify(ok=True, candidates=len(candidates), bytes=size, updated_at=dash["updated_at"])


@app.get("/api/me")
def me():
    """미니앱이 자기 상태(신규 프로필 7일 한도·색·자음)를 읽는 경로."""
    cred = _read_cred()
    kind, value = _identifier_of(cred)
    value = (request.args.get(kind) if kind else "") or value
    token = (request.headers.get("x-agent-token") or "").strip() or cred["agent_token"]
    if not value or not token:
        return jsonify(ok=False, error="아직 등록 정보가 없습니다."), 404

    url = f"/api/match?{kind}={urllib.parse.quote(value)}"
    try:
        data = _relay_get(url, token)
        return jsonify(ok=True, me=data.get("me") or {})
    except urllib.error.HTTPError as e:
        return _relay(e.read().decode("utf-8", "replace"), e.code)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 502


@app.get("/api/version")
def version():
    try:
        req = urllib.request.Request(f"{API_BASE}/api/health", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=5) as res:
            data = json.loads(res.read().decode("utf-8"))
            return jsonify(data)
    except Exception:
        return jsonify(ok=False, app_skill_version=APP_SKILL_VERSION)


# ── v1.6.0 초대 — 중계 서버 프록시 (토큰은 백엔드에서만 쓴다) ───────────────
def _invite_request(path, method="GET", body=None):
    """저장된 인증 정보로 중계 서버의 초대 API를 호출한다. 응답 본문·상태 코드를 그대로 전달한다."""
    cred = _read_cred()
    token = cred.get("agent_token") or ""
    kind, value = _identifier_of(cred)
    if not token or not value:
        return jsonify(ok=False, error="아직 등록 정보가 없습니다."), 404

    query = f"?{kind}={urllib.parse.quote(value)}"
    payload = None
    headers = {
        "User-Agent": USER_AGENT,
        "x-skill-version": APP_SKILL_VERSION,
        "x-agent-token": token,
        "Accept": "application/json",
    }
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(f"{API_BASE}{path}{query}", data=payload, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return _relay(res.read().decode("utf-8", "replace"), res.status)
    except urllib.error.HTTPError as e:
        return _relay(e.read().decode("utf-8", "replace"), e.code)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 502


@app.get("/api/invite")
def invite_status():
    """내 초대 코드·보상 현황(일 단위)·이번 달 인정 인원."""
    return _invite_request("/api/invite")


@app.post("/api/invite/claim")
def invite_claim():
    """가입 24시간 안에 초대 코드를 사후 등록한다(1회)."""
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict) or not str(body.get("invite_code") or "").strip():
        return jsonify(ok=False, error="invite_code 가 필요합니다."), 400
    return _invite_request("/api/invite/claim", "POST", {"invite_code": str(body.get("invite_code")).strip()})


@app.post("/api/invite/rotate")
def invite_rotate():
    """초대 코드 재발급 — 이전 코드는 바로 무효된다."""
    return _invite_request("/api/invite/rotate", "POST", {})


# ── v1.7.1 내 문의 — 중계 서버의 소유자 전용 조회 API 프록시 ─────────────
_INQUIRY_PUBLIC_FIELDS = (
    "id",
    "created_at",
    "category",
    "status",
    "message",
    "reply",
    "replied_at",
)


@app.get("/api/inquiries")
def my_inquiries():
    """내 x-agent-token 으로 확인된 문의·답변만 돌려준다.

    쿼리 파라미터는 중계 서버로 넘기지 않는다(다른 사람 문의를 고를 수 없게).
    응답에는 화면에 필요한 필드만 담고 github_username·contact·토큰은 싣지 않는다.
    """
    cred = _read_cred()
    token = cred.get("agent_token") or ""
    if not token:
        return jsonify(ok=False, error="아직 등록 정보가 없습니다."), 404
    try:
        data = _relay_get("/api/inquiries", token, timeout=10)
    except urllib.error.HTTPError as e:
        return _relay(e.read().decode("utf-8", "replace"), e.code)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 502

    rows = data.get("inquiries") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return jsonify(ok=False, error="문의 응답 형식이 올바르지 않습니다."), 502
    inquiries = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        inquiries.append({key: row.get(key) for key in _INQUIRY_PUBLIC_FIELDS})
    return jsonify(ok=True, inquiries=inquiries)


# ── v1.8.0 1분 설문 — 중계 서버 /api/survey 프록시 ─────────────────────────
# 화면(index.html)은 설문 상태(노출 여부·제출 여부)를 읽고, 답변을 보낸다.
# 토큰은 저장된 것만 쓰고 응답에 싣지 않는다. 화면이 보낸 설문 답변 6개만 넘긴다.
_SURVEY_ANSWER_FIELDS = ("q1", "q2", "q2_other", "q3", "q4", "q5", "q6")


@app.get("/api/survey")
def survey_status():
    """내 설문 상태 — {ok, survey_eligible, survey_submitted, survey_trigger, survey_submitted_at}."""
    return _invite_request("/api/survey")


@app.post("/api/survey")
def survey_submit():
    """설문 1회 제출 — 답변만 중계 서버 POST /api/survey 로 넘긴다."""
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify(ok=False, error="JSON 객체를 보내 주세요."), 400
    payload = {k: body.get(k) for k in _SURVEY_ANSWER_FIELDS if k in body}
    return _invite_request("/api/survey", "POST", payload)


@app.post("/api/credential")
def save_credential():
    """비서가 등록 직후 1회 호출해 탈퇴·내 상태용 인증 정보를 백엔드에만 보관한다.

    body: {"member_key": "mbr_...", "pickle_id": "@handle", "agent_token": "bst_..."}
          (v1.4.x 호환: github_username 만 보내도 저장한다.)
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify(ok=False, error="JSON 객체를 보내 주세요."), 400
    member_key = str(body.get("member_key") or "").strip()
    username = str(body.get("github_username") or "").strip().lstrip("@")
    pickle_id = str(body.get("pickle_id") or "").strip()
    token = str(body.get("agent_token") or "").strip()
    if (not member_key and not username) or not token:
        return jsonify(ok=False, error="member_key(또는 github_username)와 agent_token 이 필요합니다."), 400

    stored = _read_cred()
    payload = {
        # 새 값이 없으면 기존 값을 유지한다(부분 갱신 허용).
        "member_key": member_key or stored.get("member_key", ""),
        "github_username": username or stored.get("github_username", ""),
        "pickle_id": pickle_id or stored.get("pickle_id", ""),
        "agent_token": token,
    }
    _write_json_file(_cred_path(), payload)
    return jsonify(
        ok=True,
        member_key=payload["member_key"] or None,
        github_username=payload["github_username"] or None,
    )


@app.delete("/api/register")
def delete_register():
    return _withdraw()


@app.post("/api/withdraw")
def withdraw():
    """웹뷰가 DELETE 메서드를 막는 경우를 위한 POST 경로(같은 일을 한다)."""
    return _withdraw()


def _withdraw():
    """미니앱 '탈퇴' 버튼 → 중계 서버 DELETE /api/register 프록시."""
    cred = _read_cred()
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        body = {}

    member_key = (
        (request.args.get("member_key") or "").strip()
        or str(body.get("member_key") or "").strip()
        or cred.get("member_key", "")
    )
    username = (
        (request.args.get("github_username") or "").strip().lstrip("@")
        or str(body.get("github_username") or "").strip().lstrip("@")
        or cred.get("github_username", "")
    )
    kind = "member_key" if member_key else ("github_username" if username else "")
    value = member_key or username

    token = (request.headers.get("x-agent-token") or "").strip() or cred["agent_token"]
    if not value or not token:
        return jsonify(ok=False, error="member_key(또는 github_username)와 x-agent-token 이 필요합니다."), 400

    url = f"{API_BASE}/api/register?{kind}={urllib.parse.quote(value)}"
    req = urllib.request.Request(
        url,
        method="DELETE",
        headers={"x-agent-token": token, "User-Agent": USER_AGENT, "x-skill-version": APP_SKILL_VERSION},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            return _relay(res.read().decode("utf-8", "replace"), res.status)
    except urllib.error.HTTPError as e:
        # 404(이미 삭제된 프로필)도 그대로 상태 코드로 전달한다.
        return _relay(e.read().decode("utf-8", "replace"), e.code)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 502


def _now_iso():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
