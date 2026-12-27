#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""비서팅 라운지 템플릿 — 4개 국어 정적 파일 자동 생성 (v1.7.6 → v1.8.0 갱신)

단일 원본 `template/index.html` 만 고치고 이 스크립트를 돌리면
`template/en/index.html` · `template/es/index.html` · `template/ja/index.html`
이 같은 내용으로 다시 만들어집니다.

치환하는 것은 딱 세 가지입니다.
  1) `const DEFAULT_APP_LANG = "ko";`              →  "en" / "es" / "ja"
  2) `<html lang="ko" data-lang="ko" data-wide>`     →  lang / data-lang
  3) `<title>내 비서팅 라운지</title>`               →  그 언어의 제목

나머지(사전 I18N · 화면 · 스크립트)는 원본과 100% 같습니다.

사용법:
    python3 scripts/build_i18n_templates.py          # 3개 파일 생성/갱신
    python3 scripts/build_i18n_templates.py --check  # 파일이 원본과 같은지 확인만
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "template" / "index.html"
LANGS = ["en", "es", "ja"]

# I18N[언어]["내 비서팅 라운지"] 와 같은 값 (스크립트가 아니라 <title> 에 넣는다)
TITLES = {
    "en": "My Biseoting Lounge",
    "es": "Mi lounge de Biseoting",
    "ja": "マイ・ビソティング・ラウンジ",
}

DEFAULT_LANG_RE = re.compile(r'(const DEFAULT_APP_LANG = )"ko"(;)')
HTML_ATTR_RE = re.compile(r'(<html lang=")ko(" data-lang=")ko(")')
TITLE_RE = re.compile(r"<title>내 비서팅 라운지</title>")


def build_one(src: str, lang: str) -> str:
    out, n1 = DEFAULT_LANG_RE.subn(lambda m: m.group(1) + '"%s"' % lang + m.group(2), src)
    out, n2 = HTML_ATTR_RE.subn(lambda m: m.group(1) + lang + m.group(2) + lang + m.group(3), out)
    title = TITLES[lang]
    out, n3 = TITLE_RE.subn("<title>%s</title>" % title, out)
    if (n1, n2, n3) != (1, 1, 1):
        raise SystemExit(
            "template/index.html 에서 치환 대상을 정확히 하나씩 찾지 못했어요: "
            "DEFAULT_APP_LANG=%d html=%d title=%d" % (n1, n2, n3)
        )
    return out


def main() -> int:
    check = "--check" in sys.argv
    src = SRC.read_text(encoding="utf-8")
    changed = []
    for lang in LANGS:
        target = ROOT / "template" / lang / "index.html"
        want = build_one(src, lang)
        if check:
            have = target.read_text(encoding="utf-8") if target.exists() else None
            if have != want:
                print("OUT-OF-DATE: %s" % target.relative_to(ROOT))
                changed.append(lang)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(want, encoding="utf-8")
        print("built %s (%d bytes)" % (target.relative_to(ROOT), len(want.encode("utf-8"))))
    if check:
        if changed:
            print("template/{en,es,ja}/index.html 을 다시 만들려면: python3 scripts/build_i18n_templates.py")
            return 1
        print("OK: template/{en,es,ja}/index.html 이 template/index.html 과 같습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
