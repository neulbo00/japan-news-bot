import html
import json
import os
import time
import requests
from email.utils import parsedate_to_datetime
from datetime import datetime
try:
    from zoneinfo import ZoneInfo
    JST = ZoneInfo("Asia/Tokyo")
except ImportError:
    import pytz
    JST = pytz.timezone("Asia/Tokyo")

from config import (
    BLOGGER_BLOG_ID,
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    GOOGLE_REFRESH_TOKEN,
)

BLOGGER_API = "https://blogger.googleapis.com/v3/blogs"
LAST_POST_FILE = os.path.join(os.path.dirname(__file__), "last_post.json")
# 고정 라벨 (2026-12-29 블로그 개선 ④): 매 글 동일하게 부여해 라벨 페이지 회유 동선 고정
FIXED_LABELS = ["일본뉴스브리핑", "한일뉴스", "일본뉴스"]
TOKEN_URL   = "https://oauth2.googleapis.com/token"


def _get_access_token():
    if not all([GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN]):
        raise RuntimeError(".env에 Google OAuth2 자격증명이 필요합니다.")
    resp = requests.post(TOKEN_URL, data={
        "grant_type":    "refresh_token",
        "client_id":     GOOGLE_CLIENT_ID,
        "client_secret": GOOGLE_CLIENT_SECRET,
        "refresh_token": GOOGLE_REFRESH_TOKEN,
    }, timeout=10)
    resp.raise_for_status()
    return resp.json()["access_token"]


def _format_pub_time(pub):
    """RSS pubDate 문자열을 JST 'MM/DD HH:MM'으로 변환. 실패 시 빈 문자열."""
    if not pub:
        return ""
    try:
        dt = parsedate_to_datetime(pub)
        if dt.tzinfo is None:
            return ""
        return dt.astimezone(JST).strftime("%m/%d %H:%M")
    except Exception:
        return ""


def _source_line(item):
    """항목 하단 출처·원문 링크 줄 HTML. 출처가 없으면 빈 문자열."""
    sources = item.get("_sources") or []
    if not sources:
        return ""
    parts = []
    for s in sources[:3]:
        name = html.escape(s.get("source", "") or "원문")
        when = _format_pub_time(s.get("pubDate", ""))
        when_str = f" {when}" if when else ""
        parts.append(
            f'<a href="{html.escape(s["link"], quote=True)}" target="_blank" rel="noopener" '
            f'style="color:#888; text-decoration:underline;">{name}{when_str} 원문</a>'
        )
    return ('<p style="margin:6px 0 0 0; font-size:12px; color:#999;">출처: '
            + " · ".join(parts) + "</p>")


def _load_last_post():
    try:
        with open(LAST_POST_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _save_last_post(title, url):
    try:
        with open(LAST_POST_FILE, "w", encoding="utf-8") as f:
            json.dump({"title": title, "url": url,
                       "date": datetime.now(tz=JST).strftime("%Y-%m-%d %H:%M")},
                      f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[Blogger] last_post.json 저장 실패: {e}")


def _build_briefing_html(briefing):
    """브리핑 딕셔너리를 Blogger용 HTML로 변환"""
    now = datetime.now(tz=JST).strftime("%Y년 %m월 %d일 %H:%M")
    sections = []

    # 날씨 블록 (Phase 3)
    weather = briefing.get("_weather")
    if weather:
        summary   = weather.get("summary", "")
        t_max     = weather.get("temp_max")
        t_min     = weather.get("temp_min")
        rain      = weather.get("rain_chances", {})
        temp_str  = ""
        if t_min is not None and t_max is not None:
            temp_str = f" &nbsp;|&nbsp; 최저 {t_min}℃ / 최고 {t_max}℃"
        elif t_max is not None:
            temp_str = f" &nbsp;|&nbsp; 최고 {t_max}℃"
        rain_parts = [f"오전 {rain['morning']}%" if rain.get("morning") is not None and rain["morning"] >= 0 else "",
                      f"오후 {rain['afternoon']}%" if rain.get("afternoon") is not None and rain["afternoon"] >= 0 else "",
                      f"저녁 {rain['evening']}%" if rain.get("evening") is not None and rain["evening"] >= 0 else "",
                      f"야간 {rain['night']}%" if rain.get("night") is not None and rain["night"] >= 0 else ""]
        rain_str = " / ".join(p for p in rain_parts if p)
        sections.append(f'''<div style="background:#e8f4fd; border-radius:8px; padding:12px 18px; margin-bottom:18px; font-size:14px; color:#1a5276;">
  <b>☀️ 오늘의 도쿄 날씨</b><br>
  {summary}{temp_str}<br>
  {f'강수확률: {rain_str}' if rain_str else ""}
</div>''')

    # 리드: 핵심 3줄 요약 (2026-12-29 블로그 개선 ②)
    lead = briefing.get("lead", "")
    if lead:
        lead_lines = [ln.strip(" -•·") for ln in str(lead).split("\n") if ln.strip()]
        if len(lead_lines) >= 2:
            items_html = "".join(
                f'<li style="margin:4px 0;">{html.escape(ln)}</li>' for ln in lead_lines[:3]
            )
            sections.append(
                '<div style="background:#f4f8ff; border-radius:8px; padding:12px 18px; margin-bottom:18px;">'
                '<p style="font-weight:bold; margin:0 0 6px 0; font-size:15px; color:#1a5276;">📌 오늘의 핵심 3줄</p>'
                f'<ul style="margin:0; padding-left:20px; font-size:15px; color:#333; line-height:1.7;">{items_html}</ul></div>'
            )
        else:
            sections.append(f'<p style="font-size:17px; font-weight:bold; color:#333; line-height:1.8;">{html.escape(str(lead))}</p>')
        sections.append('<hr style="border:none; border-top:2px solid #4285f4; margin:20px 0;"/>')

    # 한국·일본 관련 뉴스 섹션
    korea_items = briefing.get("korea_section") or []
    if korea_items:
        sections.append('<h3 style="color:#c0392b; font-size:18px; margin-top:24px;">📌 한일 관련 주요 뉴스</h3>')
        for item in korea_items:
            sections.append(f'''<div style="margin:12px 0; padding:12px 16px; background:#fff5f5; border-left:4px solid #c0392b; border-radius:4px;">
  <p style="font-weight:bold; margin:0 0 6px 0; font-size:15px;">{item.get("headline","")}</p>
  <p style="margin:0; line-height:1.8; color:#444;">{item.get("body","")}</p>
  {_source_line(item)}
</div>''')

    # 일본 주요 뉴스 섹션
    japan_items = briefing.get("japan_section") or []
    if japan_items:
        sections.append('<h3 style="color:#2c3e50; font-size:18px; margin-top:24px;">📰 오늘의 일본 주요 뉴스</h3>')
        for item in japan_items:
            sections.append(f'''<div style="margin:10px 0; padding:10px 16px; background:#f8f9fa; border-left:4px solid #4285f4; border-radius:4px;">
  <p style="font-weight:bold; margin:0 0 4px 0; font-size:14px;">{item.get("headline","")}</p>
  <p style="margin:0; line-height:1.8; color:#555;">{item.get("body","")}</p>
  {_source_line(item)}
</div>''')

    # 푸터: 발행 안내 + 이전 브리핑 링크 (2026-12-29 블로그 개선 ④)
    last = briefing.get("_last_post") or {}
    prev_html = ""
    if last.get("url"):
        prev_html = (f'<br>◀ 이전 브리핑: <a href="{html.escape(last["url"], quote=True)}" '
                     f'style="color:#888;">{html.escape(last.get("title", "이전 브리핑"))}</a>')
    sections.append(f'''<hr style="border:none; border-top:1px solid #eee; margin:28px 0 12px 0;"/>
<p style="color:#aaa; font-size:12px; line-height:1.6;">
  🤖 이 브리핑은 일본 뉴스를 <b>Google Gemini AI</b>가 수집·번역·요약해 자동 작성한 콘텐츠입니다. 각 뉴스의 원문은 출처 링크에서 확인할 수 있습니다.<br>
  ⏱ 작성 시각: {now} (JST) · 매일 아침 07:00 / 저녁 19:00 (JST) 발행{prev_html}
</p>''')

    return f'<div style="font-family:\'Noto Sans KR\', sans-serif; line-height:1.8; max-width:740px; margin:auto; padding:8px;">\n' + \
           "\n".join(sections) + "\n</div>"


def post_briefing(briefing, news_dict):
    """
    Gemini가 생성한 브리핑을 Blogger에 1건 게시.
    news_dict: 원본 뉴스 dict (posted_ids 기록용)
    반환: 게시된 URL 또는 None
    """
    if not BLOGGER_BLOG_ID:
        print("[Blogger] BLOGGER_BLOG_ID 미설정")
        return None

    try:
        access_token = _get_access_token()
    except Exception as e:
        print(f"[Blogger] 토큰 발급 실패: {e}")
        return None

    title   = briefing.get("title", datetime.now(tz=JST).strftime("%m월 %d일 일본 뉴스 브리핑"))
    # 고정 라벨 + Gemini 라벨 병합 (중복 제거, 순서 유지)
    labels  = list(dict.fromkeys(FIXED_LABELS + (briefing.get("labels") or [])))
    briefing["_last_post"] = _load_last_post()
    content = _build_briefing_html(briefing)

    url = f"{BLOGGER_API}/{BLOGGER_BLOG_ID}/posts/"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type":  "application/json",
    }
    body = {"title": title, "content": content, "labels": labels}

    try:
        resp = requests.post(url, headers=headers, json=body, timeout=15)
        resp.raise_for_status()
        post_url = resp.json().get("url", "")
        print(f"[게시 완료] {title} → {post_url}")
        if post_url:
            _save_last_post(title, post_url)
        return post_url
    except Exception as e:
        print(f"[게시 실패] {e}")
        return None
