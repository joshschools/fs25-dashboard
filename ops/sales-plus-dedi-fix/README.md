# Sales Plus — dedicated server fix

Patched `FS25_Sales_Plus` for FS25 dedicated servers.

## Problem

Ragman2414's Sales Plus recalculates sale price, age, and operating hours in `Sales:addSale()` using `math.random()`. On a dedicated server that hook runs on **every client**, so each player sees different listings/prices. The authoritative list in `savegame/sales.xml` can also disagree with what clients show.

## Fix

Run `addSale` logic **server-side only** (`if g_server == nil then return end`). Same approach as [FraserCowModding's community fix](https://frasercowmodding.itch.io/sales-plus-dedicated-server-fix); this repo vendors the patch for repeatable deploy.

## Deploy

From the repo root (SMB mount must be active):

```bash
./ops/sales-plus-dedi-fix/deploy.sh
```

Then restart the dedicated server (web admin https://fs25.lan:8443 or kill/restart `dedicatedServer.exe` on the VM).

## Verify

1. Admin console: `rgGenerateSale`
2. After autosave, check listing count grows:
   ```bash
   rg -c '<item ' /mnt/fs25-data/savegame1/sales.xml
   ```
3. Two clients should show the same prices for the same `xmlFilename`.

## Rollback

`deploy.sh` backs up the previous zip to `mods/FS25_Sales_Plus.zip.bak-<timestamp>`.
