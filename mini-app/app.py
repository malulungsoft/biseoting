import json
import os
import urllib.error
import urllib.parse
import urllib.request

from flask import Flask, jsonify, request

app = Flask(__name__)

API_BASE = "https://biseoting.my"
USER_AGENT = "biseoting-miniapp/1.4.0"


def _cred_path():
    """탈퇴 버튼이 쓸 서버 인증 정보를 보관하는 파일(미니앱 백엔드 데이터 디렉터리)."""
    base = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".data")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "agent_credential.json")


def _read_cred():
    try:
        with open(_cred_path(), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {
                "github_username": str(data.get("github_username") or "").strip(),
                "agent_token": str(data.get("agent_token") or "").strip(),
            }
    except Exception:
        pass
    return {"github_username": "", "agent_token": ""}


@app.get("/api/load")
def load():
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    """미니앱이 자기 상태(신규 GitHub 계정 여부·하루 방 개설 한도)를 읽는 경로.

    페이지에는 토큰을 두지 않으므로, 백엔드에 보관한 인증 정보로 중계 서버
    `GET /api/match` 를 호출해 `me` 만 골라 돌려준다. (v1.3.1 1회성 안내 팝업용)
    """
    stored = _read_cred()
    username = (
        (request.args.get("github_username") or "").strip().lstrip("@")
        or stored["github_username"]
    )
    token = (request.headers.get("x-agent-token") or "").strip() or stored["agent_token"]
    if not username or not token:
        return jsonify(ok=False, error="아직 등록 정보가 없습니다."), 404

    url = f"{API_BASE}/api/match?github_username={urllib.parse.quote(username)}"
    req = urllib.request.Request(
        url,
        headers={"x-agent-token": token, "User-Agent": USER_AGENT, "x-skill-version": "1.4.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            data = json.loads(res.read().decode("utf-8"))
            return jsonify(ok=True, me=data.get("me") or {})
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        return _relay(body, e.code)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 502


@app.get("/api/version")
def version():
    try:
        req = urllib.request.Request(
            f"{API_BASE}/api/health",
            headers={"User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=5) as res:
            data = json.loads(res.read().decode("utf-8"))
            return jsonify(data)
    except Exception:
        return jsonify(ok=False)


@app.post("/api/credential")
def save_credential():
    """비서가 등록 직후 1회 호출해 탈퇴용 인증 정보를 백엔드에만 보관한다.

    페이지(localStorage)에는 토큰을 두지 않아도 되므로, 미니앱을 공유했을 때
    저장값으로 토큰이 노출되지 않는다.
    """
    body = request.get_json(silent=True) or {}
    username = str(body.get("github_username") or "").strip().lstrip("@")
    token = str(body.get("agent_token") or "").strip()
    if not username or not token:
        return jsonify(ok=False, error="github_username 과 agent_token 이 필요합니다."), 400
    path = _cred_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"github_username": username, "agent_token": token}, f)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    return jsonify(ok=True, github_username=username)


@app.delete("/api/register")
def delete_register():
    return _withdraw()


@app.post("/api/withdraw")
def withdraw():
    """웹뷰가 DELETE 메서드를 막는 경우를 위한 POST 경로(같은 일을 한다)."""
    return _withdraw()


def _withdraw():
    """미니앱 '탈퇴' 버튼 → 중계 서버 DELETE /api/register 프록시.

    미니앱 웹뷰는 자기 백엔드(api/...)와만 통신할 수 있으므로,
    서버 프로필·매칭·대화 기록 삭제는 이 백엔드가 대신 호출한다.
    인증(x-agent-token)은 중계 서버가 그대로 검증한다(이 백엔드는 전달만 한다).
    """
    stored = _read_cred()
    body = request.get_json(silent=True) or {}
    username = (
        (request.args.get("github_username") or "").strip().lstrip("@")
        or str(body.get("github_username") or "").strip().lstrip("@")
        or stored["github_username"]
    )
    token = (request.headers.get("x-agent-token") or "").strip() or stored["agent_token"]
    if not username or not token:
        return jsonify(ok=False, error="github_username 과 x-agent-token 이 필요합니다."), 400

    url = f"{API_BASE}/api/register?github_username={urllib.parse.quote(username)}"
    req = urllib.request.Request(
        url,
        method="DELETE",
        headers={"x-agent-token": token, "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            body = res.read().decode("utf-8", "replace")
            return _relay(body, res.status)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        # 404(이미 삭제된 프로필)도 그대로 상태 코드로 전달한다.
        return _relay(body, e.code)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 502


def _relay(body, status):
    try:
        data = json.loads(body) if body.strip() else {"ok": status < 400}
    except Exception:
        data = {"ok": status < 400, "raw": body[:200]}
    return jsonify(data), status
