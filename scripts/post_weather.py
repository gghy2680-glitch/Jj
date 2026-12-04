"""Post an hourly Vietnamese weather forecast to a Discord channel webhook.

Runs on GitHub Actions every hour. Reads the webhook from the
DISCORD_WEBHOOK_URL repository secret; skips sending when it is unset.

When a MISTRAL_API_KEY secret is present, an AI agent wakes up, reads the
forecast data and writes the channel message itself; without a key the
message falls back to a fixed template.
"""

import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request

WEATHER_CODES = {
    0: "trời quang ☀️",
    1: "ít mây 🌤",
    2: "mây rải rác ⛅",
    3: "nhiều mây ☁️",
    45: "sương mù 🌫",
    48: "sương mù đóng băng 🌫",
    51: "mưa phùn nhẹ 🌦",
    53: "mưa phùn 🌦",
    55: "mưa phùn dày 🌧",
    61: "mưa nhẹ 🌦",
    63: "mưa vừa 🌧",
    65: "mưa to 🌧",
    71: "mưa tuyết nhẹ 🌨",
    73: "mưa tuyết 🌨",
    75: "mưa tuyết dày ❄️",
    80: "mưa rào nhẹ 🌦",
    81: "mưa rào 🌧",
    82: "mưa rào dữ dội ⛈",
    95: "có dông ⛈",
    96: "dông kèm mưa đá ⛈",
    99: "dông kèm mưa đá lớn ⛈",
}


def fetch_forecast(latitude: float, longitude: float) -> dict:
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": "temperature_2m,precipitation_probability,weather_code",
        "forecast_days": 1,
        "timezone": "Asia/Bangkok",
    }
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": "weather-bot/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def describe(code: int) -> str:
    return WEATHER_CODES.get(code, "không xác định")


def format_message(city: str, data: dict) -> str:
    hourly = data["hourly"]
    lines = [f"🌤 **Dự báo thời tiết — {city}**"]
    for index in range(0, 24, 3):
        hour = hourly["time"][index][11:16]
        temperature = round(hourly["temperature_2m"][index])
        rain = hourly["precipitation_probability"][index]
        code = int(hourly["weather_code"][index])
        lines.append(
            f"• **{hour}** — {temperature}°C, {describe(code)}, khả năng mưa {rain}%"
        )
    return "\n".join(lines)


def wake_agent(data: dict) -> str | None:
    """Wake a Mistral AI agent on the forecast data and return its message."""
    api_key = os.environ.get("MISTRAL_API_KEY", "").strip()
    if not api_key:
        return None

    model = os.environ.get("MISTRAL_MODEL", "mistral-small-latest")
    prompt = (
        "Bạn là bot dự báo thời tiết trong một kênh Discord tiếng Việt. "
        "Dưới đây là dữ liệu dự báo theo giờ của hôm nay (giờ Việt Nam). "
        "Hãy viết MỘT tin nhắn Discord ngắn gọn, tự nhiên, thân thiện: "
        "nêu khái quát cả ngày, giờ nào cần lưu ý mưa/nóng, và một lời khuyên "
        "thực tế (mang ô, uống nước...). Dùng tối đa 6 dòng, có thể dùng emoji. "
        "KHÔNG dùng markdown tiêu đề hay bảng.\n\nDữ liệu:\n"
        + json.dumps(data["hourly"], ensure_ascii=False)
    )
    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 500,
        }
    ).encode()
    request = urllib.request.Request(
        "https://api.mistral.ai/v1/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.load(response)
        return result["choices"][0]["message"]["content"].strip() or None
    except Exception as error:
        print(f"AI agent failed ({error}); falling back to template.")
        return None


def post_to_discord(webhook_url: str, message: str) -> None:
    parsed = urllib.parse.urlparse(webhook_url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ("discord.com", "discordapp.com")
        or not parsed.path.startswith("/api/webhooks/")
    ):
        raise SystemExit(
            "Lỗi cấu hình: DISCORD_WEBHOOK_URL không đúng định dạng webhook Discord "
            "(phải có dạng https://discord.com/api/webhooks/...). "
            "Hãy vào kênh Discord -> Chỉnh sửa kênh -> Tích hợp -> Webhooks -> "
            "Copy Webhook URL, rồi cập nhật lại secret."
        )

    payload = json.dumps({"content": message, "username": "Weather Bot"}).encode()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "WeatherBot/1.0 (+https://github.com/gghy2680-glitch/Jj)",
    }
    request = urllib.request.Request(webhook_url, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            response.read()
        return
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        if error.code != 403:
            raise SystemExit(f"Discord từ chối tin nhắn (HTTP {error.code}): {detail}")
        print(f"Discord/Cloudflare chặn HTTP client mặc định (403: {detail}); thử lại bằng curl...")

    with tempfile.NamedTemporaryFile("wb", suffix=".json", delete=False) as handle:
        handle.write(payload)
        payload_path = handle.name
    try:
        result = subprocess.run(
            [
                "curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}",
                "-H", "Content-Type: application/json",
                "--data-binary", f"@{payload_path}",
                webhook_url,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        os.unlink(payload_path)
    status = result.stdout.strip()
    stderr = result.stderr.replace(webhook_url, "***").strip()[:300]
    if status == "204":
        return
    raise SystemExit(f"Discord từ chối tin nhắn (HTTP {status or '?'}): {stderr or 'không có chi tiết'}")


def main() -> None:
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url:
        print("DISCORD_WEBHOOK_URL is not set; skipping send.")
        return

    city = os.environ.get("WEATHER_CITY") or "Hà Nội"
    latitude = float(os.environ.get("WEATHER_LAT") or 21.0285)
    longitude = float(os.environ.get("WEATHER_LON") or 105.8542)

    data = fetch_forecast(latitude, longitude)
    message = wake_agent(data) or format_message(city, data)
    post_to_discord(webhook_url, message)
    print(message)


if __name__ == "__main__":
    main()
