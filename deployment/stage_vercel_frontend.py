import argparse
import json
from pathlib import Path
import shutil
from urllib.parse import urlsplit

parser = argparse.ArgumentParser()
parser.add_argument("backend")
parser.add_argument("destination", type=Path)
args = parser.parse_args()
origin = urlsplit(args.backend)
if origin.scheme != "https" or not origin.hostname or origin.username or origin.password or origin.path not in ("", "/") or origin.query or origin.fragment:
    parser.error("Provide the Render HTTPS origin")
destination = args.destination.resolve()
destination.mkdir(parents=True, exist_ok=False)
repo = Path.cwd()
site = destination / "public"
shutil.copytree(repo / "static", site / "static")
(site / "static/index.html").replace(site / "index.html")
config = {
    "framework": None,
    "outputDirectory": "public",
    "rewrites": [{"source": "/api/:path*", "destination": f"https://{origin.netloc}/api/:path*"}],
}
(destination / "vercel.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
