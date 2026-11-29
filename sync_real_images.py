#!/usr/bin/env python3
"""
Fetch real full-resolution Black Myth: Wukong image URLs from Bilibili Wiki
using a 3-tier strategy (multi-page images + dimension check, File-namespace
search, and contextual action=parse HTML extraction) and permanently embed them
into IMG_OVERRIDE inside ch2.html, ch3.html, ch4.html, and ch5.html.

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
    r"header|footer|top|vip|badge|\u88c5\u9970|\u8fb9\u6846|\u5e95\u56fe|"
    r"\u6309\u94ae|\u56fe\u6807|\u5206\u5272\u7ebf|\u4e8c\u7ef4\u7801)",
    re.IGNORECASE,
)

THUMB_RE = re.compile(
    r"^(https://patchwiki\.biligame\.com/images/wukong)/thumb/"
    r"([0-9a-f]/[0-9a-f]{2}/[^/?#]+)/[^/?#]+$",
    re.IGNORECASE,
)


def to_full_url(url):
    if not url:
        return ""
    url = url.replace("http://", "https://")
    if url.startswith("//"):
        url = "https:" + url
    m = THUMB_RE.match(url)
    return f"{m.group(1)}/{m.group(2)}" if m else url


def api_get(params):
    params = dict(params)
    params["format"] = "json"
    url = API_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def has_any(text, words):
    return any(w and (w in text) for w in (words or []))


def score_file(filename, target, source_page=""):
    clean = filename.split(":", 1)[-1]
    if not re.search(r"\.(png|jpg|jpeg|webp)$", clean, re.IGNORECASE):
        return -999
    if has_any(clean, target.get("exclude")):
        return -999

    score = 10
    if NOISE_RE.search(clean):
        score -= 60
    if target.get("fileHint") and target["fileHint"] in clean:
        score += 75
    if has_any(clean, target.get("mustMatch")):
        score += 65
    if source_page and source_page in clean:
        score += 35
    if target.get("page") and target["page"] in clean:
        score += 30

    kind = target.get("kind")
    low = clean.lower()
    if kind == "portrait":
        if any(k in clean for k in ("\u5f71\u795e\u56fe", "\u7acb\u7ed8", "\u5934\u76ee", "\u5996\u738b", "\u4eba\u7269")):
            score += 45
        if low.endswith(".png"):
            score += 12
        if any(k in clean for k in ("\u5730\u56fe", "\u4f4d\u7f6e", "\u6210\u5c31", "\u6253\u5750", "\u884c\u65c5\u56fe")):
            score -= 40
    elif kind == "scroll":
        if any(k in clean for k in ("\u753b\u5377", "\u58c1\u753b", "\u7ae0\u672b", "\u63d2\u753b")):
            score += 60
        if low.endswith(".jpg"):
            score += 14
        if any(k in clean for k in ("\u56fe\u6807", "\u5934\u50cf", "\u884c\u65c5\u56fe", "\u5730\u56fe")):
            score -= 50
    elif kind == "scene":
        if any(k in clean for k in ("\u5f71\u795e\u56fe", "\u56fe\u6807", "\u5934\u50cf", "\u7acb\u7ed8", "\u6253\u5750", "\u884c\u65c5\u56fe", "\u5730\u56fe", "\u753b\u5377")):
            score -= 65
        if low.endswith(".jpg"):
            score += 24
    elif kind == "icon":
        if low.endswith(".png"):
            score += 20
        if any(k in clean for k in ("\u846b\u82a6", "\u9152", "\u6cd5\u672f", "\u6cd5\u5b9d", "\u4e39", "\u6839\u5668")):
            score += 25
    elif kind == "map":
        if any(k in clean for k in ("\u5f71\u795e\u56fe", "\u7acb\u7ed8", "\u5934\u50cf", "\u56fe\u6807", "\u5934\u76ee", "\u5996\u738b", "\u6253\u5750")):
            return -999
        map_words = ("\u884c\u65c5\u56fe", "\u843d\u65e5\u56fe", "\u5bd2\u6797\u56fe", "\u7fe0\u677e\u9690\u9662\u56fe", "\u5168\u5730\u56fe", "\u5927\u5730\u56fe", "\u5730\u56fe", "\u56fe\u5377")
        has_map = has_any(clean, map_words) or has_any(clean, target.get("mapHint"))
        has_ch = has_any(clean, target.get("mustMatch"))
        if source_page in ("\u884c\u65c5\u56fe", "\u5730\u56fe"):
            if not has_ch:
                return -999
            score += 95
        else:
            if not has_map:
                return -999
            score += 80
        if any(k in clean for k in ("\u884c\u65c5\u56fe", "\u843d\u65e5\u56fe", "\u5bd2\u6797\u56fe")):
            score += 50
        if low.endswith((".jpg", ".jpeg", ".png")):
            score += 14
    elif kind == "med":
        if "\u6253\u5750" in clean:
            score += 45
    return score


def parse_str_array(body, field):
    m = re.search(rf"{field}\s*:\s*\[([^\]]*)\]", body)
    if not m:
        return None
    return re.findall(r'"([^"]+)"', m.group(1))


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
        wm = re.search(r"minW\s*:\s*(\d+)", body)
        lm = re.search(r"landscape\s*:\s*(true|false)", body)
        if km and pm and tm:
            targets.append({
                "key": km.group(1),
                "page": pm.group(1),
                "pages": parse_str_array(body, "pages") or [pm.group(1)],
                "kind": tm.group(1),
                "fileHint": hm.group(1) if hm else None,
                "mustMatch": parse_str_array(body, "mustMatch"),
                "mapHint": parse_str_array(body, "mapHint"),
                "exclude": parse_str_array(body, "exclude"),
                "fileSearch": parse_str_array(body, "fileSearch"),
                "parsePages": parse_str_array(body, "parsePages"),
                "minW": int(wm.group(1)) if wm else 0,
                "landscape": (lm.group(1) == "true") if lm else False,
            })
    return targets


def info_fits(info, target):
    if not info or "url" not in info:
        return False
    w = info.get("width", 0)
    h = info.get("height", 0)
    if target.get("minW") and w and w < target["minW"]:
        return False
    if target.get("landscape") and target.get("kind") != "map" and w and h and (w / h) < 1.15:
        return False
    return True


def fetch_file_infos(files):
    unique = list(dict.fromkeys(files))
    infos = {}
    for i in range(0, len(unique), 20):
        batch = unique[i:i + 20]
        try:
            res = api_get({
                "action": "query",
                "titles": "|".join(batch),
                "prop": "imageinfo",
                "iiprop": "url|size",
            })
        except Exception as exc:
            print(f"[WARN] Failed imageinfo batch: {exc}")
            continue
        for p in res.get("query", {}).get("pages", {}).values():
            ii = (p.get("imageinfo") or [None])[0]
            if ii and "url" in ii:
                infos[p.get("title", "")] = ii
        time.sleep(0.2)
    return infos


def resolve_targets(targets):
    all_pages = []
    for t in targets:
        for p in t["pages"]:
            if p not in all_pages:
                all_pages.append(p)

    page_images = {}
    for i in range(0, len(all_pages), 15):
        batch = all_pages[i:i + 15]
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
            imgs = [im["title"] for im in p.get("images", [])]
            if not imgs:
                continue
            orig = redir.get(p.get("title", ""), p.get("title", ""))
            page_images[orig] = imgs
            page_images[p.get("title", "")] = imgs
        time.sleep(0.2)

    # Tier 1: multi-page candidate ranking + size check
    cands_by_key = {}
    wanted = []
    for t in targets:
        limit = 5 if t["kind"] in ("map", "scene", "scroll") else 2
        cands = []
        for p in t["pages"]:
            imgs = page_images.get(p) or []
            ranked = sorted(
                imgs,
                key=lambda fn: score_file(fn, t, p),
                reverse=True,
            )
            for fn in ranked[:limit]:
                if score_file(fn, t, p) > 0 and fn not in cands:
                    cands.append(fn)
        if cands:
            cands_by_key[t["key"]] = cands
            wanted.extend(cands)

    info_map = fetch_file_infos(wanted)
    resolved = {}
    for t in targets:
        for fn in cands_by_key.get(t["key"], []):
            info = info_map.get(fn)
            if info_fits(info, t):
                resolved[t["key"]] = to_full_url(info["url"])
                break

    # Tier 2: File-namespace search for remaining map/scene/scroll targets
    for t in targets:
        if t["key"] in resolved or not t.get("fileSearch"):
            continue
        for q in t["fileSearch"]:
            if t["key"] in resolved:
                break
            try:
                res = api_get({
                    "action": "query",
                    "list": "search",
                    "srnamespace": "6",
                    "srlimit": "15",
                    "srsearch": q,
                })
            except Exception:
                continue
            titles = [h["title"] for h in res.get("query", {}).get("search", [])]
            ranked = [fn for fn in sorted(titles, key=lambda x: score_file(x, t, ""), reverse=True) if score_file(fn, t, "") > 0][:6]
            if ranked:
                sub_info = fetch_file_infos(ranked)
                for fn in ranked:
                    if info_fits(sub_info.get(fn), t):
                        resolved[t["key"]] = to_full_url(sub_info[fn]["url"])
                        break
            time.sleep(0.2)

    # Tier 3: Contextual action=parse HTML extraction fallback
    parsed_cache = {}
    for t in targets:
        if t["key"] in resolved or not t.get("parsePages"):
            continue
        for p in t["parsePages"]:
            if t["key"] in resolved:
                break
            if p not in parsed_cache:
                try:
                    res = api_get({"action": "parse", "page": p, "prop": "text", "redirects": "1"})
                    parsed_cache[p] = res.get("parse", {}).get("text", {}).get("*", "")
                except Exception:
                    parsed_cache[p] = ""
                time.sleep(0.2)
            html_body = parsed_cache[p]
            if not html_body:
                continue
            for m in re.finditer(r'<img[^>]+(?:data-src|src)="([^"]*patchwiki\.biligame\.com/images/wukong/[^"]+)"[^>]*>', html_body, re.I):
                tag = m.group(0)
                url = to_full_url(m.group(1))
                ctx = html_body[max(0, m.start() - 240):min(len(html_body), m.end() + 240)]
                if has_any(tag, t.get("exclude")):
                    continue
                if t["kind"] == "map":
                    if p in ("\u884c\u65c5\u56fe", "\u5730\u56fe") and has_any(ctx, t.get("mustMatch")):
                        resolved[t["key"]] = url
                        break
                    if p not in ("\u884c\u65c5\u56fe", "\u5730\u56fe") and "\u884c\u65c5\u56fe" in ctx:
                        resolved[t["key"]] = url
                        break
                elif t["kind"] == "scene" and url.lower().endswith(".jpg") and not NOISE_RE.search(tag):
                    resolved[t["key"]] = url
                    break

    return resolved




def parse_subcharts_from_html(html_text):
    m = re.search(r"mountOfficialSubCharts\(\{(.*?)\}\);", html_text, re.S)
    if not m:
        return []
    charts = []
    for obj in re.finditer(r"\{([^}]+)\}", m.group(1)):
        body = obj.group(1)
        km = re.search(r'slotKey\s*:\s*"([^"]+)"', body)
        im = re.search(r"seqIdx\s*:\s*(\d+)", body)
        if km:
            charts.append({
                "slotKey": km.group(1),
                "seqIdx": int(im.group(1)) if im else None,
                "matchWords": parse_str_array(body, "matchWords") or [],
                "excludeWords": parse_str_array(body, "excludeWords") or [],
            })
    return charts


_CACHED_JOURNEY_CHARTS = None


def fetch_official_journey_charts():
    global _CACHED_JOURNEY_CHARTS
    if _CACHED_JOURNEY_CHARTS is not None:
        return _CACHED_JOURNEY_CHARTS
    charts = []
    try:
        res = api_get({"action": "parse", "page": "\u884c\u65c5\u56fe", "prop": "text", "redirects": "1"})
        html_body = res.get("parse", {}).get("text", {}).get("*", "")
        seen = set()
        for m in re.finditer(r'<img[^>]+(?:data-src|src)="([^"]*patchwiki\.biligame\.com/images/wukong/[^"]+)"[^>]*>', html_body, re.I):
            tag = m.group(0)
            url = to_full_url(m.group(1))
            if url in seen:
                continue
            if re.search(r"\u56fe\u6807|\u624b\u67c4|\u9f20\u6807|\u672a\u83b7\u5f97|\u529f\u80fd\u5c55\u793a|\u4ecb\u7ecd-\u884c\u65c5\u56fe|\u6cd5\u672f\u51b7\u5374", tag):
                continue
            wm = re.search(r'width="(\d+)"', tag)
            if wm and int(wm.group(1)) < 150:
                continue
            seen.add(url)
            ctx = html_body[max(0, m.start() - 180):min(len(html_body), m.end() + 180)]
            charts.append({"url": url, "meta": tag + " " + ctx})
    except Exception as exc:
        print(f"[WARN] Failed parsing official journey charts page: {exc}")
    _CACHED_JOURNEY_CHARTS = charts
    return charts


def update_file(path):
    if not os.path.exists(path):
        print(f"[SKIP] {path} not found")
        return
    txt = open(path, encoding="utf-8").read()
    targets = parse_targets_from_html(txt)
    print(f"[INFO] {path}: resolving {len(targets)} image targets from BWIKI...")
    mapping = resolve_targets(targets)
    subcharts = parse_subcharts_from_html(txt)
    if subcharts:
        official = fetch_official_journey_charts()
        for sc in subcharts:
            hit = None
            for item in official:
                if has_any(item["meta"], sc["matchWords"]) and not has_any(item["meta"], sc["excludeWords"]):
                    hit = item["url"]
                    break
            if not hit and sc["seqIdx"] is not None and len(official) >= 22 and sc["seqIdx"] < len(official):
                hit = official[sc["seqIdx"]]["url"]
            if hit:
                mapping[sc["slotKey"]] = hit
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
    for fn in ("ch2.html", "ch3.html", "ch4.html", "ch5.html", "ch6.html"):
        update_file(fn)


if __name__ == "__main__":
    main()
