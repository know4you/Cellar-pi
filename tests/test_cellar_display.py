from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cellar_display
from cellar_display import DisplayReading


class DisplayTests(unittest.TestCase):
    def test_renderer_is_exact_waveshare_size_and_monochrome(self) -> None:
        image = cellar_display.render(
            DisplayReading(
                temperature_f=68.4,
                humidity_percent=61,
                co2_ppm=842,
                pressure_hpa=1013.25,
                timestamp="2026-08-17T20:35:00-05:00",
                healthy=True,
            )
        )
        self.assertEqual(image.size, (250, 122))
        self.assertEqual(image.mode, "1")

    def test_missing_optional_values_are_safe(self) -> None:
        image = cellar_display.render(
            DisplayReading(
                temperature_f=68.4,
                humidity_percent=61,
                healthy=False,
            )
        )
        self.assertEqual(image.size, (250, 122))

    def test_invalid_optional_values_are_hidden(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            csv_file = Path(directory) / "readings.csv"
            status_file = Path(directory) / "status.json"
            csv_file.write_text(
                "timestamp,temperature_f,humidity_percent,pressure_hpa,co2_ppm\n"
                "2026-08-17T20:35:00-05:00,68.4,61,bad,\n",
                encoding="utf-8",
            )
            status_file.write_text('{"state": "healthy"}', encoding="utf-8")
            with (
                patch.object(cellar_display, "CSV_FILE", csv_file),
                patch.object(cellar_display, "STATUS_FILE", status_file),
            ):
                reading = cellar_display.current_reading()
        self.assertIsNone(reading.pressure_hpa)
        self.assertIsNone(reading.co2_ppm)
        self.assertTrue(reading.healthy)

    def test_dry_run_writes_preview_without_hardware(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "preview.png"
            cellar_display.dry_run(
                output,
                DisplayReading(temperature_f=70, humidity_percent=55, healthy=True),
                "fahrenheit",
            )
            self.assertTrue(output.is_file())

    def test_pressure_conversion(self) -> None:
        self.assertAlmostEqual(cellar_display.pressure_psi(1013.25), 14.696, places=3)

    def test_health_change_forces_immediate_refresh(self) -> None:
        self.assertTrue(
            cellar_display.refresh_required(10, 5, 60, False, True)
        )
        self.assertFalse(
            cellar_display.refresh_required(10, 5, 60, True, True)
        )


if __name__ == "__main__":
    unittest.main()
