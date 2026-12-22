# PresentationTool

Use your phone as a presentation clicker. No app and no dependencies, just Python 3.

## Usage

1. Run `python3 clicker.py` on the laptop (on Windows: `python clicker.py`).
2. Scan the QR code it shows with your phone's camera, or type in the URL printed below it.
   The phone must be on the same Wi-Fi network.
3. Click into your presentation window so it has focus.
4. Tap anywhere on the phone to go to the next slide. The bar at the bottom goes back one slide.

Taps send the Right and Left arrow keys. These work in PowerPoint, LibreOffice Impress,
Google Slides, PDF viewers and most other presentation programs.

The URL includes a random key, so other people on the network can't control your slides.
Use `--no-key` to turn this off, and `--port 9000` to use a different port.

## Requirements

- **Windows:** nothing extra. Click "Allow" if Windows Firewall asks about Python.
- **Linux (X11):** `xdotool`
- **Linux (Wayland):** `wtype` or `ydotool`
