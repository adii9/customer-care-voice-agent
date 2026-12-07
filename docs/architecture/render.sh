#!/usr/bin/env bash
# PNG and PDF from architecture.svg with headless Chrome/Chromium.
set -euo pipefail
cd "$(dirname "$0")"
CHROME=${CHROME:-$(command -v google-chrome || command -v chromium || command -v chromium-browser)}
"$CHROME" --headless --disable-gpu --no-sandbox --hide-scrollbars --window-size=1900,1180 \
  --screenshot="$PWD/architecture.png" "file://$PWD/architecture.svg" 2>/dev/null
cat > /tmp/arch-print.html <<HTML
<html><head><style>@page{size:1900px 1180px;margin:0}body{margin:0}</style></head>
<body><img src="file://$PWD/architecture.svg" width="1900" height="1180"></body></html>
HTML
"$CHROME" --headless --disable-gpu --no-sandbox --no-pdf-header-footer --print-to-pdf="$PWD/architecture.pdf" \
  /tmp/arch-print.html 2>/dev/null
echo "wrote architecture.png and architecture.pdf"
