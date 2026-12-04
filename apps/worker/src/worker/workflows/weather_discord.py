import os
from pydantic import BaseModel

import mistralai.workflows as workflows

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

HOURLY_FIELDS = "temperature_2m,precipitation_probability,weather_code"


class WeatherToDiscordInput(BaseModel):
    city: str = "Hà Nội"
    latitude: float = 21.0285
    longitude: float = 105.8542


def _describe(code: int) -> str:
    return WEATHER_CODES.get(code, "không xác định")


def _format_message(city: str, data: dict) -> str:
    hourly = data["hourly"]
    lines = [f"🌤 **Dự báo thời tiết — {city}**"]
    for index in range(0, 24, 3):
        hour = hourly["time"][index][11:16]
        temperature = round(hourly["temperature_2m"][index])
        rain = hourly["precipitation_probability"][index]
        code = int(hourly["weather_code"][index])
        lines.append(
            f"• **{hour}** — {temperature}°C, {_describe(code)}"
            f", khả năng mưa {rain}%"
        )
    return "\n".join(lines)


@workflows.activity()
async def fetch_forecast(latitude: float, longitude: float) -> dict:
    """Fetch today's hourly forecast from Open-Meteo."""
    import httpx

    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": latitude,
                "longitude": longitude,
                "hourly": HOURLY_FIELDS,
                "forecast_days": 1,
                "timezone": "Asia/Bangkok",
            },
        )
        response.raise_for_status()
        return response.json()


@workflows.activity()
async def post_to_discord(message: str) -> str:
    """Post the forecast to a Discord channel webhook."""
    import httpx

    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return "bỏ qua gửi Discord: chưa cấu hình secret `discord_webhook_url`"

    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            webhook_url,
            json={"content": message},
        )
        response.raise_for_status()
    return "đã gửi vào Discord ✅"


@workflows.workflow.define(name="weather-to-discord")
class WeatherToDiscordWorkflow:
    @workflows.workflow.entrypoint
    async def run(self, input: WeatherToDiscordInput) -> str:
        data = await fetch_forecast(input.latitude, input.longitude)
        message = _format_message(input.city, data)
        status = await post_to_discord(message)
        return f"{status}\n\n{message}"
