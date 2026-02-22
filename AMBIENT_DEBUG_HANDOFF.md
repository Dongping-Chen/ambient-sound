# Ambient Audio Debug Handoff (iPhone / iPad / macOS)

Last updated: 2026-02-20

## Purpose
- This is the handoff/debug reference for the ambient noise refactor.
- Read this before changing `AmbienceService`, `SettingsSheet` sound UI, or backend `ambience_*` command handling.

## Scope Implemented
- Replaced legacy ambient sound model with one canonical catalog based on filtered assets:
  - `analysis/ambient/unpacked_ambience/filtered_ambient/wav`
- Deleted old ambience files and old id mappings (frontend + backend asset set now matches the 30 curated clips only).
- Switched to a single-volume topology:
  - one global `masterVolume`
  - per-sound child volume in `activeAmbience[id]`
- Master output is intentionally headroom-limited:
  - actual gain uses `masterVolume * 0.5` (max output is half of previous behavior)
- Added UI mute toggle on the left speaker icon (iOS/iPad/mac):
  - tap once: mute (`activeAmbience` cleared, players fade out and stop),
  - tap again: restore previous mix (`activeAmbience` restored, players fade in).
- Kept non-abrupt transitions:
  - fade-in/fade-out + ramped volume updates in native playback.
- Unified command/state path so backend audio commands always apply even when Settings is closed.

## Key Files
- Catalog / mapping:
  - `clawatar-app/Shared/Models/AmbientSoundCatalog.swift`
- Runtime native audio engine:
  - `clawatar-app/Shared/Services/AmbienceService.swift`
- Persisted state + command application:
  - `clawatar-app/Shared/Models/AppState.swift`
- Transport command handling:
  - `clawatar-app/Shared/Services/WebSocketService.swift`
- Sound UI (shared into mac build):
  - `clawatar-app/iOS/SettingsSheet.swift`
- Runtime state sync entry points:
  - `clawatar-app/iOS/ContentView.swift`
  - `clawatar-app/iOS/ClawatarApp.swift`
  - `clawatar-app/macOS/ClawatarMacApp.swift`
  - `clawatar-app/macOS/MacContentView.swift`

## Runtime Flow (Command -> Sound)
1. Backend sends command (`set_ambience`, `ambience_toggle`, `ambience_volume`, `ambience_master_volume`, `ambience_preset`).
2. `WebSocketService.handleIncomingText(...)` routes command.
3. `AppState.applyViewerCommandPayload(...)` updates persisted native state.
4. `AmbienceService.shared.syncState(...)` applies state to live players.
5. Player volumes are computed as:
   - `effective = soundVolume * masterVolume * 0.5`
6. Fade/ramp logic prevents hard cuts.

## Supported Audio Commands
- `set_ambience`
  - payload expects `sounds` as array of `{id, volume}`.
- `ambience_master_volume`
  - payload: `{ volume }`
- `ambience_toggle`
  - payload: `{ id, enabled }`
- `ambience_volume`
  - payload: `{ id, volume }`
- `ambience_preset`
  - payload: `{ preset }`

## ID Normalization Rules
- All incoming ids are normalized through `AmbientSoundCatalog.canonicalID(...)`.
- Canonical ids are the curated clip ids (e.g. `PinkNoise`, `Rainthunder`, `KitchenWaterOnly_1`).
- Normalization is case-insensitive, but legacy old-id aliases were removed on purpose.
- Unknown ids are ignored safely.
- Volumes are clamped to `[0, 1]`.
- Volume `< 0.01` is treated as off (removed from active map).

## Asset Reality (Important)
- Filter summary lists 37 keeps, but only 30 wav assets are currently present/used in `filtered_ambient/wav`.
- Runtime bundle now intentionally contains only those 30 converted mp3 files.
- No fallback to older synthetic pack is expected anymore.

## Resource Packaging
- Active audio files are read from app bundle:
  - `WebViewer/ambience/<BackendName>.mp3` (fallback to `.wav` in `AmbienceService`)
- Current pipeline source:
  - `vrm-viewer/public/ambience`
- Then copied into app bundle by existing WebViewer copy step.

## Build/Deploy Checklist
1. Build web:
   - `cd /Users/dongpingchen/.openclaw/workspace/vrm-viewer && npm run build`
2. Sync web assets to app:
   - `rsync -a --delete /Users/dongpingchen/.openclaw/workspace/vrm-viewer/dist/ /Users/dongpingchen/.openclaw/workspace/clawatar-app/Shared/Resources/WebViewer/`
3. Regenerate Xcode project:
   - `cd /Users/dongpingchen/.openclaw/workspace/clawatar-app && xcodegen generate`
4. Build iPhone:
   - `xcodebuild -project Clawatar.xcodeproj -scheme Clawatar -destination 'id=71AB3CBF-D9C9-4E25-A207-2BA8749F7880' -derivedDataPath build build`
5. Build iPad:
   - `xcodebuild -project Clawatar.xcodeproj -scheme Clawatar -destination 'id=D312FC57-DF0B-4FBC-89C0-598F61D7D494' -derivedDataPath build build`
6. Build macOS:
   - `xcodebuild -project Clawatar.xcodeproj -scheme ClawatarMac -destination 'platform=macOS' -derivedDataPath build build`

## Quick Debug Commands
- Verify bundled ambient files (iOS build output):
  - `ls -1 clawatar-app/build/Build/Products/Debug-iphonesimulator/Clawatar.app/WebViewer/ambience`
- Verify bundled ambient files (mac build output):
  - `ls -1 clawatar-app/build/Build/Products/Debug/ClawatarMac.app/Contents/Resources/WebViewer/ambience`
- Find ambience command handling:
  - `rg -n "set_ambience|ambience_master_volume|ambience_toggle|ambience_volume|ambience_preset" clawatar-app/Shared/Models/AppState.swift clawatar-app/Shared/Services/WebSocketService.swift`

## Known Pitfalls
- Do not assume old ids are canonical; always normalize via catalog.
- Avoid introducing heavy `.onChange` chains in `macOS/MacContentView.swift`; it can trigger Swift type-check blowups.
- In this environment, prefer `rsync --delete` over `rm -rf` copy patterns.
- If audio is "silent":
  - verify file exists in built app bundle,
  - verify canonical id resolves in `AmbientSoundCatalog`,
  - verify `activeAmbience` contains the canonical id,
  - verify master/per-sound volumes are not near zero.
- If mute icon is enabled, active sounds are intentionally forced to empty until unmuted.

## How To Add New Sounds Safely
1. Add converted file to `vrm-viewer/public/ambience` with backend clip base name.
2. Register in `AmbientSoundCatalog.sounds`.
3. Optionally add to category/presets.
4. Rebuild using checklist above.
5. Verify file exists in both iOS/mac built bundle paths.
