# Hetty's Hideout Dashboard

A live system dashboard for a small secondary screen (built for an 8.8" 1920×480 panel inside a PC case). It shows CPU and GPU temperatures, load, clocks and power, RAM and VRAM, FPS, what's playing in Windows, the local weather and live fantasy football scores. When the PC sits idle, an animated aurora screen with a clock, the weather, the current song and every league's score takes over the main monitors.

![Dashboard in demo mode](docs/dashboard.png)

![Idle screen](docs/idle-screen.png)

*Screenshots show demo mode, which runs with sample data whenever the helper isn't running.*

## How it works

`server.py` is a small Python HTTP server (standard library only). It serves the pages and one JSON endpoint, `/api/state`, which merges these sources on background threads:

| Source | What it supplies | Key needed |
|---|---|---|
| [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) web server | CPU/GPU temps, load, clocks, power, RAM, VRAM, FPS | No |
| Windows media controls (`winrt` packages) | Song title, artist, album art and progress from Spotify, YouTube, etc. | No |
| [Open-Meteo](https://open-meteo.com/) | Current conditions, high and low | No |
| [Sleeper API](https://docs.sleeper.com/) | Your leagues, matchups, starters and points | No |
| ESPN public scoreboard | Game clock and status for each starter | No |

The front end (`index.html`) polls `/api/state`, animates the aurora background on a canvas and renders every card. Each source fails on its own: a missing sensor shows `--` and the music card hides itself, and the rest of the screen carries on. If the server isn't reachable at all, the page falls back to demo data, so the layout can be worked on in any browser.

Other pieces:

- `control.html` picks the league to show, or rotates through all of them. Open `http://127.0.0.1:8787/control`, or reach it from a phone on the same network if `allow_phone` is turned on.
- `ambient.html` is the idle screen. The server watches for input inactivity and opens it full-screen on the main monitors. It never covers a full-screen game or video, and it closes itself after a set time so Windows can still turn the screens off.
- `launch.ps1` finds the wide 4:1 display by its shape, so it works at any Windows scaling, and opens the dashboard there in an Edge kiosk window.
- `python server.py --test` checks every data source and writes `selftest.json` and `sensors.txt` for troubleshooting.

## Setup (Windows)

1. Download [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases) and run it as administrator. Under **Options**, turn on **Remote Web Server → Run**, **Run On Windows Startup**, and **Start Minimized / Minimize To Tray**.
2. Run `Install.bat`. It finds Python, installs the now-playing packages, adds the dashboard to Windows startup and runs the self-test.
3. Run the dashboard once to create `config.json`, then set your `sleeper_username` and weather location in it.
4. Run `Start Dashboard.bat`. Use `Stop Dashboard.bat` to close it and `Preview Idle Screen.bat` to see the idle screen right away.

### config.json

| Key | Default | Meaning |
|---|---|---|
| `port` | `8787` | Local port for the helper |
| `allow_phone` | `false` | Listen on the network so a phone can open `/control` |
| `sleeper_username` | `""` | Your Sleeper username |
| `weather` | Brookville, PA | `place`, `lat`, `lon` for the weather card |
| `lhm_url` | `http://localhost:8085/data.json` | LibreHardwareMonitor's endpoint |
| `league_names` | `{}` | Optional short names: `{"league_id": "Name"}` |
| `auto_rotate_leagues` / `rotate_seconds` | `false` / `45` | Cycle through leagues automatically |
| `idle_screen` | on, 5 min, 2 h | `enabled`, `after_minutes`, `max_hours` |

## Fonts

[Big Shoulders Display](https://fonts.google.com/specimen/Big+Shoulders+Display) and [Barlow Semi Condensed](https://fonts.google.com/specimen/Barlow+Semi+Condensed), included under the SIL Open Font License (see `fonts/`).

## License

MIT for the code. The fonts keep their own OFL license.
