import json
import urllib.request
from flask import Flask, jsonify

app = Flask(__name__)


@app.get("/api/load")
def load():
    return jsonify(ok=True)


@app.get("/api/version")
def version():
    try:
        req = urllib.request.Request(
            "https://biseoting.my/api/health",
            headers={"User-Agent": "biseoting-miniapp/1.2.0"},
        )
        with urllib.request.urlopen(req, timeout=5) as res:
            data = json.loads(res.read().decode("utf-8"))
            return jsonify(data)
    except Exception:
        return jsonify(ok=False)
