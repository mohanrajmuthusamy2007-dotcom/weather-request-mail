"""Daily Brief: weather + 2 international + 2 India news, with explanations."""
import getpass
import html
import json
import os
import re
import smtplib
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

CITY = os.getenv("CITY") or "Chennai"
LAT = os.getenv("LATITUDE") or "13.0827"
LON = os.getenv("LONGITUDE") or "80.2707"
IST = timezone(timedelta(hours=5, minutes=30))  # no tzdata needed on Windows

FEEDS = {
    "world": [("BBC News", "https://feeds.bbci.co.uk/news/world/rss.xml"),
              ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml")],
    "india": [("The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss"),
              ("Times of India", "https://timesofindia.indiatimes.com/rssfeedstopstories.cms")],
}

WMO = {0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
       45: "Fog", 48: "Rime fog", 51: "Light drizzle", 53: "Drizzle",
       55: "Heavy drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain",
       80: "Rain showers", 81: "Heavy showers", 82: "Violent showers",
       95: "Thunderstorm", 96: "Thunderstorm, hail", 99: "Severe thunderstorm, hail"}

CELL = "border:1px solid #d9dde1;padding:8px 10px;text-align:left;vertical-align:top"


def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return response.read()


def fetch_weather():
    params = {
        "latitude": LAT, "longitude": LON, "timezone": "Asia/Kolkata", "forecast_days": 1,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                   "wind_speed_10m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max,uv_index_max",
    }
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
    data = json.loads(http_get(url))
    now = data["current"]
    day = {key: value[0] for key, value in data["daily"].items()}
    temp, feels = now["temperature_2m"], now["apparent_temperature"]
    humidity, wind = now["relative_humidity_2m"], now["wind_speed_10m"]
    rain, uv = day["precipitation_probability_max"], day["uv_index_max"]
    return [
        ("Condition", WMO.get(now["weather_code"], "Unknown"),
         "The sky and weather at the time of this report."),
        ("Temperature", f"{temp} °C (feels {feels} °C)",
         "It feels hotter than the reading." if feels > temp + 1
         else "It feels close to or cooler than the reading."),
        ("High / Low", f"{day['temperature_2m_max']} / {day['temperature_2m_min']} °C",
         "The warmest and coolest temperatures expected today."),
        ("Humidity", f"{humidity}%",
         "Humid; sweat dries slowly." if humidity >= 70 else "Humidity is not high."),
        ("Wind", f"{wind} km/h",
         "Windy; take care on a two-wheeler." if wind >= 30 else "Wind is light to moderate."),
        ("Rain chance", f"{rain}%",
         "Rain is possible; carry an umbrella." if rain >= 40 else "Rain is unlikely."),
        ("UV index", f"{uv}",
         "Strong sun; use sun protection." if uv >= 6 else "Sun strength is low to moderate."),
    ]


def clean(text, limit=300):
    text = re.sub(r"<[^>]+>", "", html.unescape(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."


def fetch_news(region):
    for source, url in FEEDS[region]:
        try:
            news = []
            for item in ET.fromstring(http_get(url)).findall(".//item"):
                title = clean(item.findtext("title"))
                link = (item.findtext("link") or "").strip()
                about = clean(item.findtext("description"))
                if title and link.startswith("http"):
                    news.append((title, about or "No summary in the feed; open the link.",
                                 link, source))
                if len(news) == 2:
                    break
            if news:
                return news
        except Exception as error:
            print(f"News feed failed ({source}): {error}")
    return []


def table(title, head, rows):
    """Cells in rows must already be HTML-safe."""
    top = "".join(f'<th style="{CELL};background:#f1f3f5">{h}</th>' for h in head)
    body = "".join("<tr>" + "".join(f'<td style="{CELL}">{c}</td>' for c in row) + "</tr>"
                   for row in rows)
    return (f'<h3>{html.escape(title)}</h3>'
            f'<table style="border-collapse:collapse;width:100%;font-size:13px">'
            f"<tr>{top}</tr>{body}</table>")


def news_table(title, items):
    rows = [(number,
             f'<a href="{html.escape(link)}"><b>{html.escape(head)}</b></a><br>'
             f"<b>Explanation:</b> {html.escape(about)}<br>"
             f"<small>Source: {html.escape(source)}</small>")
            for number, (head, about, link, source) in enumerate(items, 1)]
    return table(title, ("No.", "News"), rows or [("-", "Unavailable right now")])


def build_email():
    date = datetime.now(IST).strftime("%d %b %Y")
    try:
        weather = [[html.escape(c) for c in row] for row in fetch_weather()]
    except Exception as error:
        print(f"Weather failed: {error}")
        weather = [("-", "Unavailable", "-")]
    page = ('<div style="font-family:Arial,sans-serif;max-width:640px">'
            f"<h2>Daily Brief: {date}</h2>"
            + table(f"Weather in {CITY}", ("Measure", "Value", "Explanation"), weather)
            + news_table("Top 2 International News", fetch_news("world"))
            + news_table("Top 2 India News", fetch_news("india"))
            + "<p><small>Weather data by Open-Meteo.com</small></p></div>")
    return page, date


def setting(name, hidden=False):
    value = (os.getenv(name) or "").strip()
    if not value:
        if not sys.stdin.isatty():
            sys.exit(f"Add the secret {name}")
        value = (getpass.getpass if hidden else input)(f"{name}: ").strip()
    return value


def send_email(page, date):
    user = setting("GMAIL_USER")
    password = setting("GMAIL_APP_PASSWORD", True).replace(" ", "")
    msg = EmailMessage()
    msg["Subject"] = f"Daily Brief - {CITY} - {date}"
    msg["From"] = user
    msg["To"] = setting("MAIL_TO")
    msg.set_content("Open this email in HTML view to see the report.")
    msg.add_alternative(page, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)
    print("Email sent.")


if __name__ == "__main__":
    send_email(*build_email())