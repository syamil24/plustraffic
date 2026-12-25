# PLUS Seremban–JB Traffic Estimator

Personal estimator for **Taman Panchor Jaya ↔ Johor Bahru**. It predicts the traffic you will meet when you arrive at each PLUS stretch, instead of only the speeds that exist at departure.

The website is static. Live TomTom calls happen only when you press **Check live traffic**.

## What it mixes

- **TomTom** live and historic speeds for corridor segments, the Panchor first mile, and the JB / CIQ last mile
- **Public PLUS incident reports** from [plus.com.my](https://www.plus.com.my/) for confirmed accidents, closures, and congestion
- **MET weather warnings** from data.gov.my
- Weekend, public-holiday, school-holiday, and festive calendars

PLUS public reports confirm incidents. They do not replace continuous speed data. This project does not use PLUS website API credentials, the internal TMC dashboard, HAWKEYE, or the paid X API.

## How the live update works

The live refresh is **not** a count of cars entering each toll. PLUS does not publish live toll-entry counts.

When you press **Check live traffic**, the collector asks TomTom for the current travel time of the whole trip, then splits that time across each stretch between tolls. Each toll is coloured from the stretch **after** that entry:

- **Green**: flowing
- **Yellow**: building
- **Red**: heavy

A slowdown does not have to start at an exit or toll. If a lane hogger, crash, or sudden queue sits in the middle of the highway, TomTom probe speeds slow that trip down, and a matching public PLUS report with a KM marker can pin the incident to that stretch. The current splitter uses the corridor travel time, so a mid-highway jam raises the total ETA immediately. Local colour on one stretch is strongest when PLUS names that KM, or when later per-stretch speeds differ.

The model also adds estimated interchange inflow, plaza delay, weather, and the traffic you are likely to meet later, because cars keep entering at every toll after you leave.

## Free TomTom key

1. Create a free Freemium account at [my.tomtom.com](https://my.tomtom.com/). No credit card is required.
2. Copy the API key.
3. Put it in a local `.env` file:

```
TOMTOM_API_KEY=your_key_here
```

Keep the key on the server only. Do not put it in the browser.

Without a key, the collector still reads public PLUS reports and MET weather, and the site falls back to the last snapshot or historic/calendar estimates.

## Local run

Python 3 is required. A Chromium-based browser (Edge, Chrome, or Chromium) is needed so the collector can read the public PLUS incident cards.

```
copy .env.example .env
python collector/server.py
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080).

- Opening the page reads the last `web/data/live.json`. It does **not** call TomTom.
- **Check live traffic** calls `POST /api/refresh`, which fetches TomTom, PLUS, and weather.
- One click uses about 4 TomTom Routing requests.
- Extra clicks are ignored while a refresh is running, then blocked for 60 seconds.

You can also refresh once from the command line:

```
python collector/collect.py
```

## Tests

```
python tests/test_plus_incidents.py
python tests/test_weather.py
python tests/test_eta.py
```

`test_eta.py` needs Node.js.

## Deploy on a VPS

A 4 GB / 4 vCPU Ubuntu VPS is enough. nginx serves the static website and proxies `/api/` to the local Python server. Live TomTom calls still happen only when a user presses **Check live traffic**. There is no background poller.

### 1. Install packages

```
sudo apt update
sudo apt install -y python3 nginx chromium-browser git
```

If `chromium-browser` is unavailable, install `chromium` or Google Chrome and set `PLUS_BROWSER` to that binary.

### 2. Copy the project

```
sudo mkdir -p /opt/plustraffic
sudo chown "$USER":"$USER" /opt/plustraffic
git clone https://github.com/syamil24/plustraffic.git /opt/plustraffic
cd /opt/plustraffic
cp .env.example .env
```

Edit `/opt/plustraffic/.env` and set:

```
TOMTOM_API_KEY=your_key_here
PLUS_HOST=127.0.0.1
PLUS_PORT=8080
```

Keep the key on the server. Do not commit `.env`.

### 3. Run the refresh server with systemd

Create `/etc/systemd/system/plustraffic.service`:

```
[Unit]
Description=PLUS traffic estimator
After=network.target

[Service]
WorkingDirectory=/opt/plustraffic
EnvironmentFile=/opt/plustraffic/.env
ExecStart=/usr/bin/python3 collector/server.py
Restart=on-failure
User=www-data
Group=www-data

[Install]
WantedBy=multi-user.target
```

Give the service user write access to the snapshot files:

```
sudo chown -R www-data:www-data /opt/plustraffic
sudo systemctl daemon-reload
sudo systemctl enable --now plustraffic
sudo systemctl status plustraffic
```

The Python server listens on `127.0.0.1:8080` only.

### 4. Put nginx in front

Create `/etc/nginx/sites-available/plustraffic`:

```
server {
    listen 80;
    server_name your.domain.or.ip;

    root /opt/plustraffic/web;
    index index.html;

    location /api/ {
        proxy_pass http://127.0.0.1:8080;
        proxy_read_timeout 120s;
        proxy_set_header Host $host;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

Enable it:

```
sudo ln -s /etc/nginx/sites-available/plustraffic /etc/nginx/sites-enabled/plustraffic
sudo nginx -t
sudo systemctl reload nginx
```

Open `http://your.domain.or.ip`. For HTTPS, point a domain at the VPS and run Certbot.

### 5. Update later

```
cd /opt/plustraffic
sudo -u www-data git pull
sudo systemctl restart plustraffic
```

If TomTom quota is exhausted, the site keeps the last snapshot, historic/calendar prediction, and any current PLUS incidents, with lower confidence.

## Limits

- Sudden crashes appear only after TomTom or public PLUS reports see them
- This will not match PLUS internal HAWKEYE toll and radar counts
- Snapshot ETAs from Google/Waze can still look shorter at departure because later interchanges have not filled yet
