"""Run the app: python -m server --port 8801 [--context PATH]"""

from server.app import make_app
from server.toolkits.app_server import serve

serve(make_app, port=8801)
