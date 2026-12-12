"""Start the Smart Attendance web app.

    python run.py            -> http://localhost:5000  (phones on the same Wi-Fi use the address printed below)
"""
import os

from app import create_app, lan_ip

app = create_app()

if __name__ == "__main__":
    port = app.config["PORT"]
    print(f"\n  Open on this computer:  http://localhost:{port}")
    print(f"  Phones on the same Wi-Fi: http://{lan_ip()}:{port}\n")
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1", threaded=True)
