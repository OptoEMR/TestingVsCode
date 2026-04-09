import tkinter as tk
from tkinter import ttk, messagebox
import urllib.request
import json
import datetime
import math

# ── API helpers ──────────────────────────────────────────────────────────────

def get_coords_from_zip(zipcode: str):
    """Convert a US zip code to (lat, lon, city) using Nominatim (free, no key)."""
    url = (
        f"https://nominatim.openstreetmap.org/search"
        f"?postalcode={zipcode}&country=US&format=json&limit=1"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "WeatherApp/1.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read())
    if not data:
        return None
    return float(data[0]["lat"]), float(data[0]["lon"]), data[0].get("display_name", zipcode)


def get_weather(lat: float, lon: float):
    """Fetch current conditions + today's hourly forecast from Open-Meteo (free, no key)."""
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        f"&current=temperature_2m,apparent_temperature,relative_humidity_2m,"
        f"wind_speed_10m,weather_code"
        f"&hourly=temperature_2m,weather_code"
        f"&temperature_unit=fahrenheit&wind_speed_unit=mph"
        f"&forecast_days=1&timezone=auto"
    )
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read())


_NOAA_STATIONS_CACHE = None


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in miles."""
    r = 3958.8
    lat1_r, lon1_r = math.radians(lat1), math.radians(lon1)
    lat2_r, lon2_r = math.radians(lat2), math.radians(lon2)
    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _format_ampm(hour_24: int) -> str:
    return f"{hour_24 % 12 or 12}{'am' if hour_24 < 12 else 'pm'}"


def get_nearest_tide_station(lat: float, lon: float, max_distance_miles: float = 250.0):
    """Find nearest NOAA tide predictions station to the provided coordinates."""
    global _NOAA_STATIONS_CACHE

    if _NOAA_STATIONS_CACHE is None:
        stations_url = (
            "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/"
            "stations.json?type=tidepredictions"
        )
        with urllib.request.urlopen(stations_url, timeout=15) as resp:
            stations_data = json.loads(resp.read())
        _NOAA_STATIONS_CACHE = stations_data.get("stations", [])

    nearest = None
    nearest_distance = None
    for station in _NOAA_STATIONS_CACHE:
        s_lat = station.get("lat")
        s_lon = station.get("lng")
        if s_lat is None or s_lon is None:
            continue

        distance = _haversine_miles(lat, lon, float(s_lat), float(s_lon))
        if nearest is None or distance < nearest_distance:
            nearest = station
            nearest_distance = distance

    if nearest is None or nearest_distance is None or nearest_distance > max_distance_miles:
        return None

    return {
        "id": nearest.get("id"),
        "name": nearest.get("name", "Unknown station"),
        "distance_miles": nearest_distance,
    }


def get_tide_force_for_today(lat: float, lon: float):
    """Return hourly tide-level index (0-100) for the nearest NOAA station."""
    station = get_nearest_tide_station(lat, lon)
    if station is None:
        return None

    today = datetime.datetime.now().strftime("%Y%m%d")
    url = (
        "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
        f"?product=predictions&application=weather-app&begin_date={today}&end_date={today}"
        f"&datum=MLLW&station={station['id']}&time_zone=lst_ldt&units=english"
        "&interval=h&format=json"
    )

    with urllib.request.urlopen(url, timeout=15) as resp:
        tide_data = json.loads(resp.read())

    predictions = tide_data.get("predictions", [])
    if len(predictions) < 3:
        return None

    heights = [float(p["v"]) for p in predictions]
    labels = []
    min_height = min(heights)
    max_height = max(heights)
    for i, item in enumerate(predictions):
        hour = int(item["t"][11:13])
        labels.append(_format_ampm(hour))

    height_span = max_height - min_height
    if height_span <= 0.0001:
        force_index = [0.0 for _ in heights]
    else:
        force_index = [round(((h - min_height) / height_span) * 100.0, 1) for h in heights]

    return {
        "station_name": station["name"],
        "station_id": station["id"],
        "distance_miles": station["distance_miles"],
        "labels": labels,
        "force_index": force_index,
        "peak_height": max_height,
        "low_height": min_height,
    }


# ── Weather code → description ────────────────────────────────────────────────

WMO_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Icy fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow",
    80: "Showers", 81: "Heavy showers", 82: "Violent showers",
    95: "Thunderstorm", 96: "Thunderstorm w/ hail", 99: "Thunderstorm w/ heavy hail",
}

def code_to_desc(code: int) -> str:
    return WMO_CODES.get(code, f"Code {code}")


def code_to_icon(code: int) -> str:
    if code == 0:           return "☀️"
    if code in (1, 2):      return "🌤️"
    if code == 3:           return "☁️"
    if code in (45, 48):    return "🌫️"
    if code in (51,53,55):  return "🌦️"
    if code in (61,63,65):  return "🌧️"
    if code in (71,73,75):  return "❄️"
    if code in (80,81,82):  return "🌩️"
    if code >= 95:          return "⛈️"
    return "🌡️"


# ── Main app ──────────────────────────────────────────────────────────────────

class WeatherApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Weather Forecast")
        self.geometry("520x860")
        self.resizable(False, False)
        self.configure(bg="#1e2a3a")
        self._build_ui()

    def _build_ui(self):
        # ── Header ──
        header = tk.Frame(self, bg="#1e2a3a")
        header.pack(fill="x", padx=20, pady=(24, 0))

        tk.Label(header, text="🌤  Weather Forecast", font=("Helvetica", 20, "bold"),
                 bg="#1e2a3a", fg="#ffffff").pack(side="left")

        # ── Search bar ──
        search = tk.Frame(self, bg="#1e2a3a")
        search.pack(fill="x", padx=20, pady=16)

        self.zip_var = tk.StringVar()
        entry = tk.Entry(search, textvariable=self.zip_var, font=("Helvetica", 14),
                         bg="#2c3e50", fg="#ffffff", insertbackground="white",
                         relief="flat", bd=0)
        entry.pack(side="left", fill="x", expand=True, ipady=8, ipadx=8)
        entry.insert(0, "Enter ZIP code…")
        entry.bind("<FocusIn>",  lambda e: self._clear_placeholder(entry))
        entry.bind("<FocusOut>", lambda e: self._set_placeholder(entry))
        entry.bind("<Return>",   lambda e: self._fetch())

        btn = tk.Button(search, text="Search", font=("Helvetica", 13, "bold"),
                        bg="#3498db", fg="white", relief="flat", bd=0,
                        padx=16, pady=8, cursor="hand2", command=self._fetch)
        btn.pack(side="left", padx=(8, 0))

        # ── Status label ──
        self.status_var = tk.StringVar(value="Enter a US ZIP code and press Search.")
        tk.Label(self, textvariable=self.status_var, font=("Helvetica", 11),
                 bg="#1e2a3a", fg="#95a5a6", wraplength=480).pack(pady=(0, 8))

        # ── Current conditions card ──
        self.current_frame = tk.Frame(self, bg="#2c3e50", bd=0, relief="flat")
        self.current_frame.pack(fill="x", padx=20, pady=(0, 12))

        self.icon_lbl   = tk.Label(self.current_frame, text="", font=("Helvetica", 52),
                                   bg="#2c3e50", fg="white")
        self.icon_lbl.grid(row=0, column=0, rowspan=3, padx=16, pady=16)

        self.temp_lbl   = tk.Label(self.current_frame, text="", font=("Helvetica", 36, "bold"),
                                   bg="#2c3e50", fg="#ffffff")
        self.temp_lbl.grid(row=0, column=1, sticky="sw", pady=(16, 0))

        self.desc_lbl   = tk.Label(self.current_frame, text="", font=("Helvetica", 14),
                                   bg="#2c3e50", fg="#bdc3c7")
        self.desc_lbl.grid(row=1, column=1, sticky="nw")

        self.detail_lbl = tk.Label(self.current_frame, text="", font=("Helvetica", 11),
                                   bg="#2c3e50", fg="#7f8c8d")
        self.detail_lbl.grid(row=2, column=1, sticky="nw", pady=(0, 16))

        self.city_lbl   = tk.Label(self.current_frame, text="", font=("Helvetica", 11),
                                   bg="#2c3e50", fg="#3498db")
        self.city_lbl.grid(row=3, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 12))

        # ── Hourly forecast ──
        tk.Label(self, text="Today's Hourly Forecast", font=("Helvetica", 13, "bold"),
                 bg="#1e2a3a", fg="#bdc3c7").pack(anchor="w", padx=20)

        self.hourly_frame = tk.Frame(self, bg="#1e2a3a")
        self.hourly_frame.pack(fill="x", padx=20, pady=8)

        # ── Tide force graph ──
        tk.Label(self, text="Today's Tide Force", font=("Helvetica", 13, "bold"),
             bg="#1e2a3a", fg="#bdc3c7").pack(anchor="w", padx=20, pady=(10, 0))

        self.tide_info_var = tk.StringVar(value="Search a ZIP code to load tide data.")
        tk.Label(self, textvariable=self.tide_info_var, font=("Helvetica", 10),
             bg="#1e2a3a", fg="#95a5a6", wraplength=480, justify="left").pack(anchor="w", padx=20)

        self.tide_canvas = tk.Canvas(self, width=480, height=190, bg="#2c3e50", highlightthickness=0)
        self.tide_canvas.pack(padx=20, pady=(6, 14))

    # ── Placeholder helpers ──
    def _clear_placeholder(self, entry):
        if entry.get() == "Enter ZIP code…":
            entry.delete(0, "end")
            entry.config(fg="#ffffff")

    def _set_placeholder(self, entry):
        if not entry.get():
            entry.insert(0, "Enter ZIP code…")
            entry.config(fg="#7f8c8d")

    # ── Fetch & display ──
    def _fetch(self):
        zipcode = self.zip_var.get().strip()
        if not zipcode or zipcode == "Enter ZIP code…" or not zipcode.isdigit() or len(zipcode) != 5:
            messagebox.showwarning("Invalid ZIP", "Please enter a valid 5-digit US ZIP code.")
            return

        self.status_var.set("Fetching weather and tides…")
        self.update()

        try:
            result = get_coords_from_zip(zipcode)
            if result is None:
                self.status_var.set("ZIP code not found. Please try another.")
                return
            lat, lon, city = result
            weather = get_weather(lat, lon)
            tide = get_tide_force_for_today(lat, lon)
        except Exception as ex:
            self.status_var.set(f"Error: {ex}")
            return

        self.status_var.set("")
        self._show_current(weather, city)
        self._show_hourly(weather)
        self._show_tide(tide)

    def _show_current(self, weather: dict, city: str):
        cur  = weather["current"]
        code = cur["weather_code"]

        self.icon_lbl.config(text=code_to_icon(code))
        self.temp_lbl.config(text=f"{cur['temperature_2m']:.0f}°F")
        self.desc_lbl.config(text=code_to_desc(code))
        self.detail_lbl.config(
            text=f"Feels like {cur['apparent_temperature']:.0f}°F  •  "
                 f"Humidity {cur['relative_humidity_2m']}%  •  "
                 f"Wind {cur['wind_speed_10m']:.0f} mph"
        )
        # Trim city name to first two parts for readability
        short_city = ", ".join(city.split(",")[:2])
        self.city_lbl.config(text=f"📍 {short_city}")

    def _show_hourly(self, weather: dict):
        # Clear old widgets
        for w in self.hourly_frame.winfo_children():
            w.destroy()

        times  = weather["hourly"]["time"]          # list of "YYYY-MM-DDTHH:MM"
        temps  = weather["hourly"]["temperature_2m"]
        codes  = weather["hourly"]["weather_code"]

        # Show every 3 hours (8 slots)
        slots = list(range(0, min(24, len(times)), 3))
        for col, i in enumerate(slots):
            hour_str = times[i][11:16]  # "HH:MM"
            hour_int = int(hour_str[:2])
            ampm     = f"{hour_int % 12 or 12}{'am' if hour_int < 12 else 'pm'}"

            cell = tk.Frame(self.hourly_frame, bg="#2c3e50", padx=6, pady=8)
            cell.grid(row=0, column=col, padx=4, pady=4, sticky="nsew")
            self.hourly_frame.columnconfigure(col, weight=1)

            tk.Label(cell, text=ampm,               font=("Helvetica", 10),    bg="#2c3e50", fg="#7f8c8d").pack()
            tk.Label(cell, text=code_to_icon(codes[i]), font=("Helvetica", 20), bg="#2c3e50"             ).pack()
            tk.Label(cell, text=f"{temps[i]:.0f}°", font=("Helvetica", 12, "bold"), bg="#2c3e50", fg="#ffffff").pack()

    def _show_tide(self, tide: dict | None):
        self.tide_canvas.delete("all")

        if not tide:
            self.tide_info_var.set("No nearby NOAA tide station found for this ZIP code.")
            self.tide_canvas.create_text(
                240,
                95,
                text="Tide data unavailable",
                fill="#95a5a6",
                font=("Helvetica", 12, "bold"),
            )
            return

        self.tide_info_var.set(
            f"Station: {tide['station_name']} ({tide['station_id']})  •  "
            f"Distance: {tide['distance_miles']:.0f} mi  •  "
            f"High/Low: {tide['peak_height']:.2f} ft / {tide['low_height']:.2f} ft"
        )

        labels = tide["labels"]
        values = tide["force_index"]
        if len(values) < 2:
            return

        left, top, right, bottom = 32, 16, 466, 160
        width = right - left
        height = bottom - top

        for g in range(0, 101, 25):
            y = bottom - (g / 100.0) * height
            self.tide_canvas.create_line(left, y, right, y, fill="#41576e", width=1)
            self.tide_canvas.create_text(left - 6, y, text=str(g), fill="#8ea6bc", anchor="e", font=("Helvetica", 8))

        self.tide_canvas.create_line(left, top, left, bottom, fill="#aab8c2", width=1)
        self.tide_canvas.create_line(left, bottom, right, bottom, fill="#aab8c2", width=1)

        points = []
        n = len(values)
        for i, value in enumerate(values):
            x = left + (i / (n - 1)) * width
            y = bottom - (value / 100.0) * height
            points.extend((x, y))

        self.tide_canvas.create_line(*points, fill="#3fc1ff", width=2, smooth=True)

        marker_hours = [0, 6, 12, 18, 23]
        for h in marker_hours:
            idx = min(range(n), key=lambda i: abs(i - h))
            x = left + (idx / (n - 1)) * width
            self.tide_canvas.create_line(x, bottom, x, bottom + 4, fill="#aab8c2", width=1)
            self.tide_canvas.create_text(x, bottom + 12, text=labels[idx], fill="#8ea6bc", font=("Helvetica", 8))


if __name__ == "__main__":
    app = WeatherApp()
    app.mainloop()
