#!/usr/bin/env python3
"""Optional, failure-isolated Waveshare 2.13-inch e-paper output."""

from __future__ import annotations

import argparse
import configparser
import csv
import importlib
import json
import logging
import signal
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont


CONFIG_FILE = Path("/etc/cellar-pi/config.ini")
CSV_FILE = Path("/var/lib/cellar-pi/cellar_readings.csv")
STATUS_FILE = Path("/var/lib/cellar-pi/logger-status.json")
WIDTH = 250
HEIGHT = 122
DEFAULT_DRIVER = "epd2in13_V4"
POLL_SECONDS = 2.0
RUNNING = True


@dataclass(frozen=True)
class DisplayReading:
    temperature_f: Optional[float] = None
    humidity_percent: Optional[float] = None
    co2_ppm: Optional[int] = None
    pressure_hpa: Optional[float] = None
    timestamp: str = ""
    healthy: bool = False


def stop_display(signum: int, frame: object) -> None:
    global RUNNING
    RUNNING = False


def optional_float(value: object) -> Optional[float]:
    try:
        text = str(value or "").strip()
        return float(text) if text else None
    except (TypeError, ValueError):
        return None


def optional_int(value: object) -> Optional[int]:
    number = optional_float(value)
    return int(round(number)) if number is not None else None


def read_latest() -> dict[str, str]:
    try:
        with CSV_FILE.open("r", newline="", encoding="utf-8") as handle:
            latest: dict[str, str] = {}
            for row in csv.DictReader(handle):
                latest = {key: value or "" for key, value in row.items()}
            return latest
    except OSError:
        return {}


def read_status() -> dict[str, object]:
    try:
        return json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def current_reading(healthy: Optional[bool] = None) -> DisplayReading:
    row = read_latest()
    if healthy is None:
        healthy = read_status().get("state") == "healthy"
    return DisplayReading(
        temperature_f=optional_float(row.get("temperature_f")),
        humidity_percent=optional_float(row.get("humidity_percent")),
        co2_ppm=optional_int(row.get("co2_ppm")),
        pressure_hpa=optional_float(row.get("pressure_hpa")),
        timestamp=row.get("timestamp", ""),
        healthy=healthy,
    )


def load_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    names = (
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/arialbd.ttf"
        if bold
        else "C:/Windows/Fonts/arial.ttf",
    )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def format_time(timestamp: str) -> str:
    if not timestamp:
        return "--:--"
    try:
        return datetime.fromisoformat(timestamp).astimezone().strftime("%H:%M")
    except ValueError:
        return timestamp[-8:-3] if len(timestamp) >= 8 else "--:--"


def pressure_psi(pressure_hpa: float) -> float:
    return pressure_hpa * 0.0145037738


def refresh_required(
    now: float,
    last_refresh: float,
    refresh_seconds: int,
    healthy: bool,
    last_health: Optional[bool],
) -> bool:
    return (
        last_refresh == 0.0
        or now - last_refresh >= refresh_seconds
        or (last_health is not None and healthy != last_health)
    )


def render(reading: DisplayReading, unit: str = "fahrenheit") -> Image.Image:
    """Render a borderless monochrome 250x122 appliance-style status image."""
    image = Image.new("1", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(image)
    title_font = load_font(18, bold=True)
    value_font = load_font(17, bold=True)
    small_font = load_font(12)
    face_font = load_font(36, bold=True)

    draw.text((4, 1), "Cellar-Pi", font=title_font, fill=0)
    left: list[str] = []
    right: list[str] = []

    if reading.temperature_f is not None:
        if unit.lower() == "celsius":
            value = (reading.temperature_f - 32) * 5 / 9
            left.append(f"{value:.1f}°C")
        else:
            left.append(f"{reading.temperature_f:.1f}°F")
    if reading.humidity_percent is not None:
        left.append(f"{reading.humidity_percent:.0f}% RH")
    if reading.co2_ppm is not None:
        right.append(f"{reading.co2_ppm} ppm")
    if reading.pressure_hpa is not None:
        right.append(f"{pressure_psi(reading.pressure_hpa):.1f} PSI")

    for index, text in enumerate(left[:2]):
        draw.text((4, 31 + index * 24), text, font=value_font, fill=0)
    for index, text in enumerate(right[:2]):
        draw.text((130, 31 + index * 24), text, font=value_font, fill=0)

    draw.text(
        (4, 101),
        f"Last {format_time(reading.timestamp)}",
        font=small_font,
        fill=0,
    )
    face = ":)" if reading.healthy else ":("
    face_box = draw.textbbox((0, 0), face, font=face_font)
    face_width = face_box[2] - face_box[0]
    draw.text((WIDTH - face_width - 7, 77), face, font=face_font, fill=0)
    return image


def load_config() -> configparser.ConfigParser:
    config = configparser.ConfigParser()
    config.read(CONFIG_FILE)
    return config


class WaveshareDisplay:
    def __init__(self, driver: str = DEFAULT_DRIVER) -> None:
        if driver != DEFAULT_DRIVER:
            raise ValueError(f"Unsupported e-paper driver: {driver}")
        module = importlib.import_module(f"waveshare_epd.{driver}")
        self.epd = module.EPD()

    def show(self, image: Image.Image) -> None:
        if self.epd.init() != 0:
            raise RuntimeError("Waveshare display initialization failed")
        self.epd.display(self.epd.getbuffer(image))
        self.epd.sleep()


def dry_run(path: Path, reading: DisplayReading, unit: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    render(reading, unit).save(path)


def run() -> int:
    signal.signal(signal.SIGTERM, stop_display)
    signal.signal(signal.SIGINT, stop_display)
    display: Optional[WaveshareDisplay] = None
    last_refresh = 0.0
    last_health: Optional[bool] = None

    while RUNNING:
        config = load_config()
        enabled = config.getboolean("display", "enabled", fallback=False)
        if not enabled:
            time.sleep(min(POLL_SECONDS, 2.0))
            continue

        refresh_seconds = max(
            15,
            min(config.getint("display", "refresh_seconds", fallback=60), 3600),
        )
        unit = config.get("general", "temperature_unit", fallback="fahrenheit")
        now = time.monotonic()
        healthy = read_status().get("state") == "healthy"

        if refresh_required(
            now,
            last_refresh,
            refresh_seconds,
            healthy,
            last_health,
        ):
            reading = current_reading(healthy)
            try:
                if display is None:
                    driver = config.get("display", "driver", fallback=DEFAULT_DRIVER)
                    display = WaveshareDisplay(driver)
                display.show(render(reading, unit))
                last_refresh = now
            except Exception as error:
                display = None
                last_refresh = now
                logging.warning("Optional e-paper refresh failed: %s", error)
        last_health = healthy
        time.sleep(POLL_SECONDS)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", type=Path)
    parser.add_argument("--temperature-f", type=float, default=68.4)
    parser.add_argument("--humidity", type=float, default=61.0)
    parser.add_argument("--co2", type=int)
    parser.add_argument("--pressure-hpa", type=float)
    parser.add_argument("--fault", action="store_true")
    parser.add_argument("--unit", choices=("fahrenheit", "celsius"), default="fahrenheit")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    if args.dry_run:
        dry_run(
            args.dry_run,
            DisplayReading(
                temperature_f=args.temperature_f,
                humidity_percent=args.humidity,
                co2_ppm=args.co2,
                pressure_hpa=args.pressure_hpa,
                timestamp=datetime.now().astimezone().isoformat(timespec="seconds"),
                healthy=not args.fault,
            ),
            args.unit,
        )
        print(args.dry_run)
        return 0
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
