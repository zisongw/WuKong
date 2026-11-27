#!/usr/bin/env python3
"""
Fetch real full-resolution Black Myth: Wukong image URLs from Bilibili Wiki
and permanently embed them into IMG_OVERRIDE inside ch2.html, ch3.html, ch4.html, and ch5.html.

Zero third-party dependencies (Python 3 standard library only).
Usage:
    python3 sync_real_images.py
"""

import json
import os
import re
import time
import urllib.parse
import urllib.request

API_URL = "https://wiki.biligame.com/wukong/api.php"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Referer": "https://wiki.biligame.com/wukong/",
}

NOISE_RE = re.compile(
    r"(logo|icon|ui|nav|btn|arrow|star|bg|border|frame|divider|title|banner|"
    r"loading|placeholder|qq|wechat|bilibili|qrcode|edit|search|close|menu|"
    r"header|footer|top|vip|badge)",
    re.IGNORECASE,
)


def api_get(params):
    params = dict(params)
    params["format"] = "json"
    url = API_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def score_file(filename, page_title, kind):
    clean = filename.split(":", 1)[-1]
    if not re.search(r"\.(png|jpg|jpeg|webp)$", clean, re.IGNORECASE):
        return -999
    score = 10
    if NOISE_RE.search(clean):
        score -= 60
    if page_title in clean:
        score += 45
    if kind == "portrait":
        if clean.lower().endswith(".png"):
            score += 15
    elif kind == "scroll":
        if clean.lower().endswith(".jpg"):
            score += 15
    elif kind == "map":
        if not any(k in clean for k in ("\u884c\u65c5\u56fe", "\u843d\u65e5\u56fe", "\u5bd2\u6797\u56fe", "\u7fe0\u677e\u9690\u9662\u56fe", "\u5168\u5730\u56fe")):
            return -999
        if clean.lower().endswith((".jpg", ".jpeg", ".png")):
            score += 65
    elif kind == "scene":
        if clean.lower().endswith(".jpg"):
            score += 20
    elif kind == "icon":
        if clean.lower().endswith(".png"):
            score += 20
    return score


def parse_targets_from_html(html_text):
    m = re.search(r"var WIKI_TARGETS\s*=\s*\[(.*?)\];", html_text, re.S)
    if not m:
        return []
    targets = []
    for obj in re.finditer(r"\{([^}]+)\}", m.group(1)):
        body = obj.group(1)
        km = re.search(r'key\s*:\s*"([^"]+)"', body)
        pm = re.search(r'page\s*:\s*"([^"]+)"', body)
        tm = re.search(r'kind\s*:\s*"([^"]+)"', body)
        hm = re.search(r'fileHint\s*:\s*"([^"]+)"', body)
        if km and pm and tm:
            targets.append({
                "key": km.group(1),
                "page": pm.group(1),
                "kind": tm.group(1),
                "fileHint": hm.group(1) if hm else None,
            })
    return targets


def resolve_targets(targets):
    by_page = {}
    for t in targets:
        by_page.setdefault(t["page"], []).append(t)

    pages = list(by_page.keys())
    file_to_keys = {}

    for i in range(0, len(pages), 15):
        batch = pages[i:i + 15]
        try:
            res = api_get({
                "action": "query",
                "titles": "|".join(batch),
                "prop": "images",
                "imlimit": "max",
                "redirects": "1",
            })
        except Exception as exc:
            print(f"[WARN] Failed page batch {batch}: {exc}")
            continue

        redir = {r["to"]: r["from"] for r in res.get("query", {}).get("redirects", [])}
        for p in res.get("query", {}).get("pages", {}).values():
            images = [im["title"] for im in p.get("images", [])]
            if not images:
                continue
            orig = redir.get(p.get("title", ""), p.get("title", ""))
            tlist = by_page.get(orig) or by_page.get(p.get("title", ""), [])
            for t in tlist:
                chosen = None
                if t["fileHint"]:
                    for fn in images:
                        if t["fileHint"] in fn:
                            chosen = fn
                            break
                if not chosen:
                    ranked = sorted(
                        images,
                        key=lambda fn: score_file(fn, t["page"], t["kind"]),
                        reverse=True,
                    )
                    if ranked and score_file(ranked[0], t["page"], t["kind"]) > 0:
                        chosen = ranked[0]
                if chosen:
                    file_to_keys.setdefault(chosen, []).append(t["key"])
        time.sleep(0.25)

    resolved = {}
    files = list(file_to_keys.keys())
    for i in range(0, len(files), 20):
        batch = files[i:i + 20]
        try:
            res = api_get({
                "action": "query",
                "titles": "|".join(batch),
                "prop": "imageinfo",
                "iiprop": "url",
            })
        except Exception as exc:
            print(f"[WARN] Failed file batch: {exc}")
            continue

        for p in res.get("query", {}).get("pages", {}).values():
            info = p.get("imageinfo") or []
            if not info or "url" not in info[0]:
                continue
            url = info[0]["url"].replace("http://", "https://")
            for k in file_to_keys.get(p.get("title", ""), []):
                resolved[k] = url
        time.sleep(0.25)

    return resolved


def update_file(path):
    if not os.path.exists(path):
        print(f"[SKIP] {path} not found")
        return
    txt = open(path, encoding="utf-8").read()
    targets = parse_targets_from_html(txt)
    print(f"[INFO] {path}: resolving {len(targets)} image targets from BWIKI...")
    mapping = resolve_targets(targets)
    print(f"[OK]   {path}: resolved {len(mapping)} / {len(targets)} real game images")
    if not mapping:
        return
    replacement = "var IMG_OVERRIDE = " + json.dumps(mapping, ensure_ascii=False, indent=2) + ";"
    new_txt, count = re.subn(r"var IMG_OVERRIDE\s*=\s*\{.*?\};", replacement, txt, count=1, flags=re.S)
    if count == 1:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_txt)
        print(f"[SAVED] Updated {path}")
    else:
        print(f"[WARN] Could not locate IMG_OVERRIDE block in {path}")


def main():
    for fn in ("ch2.html", "ch3.html", "ch4.html", "ch5.html"):
        update_file(fn)


if __name__ == "__main__":
    main()
