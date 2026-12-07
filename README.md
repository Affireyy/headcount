<p align="center"><img src="static/logo.svg" alt="Headcount" width="96" height="96"></p>

<h1 align="center">Headcount</h1>

A small web dashboard that lists every Python web app (Flask or otherwise) running on the machine it is hosted on. Built for low-power boards like a Raspberry Pi, with no database and only two dependencies.

For each site it shows:

| Column | Description |
| --- | --- |
| Title | The `<title>` of the site's main HTML file |
| Port | The TCP port the app listens on (links to the site) |
| URL | The public cloudflared URL, if the app is exposed through a tunnel |
| Python file | Path to the script that runs the app |
| Memory | RSS memory of the process, including child workers |
| CPU | CPU usage of the process, where 100% is one full core |
| Uptime | Time since the process started |
| User | The user that runs the process |
| Started by | "Started by systemd" or "Not started by systemd" |
| Service file | The systemd unit name, if started by systemd |

The page refreshes itself every 5 seconds.

## Requirements

- Python 3.8 or newer
- Flask and psutil
- Linux (process and systemd detection read from `/proc`)

## Install

```
pip install flask psutil --break-system-packages
```

## Run

```
sudo python3 app.py
```

Then open `http://<host>:5050`.

Run it as root. Without root the OS hides processes owned by other users, so some sites will be missing. The page shows a notice when it is not running as root.

To change the port, set `DASH_PORT`:

```
sudo DASH_PORT=8080 python3 app.py
```

## Run at boot

Copy the project to `/opt/headcount/`, then install the service file:

```
sudo cp headcount.service /etc/systemd/system/
sudo systemctl enable --now headcount
```

## How it works

- **Discovery:** finds Python-based processes (python, gunicorn, uwsgi, waitress, hypercorn, uvicorn) that are listening on a TCP port. Gunicorn workers are grouped under their master process.
- **Title:** reads `<title>` from `templates/index.html` (or `home.html`, `main.html`) next to the script. If that is missing or the title is a Jinja placeholder, it requests `http://127.0.0.1:<port>/` and reads the title from the response.
- **Python file:** taken from the process command line. Also handles `gunicorn app:app`, `flask --app` and the `FLASK_APP` environment variable.
- **Systemd:** reads the process cgroup in `/proc/<pid>/cgroup` to find the `.service` unit it belongs to.
- **URL:** reads hostname-to-port mappings from cloudflared config files in `/etc/cloudflared`, `/root/.cloudflared` and `/home/*/.cloudflared`. Quick tunnels (`--url`) are matched by port, and the trycloudflare URL is read from the service's journal when possible.

### Manual URL mapping

Tunnels managed from the Cloudflare dashboard (token based) have no local config, so Headcount cannot detect their URL. Create `urls.json` next to `app.py` to map ports by hand:

```json
{
  "5000": "https://example.com",
  "5001": "https://other.example.com"
}
```

Entries in this file override anything detected automatically.

## Project layout

```
headcount/
  app.py               Flask app and process detection
  headcount.service    systemd unit
  templates/
    index.html         Page structure
  static/
    style.css          Styles, with light and dark themes
    logo.svg           Logo, used in the page header, favicon and README
    favicon-32.png     Favicon fallback
    apple-touch-icon.png  Home screen icon for phones and tablets
    script.js          Fetches /api/sites and draws the table
```

`GET /api/sites` returns the same data as JSON if you want to use it elsewhere.

## Customizing

- **Refresh rate:** change `REFRESH_MS` at the top of `static/script.js`.
- **Colors:** edit the variables at the top of `static/style.css`.
- **Which processes are listed:** edit `PY_NAMES` at the top of `app.py`.

## Security

Headcount exposes file paths, usernames and process details. Keep it on your local network or a private network such as Tailscale. Do not publish it through a public tunnel.