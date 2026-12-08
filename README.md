# Lorex DVRIP Cameras for Home Assistant

Control Lorex / Dahua cameras over **DVRIP**, the binary TCP protocol that Dahua ConfigTool and the Lorex app use. It works on cameras that have no web UI, no HTTP API and no working ONVIF, such as the Lorex **W462AQC** Wi-Fi pan/tilt camera.

| Entity | What it does |
|---|---|
| Switch **Privacy mode** | Lens turns away and the stream goes dark (`LeLensMask`) |
| Buttons **Pan left / Pan right / Tilt up / Tilt down** | Step the view; step size set in the options (default 0.05) |
| Button **Home view** | Go to the zone named *Home* |
| Select **Zone** | Your saved views; picking one moves the camera there |
| Text **Zone name** + button **Save zone** | Save the current view under that name (an existing name is updated) |
| Button **Delete zone** | Delete the zone the camera is at (pick it in *Zone* first); *Home* is protected |
| Numbers **Pan position / Tilt position** | Exact position, −1…1 (+x right, +y up) |
| Button **Resync position** | Re-reads the real position after the camera was moved from the Lorex app (about 10 s of no video) |
| Binary sensors **Motion / Person detected** | Pushed by the camera as they happen (no polling) |
| Switches **Motion detection / Person detection** | Turn the camera's detections on or off |
| Number **Motion sensitivity** (1–6), select **Person detection sensitivity** | Detection tuning |
| Switches **Mirror image / Flip image**, select **Day/night mode** | Image settings (Auto, Always color, Always black & white) |

Services, which target the Zone select entity:
- `lorex_dvrip.save_zone` (`name`): saves the current view as a zone.
- `lorex_dvrip.delete_zone` (`name`): deletes a zone.
- `lorex_dvrip.move_to` (`x`, `y`): pans/tilts to an exact position.

Settings entities sit in the device's *Configuration* section. A setting the camera doesn't have is skipped, so other models get only what they support.

All of these work with the HomeKit Bridge too. Buttons show up as momentary switches, and the zone select as a set of switches.

There is no camera (video) entity. Use your existing stream (RTSP, Scrypted, go2rtc) next to these controls.

Tested with a **Lorex W462AQC, firmware 2.800.020000000.11.R**, with DVRIP on TCP **35000**. Most Dahua devices use port 37777. Other Lorex/Dahua pan/tilt cameras that support `ptz.moveAbsolutely` should work; please open an issue either way.

## Install

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/savabg/ha-lorex-dvrip` as an *Integration*.
2. Install **Lorex DVRIP Cameras**, then restart Home Assistant.
3. Settings → Devices & services → **Add integration** → *Lorex DVRIP Cameras*. Enter the camera's IP, port and admin login.

> **Careful with the password.** After a few wrong logins the camera locks the account for about 30 minutes, and RTSP is locked too. The integration makes exactly one login attempt per submit. If the camera later rejects the stored password, the integration stops and asks you to re-enter it instead of retrying.

## Position and zones

The camera can't report where it is pointing, so the integration tracks the position itself.
- **Moves from Home Assistant** are absolute, so the tracked position stays right.
- **Moves from the Lorex app** aren't seen. Press **Resync position** afterwards. It switches privacy mode on and off: the camera stores its real position when privacy goes on and returns there when it goes off.
- **First setup** starts from that stored position, which also becomes the *Home* zone.

To add or update a zone from a dashboard: aim the camera with the buttons, type a name in **Zone name**, then press **Save zone**. The `lorex_dvrip.save_zone` action does the same from scripts.

On the W462AQC, the useful pan range is about −0.4…0.4. Near ±1 the camera faces the walls behind it. A step of 0.27 is about ¾ of the frame width.

## Events

The integration subscribes with `eventManager.attach {"codes": ["All"]}` on its persistent session. The camera then pushes `client.notifyEventStream` messages, for example `{"Code": "SmartMotionHuman", "Action": "Start"}` and later `"Stop"`.
- **Person detected** is on between `SmartMotionHuman` Start and Stop.
- **Motion** is on while any detection is active (`VideoMotion`, `SmartMotionHuman` or `SmartMotionVehicle`). With person detection on, the W462AQC sends only person events, never plain `VideoMotion`.
- If a Stop never arrives, a sensor clears itself after 2 minutes.
- After a reconnect, the integration subscribes again.

## Protocol notes

- **Login** is two steps, 32-byte headers: `a0` → `b0` challenge (`Realm`, `Random`), then `user&&H1H2`.
  - H1 = MD5(user:random:MD5(user:realm:pass)).
  - H2 = MD5(user:random:dahua8(pass)), where dahua8 is Dahua's legacy 8-character hash.
- **JSON-RPC** goes in `f6` packets: `{"id", "method", "params", "session"[, "object"]}`.
- **Keepalive:** the session ends **60 s after login** unless the client sends the binary keepalive, a 32-byte header that is all zeros except byte 0 = `a1`. The camera answers `b1`. JSON calls, including `global.keepAlive`, don't extend the session. The integration sends `a1` every 20 s and keeps one session open.
- **Settings:** `configManager.getConfig/setConfig` with `"channel": 0`.
  - Privacy is `LeLensMask.Enable`. Detection is `MotionDetect` (`Enable`, `Level` 1–6) and `SmartMotionDetect` (`Enable`, `Sensitivity`).
  - Image is `VideoImageControl` (`Mirror`, `Flip`) and `VideoInDayNight[*].Mode` (`Brightness`, `Color`, `BlackWhite`).
  - `setConfig` replaces a whole section, so the integration always reads, changes one field, then writes.
- **PTZ:**
  - `ptz.factory.instance {"channel": 0}` returns an object id.
  - `ptz.moveAbsolutely {"position": [x, y, 0], "speed": [1, 1, 1]}` moves the camera.
  - The W462AQC accepts presets but ignores them.

## Development

```
pip install -r requirements_test.txt
python -m pytest -q
```

The tests run against a simulated camera that speaks DVRIP on a local TCP port, including the login hashing.
