# Copy to sekrety.py (same folder as main.py), fill in, upload both to the board:
#   mpremote connect COM4 cp sekrety.py :sekrety.py
# sekrety.py is git-ignored. Values are the same as in the backend .env / main4.py.
WIFI_SSID = "TWOJE_SSID"
WIFI_HASLO = "TWOJE_HASLO"
INGEST_KEY = ""          # X-Ingest-Key of the backend
AES_KEY = "0" * 32       # FRAME_AES_KEY of the backend, 32 hex chars
