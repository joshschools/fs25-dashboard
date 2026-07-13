#!/usr/bin/env bash
# Deploy patched Sales Plus to the FS25 dedicated server mods folder (SMB mount).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
MODS="${FS25_MODS_DIR:-/mnt/fs25-data/mods}"
TARGET="$MODS/FS25_Sales_Plus.zip"

if [[ ! -d "$MODS" ]]; then
  echo "Mods directory not found: $MODS" >&2
  echo "Mount SMB share first, or set FS25_MODS_DIR." >&2
  exit 1
fi

python3 - "$HERE" "$TARGET" <<'PY'
import sys
import zipfile
from pathlib import Path

src = Path(sys.argv[1])
target = Path(sys.argv[2])
out = target.with_name(target.name + ".new")
names = ["modDesc.xml", "sales.lua", "salesUi.lua", "icon_salesPlus.dds"]
with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    for name in names:
        zf.write(src / name, arcname=name)
print(out)
PY

NEW="${TARGET}.new"
if [[ -f "$TARGET" ]]; then
  cp -a "$TARGET" "$MODS/FS25_Sales_Plus.zip.bak-$(date +%Y%m%d-%H%M%S)"
fi
cp -f "$NEW" "$TARGET"
rm -f "$NEW"
echo "Deployed patched Sales Plus → $TARGET"
echo "Restart the dedicated server for the change to load."
