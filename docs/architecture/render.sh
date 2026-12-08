#!/usr/bin/env bash
# PNG and PDF from each architecture SVG with headless Chrome/Chromium.
set -euo pipefail
cd "$(dirname "$0")"
CHROME=${CHROME:-$(command -v google-chrome || command -v chromium || command -v chromium-browser)}
for stem in architecture architecture-demo; do
  read -r W H < <(sed -n 's/.*<svg [^>]*width="\([0-9]*\)" height="\([0-9]*\)".*/\1 \2/p' "$stem.svg" | head -1)
  "$CHROME" --headless --disable-gpu --no-sandbox --hide-scrollbars --window-size="$W,$H" \
    --screenshot="$PWD/$stem.png" "file://$PWD/$stem.svg" 2>/dev/null
  cat > /tmp/arch-print.html <<HTML
<html><head><style>@page{size:${W}px ${H}px;margin:0}body{margin:0}</style></head>
<body><img src="file://$PWD/$stem.svg" width="$W" height="$H"></body></html>
HTML
  "$CHROME" --headless --disable-gpu --no-sandbox --no-pdf-header-footer --print-to-pdf="$PWD/$stem.pdf" \
    /tmp/arch-print.html 2>/dev/null
  echo "wrote $stem.png and $stem.pdf"
done
