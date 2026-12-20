# SmartHQ Home Assistant Integration

[![GitHub Release](https://img.shields.io/github/v/release/geappliances/geappliances-smarthq-integration?style=flat-square&color=orange&label=RELEASE)](https://github.com/geappliances/geappliances-smarthq-integration/releases)
[![License: BSD 3-Clause](https://img.shields.io/badge/LICENSE-BSD--3--CLAUSE-green?style=flat-square)](https://github.com/geappliances/geappliances-smarthq-integration/blob/main/LICENSE)
[![HACS](https://img.shields.io/badge/HACS-Custom-41BDF5?style=flat-square)](https://github.com/hacs/integration)
[![Community](https://img.shields.io/badge/COMMUNITY-forum-blue?style=flat-square)](https://community.home-assistant.io)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=geappliances&repository=geappliances-smarthq-integration&category=integration)

---

Home Assistant custom integration for GE Appliances SmartHQ connected devices.

This integration uses **OAuth2 Application Credentials** with Authorization Code flow (no PKCE, empty scope).

---

## Current Limitations

This integration is built exclusively on the **SmartHQ v2 public developer API**. The SmartHQ mobile app communicates over GE's internal v1 API, which exposes capabilities not available through the public v2 path. As a result, some product lines have limited or no support in Home Assistant even when the app shows full control:

| Product Line | Status | Notes |
|---|---|---|
| **Oven / Wall Oven / Range** | ⚠️ Limited | Only basic toggles (Sabbath, Control Lock) and notification settings are available. Cooking features (cavity temperature, cooking mode, cook time, remote start) are served via the app's internal API and are not yet exposed through the v2 public API. The App & Cloud team is actively working to expand oven support. |
| **Advantium (Speed Cook Oven)** | ❌ Not supported | The Advantium device has no appliance-specific services registered in the v2 API. Only common services (firmware, RSSI, etc.) may appear. |
| **Fisher & Paykel / Haier appliances** | ⚠️ Limited / ❌ Not supported | These brands use the same SmartHQ Cloud and mobile app as GE Appliances, but appear not to be fully migrated to the SmartHQ v2 public developer API yet. Depending on the model, this can mean missing readings (e.g., current temperature) or no device-specific services being exposed at all. |
| **Electric / Gas / Induction Cooktops** | ⚠️ Limited | Active cooktop control features may not be exposed through the v2 API. Basic status and settings entities may appear. |

> If your appliance connects successfully but shows fewer entities than expected, the most likely cause is that the cooking or control services for your specific model are not yet exposed through the v2 public developer API — not a bug in the integration.

---

## How It Works — Service-Based Entity Discovery

This integration is built on the **SmartHQ Developer Portal Cloud API**, which exposes each appliance's capabilities as a list of **Services**. Every SmartHQ device commissioning declares which services it supports (e.g. `cooking.mode.v1`, `laundry.state.v1`, `toggle`, `meter`, etc.).

**At startup, the integration:**
1. Queries the SmartHQ Cloud API for all devices commissioned to your account
2. Reads the **Services** list returned for each device
3. Automatically creates the appropriate Home Assistant entities based on the service types and supported commands found

This means **no hardcoded device support is needed** — any appliance commissioned through SmartHQ and supported by the Developer Portal API will automatically get entities in Home Assistant, as long as the relevant service types are handled by the integration.

### Service → Entity Mapping

| Service Type | Supported Commands | HA Platform |
|---|---|---|
| `cooking.mode.v1` | `set`, `adjust.timer` | **select**, **number**, **button** |
| `cooking.state.v1` | `stop` | **button**, **sensor** |
| `laundry.state.v1` | *(read-only)* | **sensor** |
| `laundry.mode.v1` | `set` | **select** |
| `toggle` | `toggle.set` | **switch** |
| `mode` | `mode.set` | **select** or **switch** |
| `trigger` | `trigger.do` | **button** |
| `temperature` | `temperature.set` | **sensor** or **number** |
| `integer` | `integer.set` | **number** or **sensor** |
| `meter` | *(read-only)* | **sensor** |
| `firmware.v1` | `firmware.v1.upgrade` | **sensor** + **button** |
| `door` | *(read-only)* | **binary_sensor** |
| `filter.v1` | *(read-only)* | **binary_sensor** |
| `brew.mode.v1` | *(read-only)* | **sensor** |
| `coffeebrewer.v1/v2` | `set` | **select**, **button**, **binary_sensor** |
| `cycletimer` | *(read-only)* | **sensor** |
| `stopwatch` | *(read-only)* | **sensor** |
| Settings API (BOOLEAN) | REST PUT/PATCH | **switch** (notifications/alerts) |

> In addition to service-based entities, the **Settings API** (REST `/v2/device/{id}/setting/*`) is polled every 30 seconds to expose BOOLEAN notification/alert toggles as switches.

---

## Installation

### Option A: Install via HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=geappliances&repository=geappliances-smarthq-integration&category=integration)

1. Click the button above — your Home Assistant will open the HACS custom repository dialog automatically
2. Click **"Download"** to install the integration
3. Restart Home Assistant

> **Don't have HACS?** Install it from [hacs.xyz](https://hacs.xyz/docs/use/download/download/) first, then return here.

### Option B: Manual Installation

Copy this folder to your Home Assistant configuration directory:
```bash
/config/custom_components/smarthq
```

Restart Home Assistant after installation.

### 2. Setup Application Credentials

Before adding the integration, you need to obtain OAuth2 credentials from SmartHQ Developer Portal:

#### Step 1: Register Your Application
1. Open a browser and go to [SmartHQ Developer Portal](https://developer.smarthq.com)
2. Log in with your SmartHQ account
3. Click **"Apps"** in the top menu
4. Click **"Add app"** button

<img width="944" height="585" alt="image" src="https://github.com/user-attachments/assets/65e43b22-27cc-499d-bab4-097d6e0d70cb" />

#### Step 2: Configure Your App
1. Enter a **unique Machine name** (e.g., `homeassistant_yourname` or `ha_<something_unique>`)
   > ⚠️ **Do NOT use the plain name `homeassistant`.** The Machine name must be globally unique on the SmartHQ Developer Portal. A name that is already taken (such as `homeassistant`) causes the OAuth login to fail with an `OAuth2.0 Error` / `User session expired` message. Pick your own unique name.
2. Set **Callback URL** to: `https://my.home-assistant.io/redirect/oauth`
3. Click **"ADD APP"**
4. Copy your **Client ID** and **Client Secret** (you'll need these)

<img width="1245" height="636" alt="image" src="https://github.com/user-attachments/assets/9d70bb9d-72d4-456c-a72c-ddd713edda7d" />

#### Step 3: Add Credentials to Home Assistant
1. In Home Assistant, go to **Settings** → **Devices & Services**
2. Click the three-dot menu (⋮) in the top right
3. Select **"Application Credentials"**
4. Click **"Add application credential"** in the bottom right
5. Search for and select **"SmartHQ"** in **"Integration"** section
6. If you already have OAuth Client ID/Client Secret:
   - Enter **Name**
   - Enter your **Client ID** (OAuth2 Client ID)
   - Enter your **Client Secret** (OAuth2 Client Secret)
   - Click **"Add"**

   <img width="544" height="655" alt="image" src="https://github.com/user-attachments/assets/425033db-7b29-4329-a819-9615b2dd0eca" />

7. If you don't have credentials yet:
   - Follow **Step 1** & **Step 2** and complete the app registration steps above
   - Return and enter your credentials

### 3. Add the SmartHQ Integration
1. Go to **Settings** → **Devices & Services**
2. Click **"+ Add Integration"**
3. Search for and select **"SmartHQ"**
   - If the integration is not found in the list, restart HA then try again.
4. You'll be redirected to SmartHQ login page
5. Log in with your SmartHQ account
6. If you see an **"Authorize"** window, click **"Authorize"** to grant Home Assistant access and click **"Save"**

   <img width="742" height="308" alt="image" src="https://github.com/user-attachments/assets/21aff895-9903-45f1-add8-25baea30c9ed" />

7. Click **"Link account"** to complete the setup

   <img width="355" height="269" alt="image" src="https://github.com/user-attachments/assets/e7b7b933-7ce2-4fbb-a59f-da79c7d679d3" />

8. Click **"Finish"** when you see the success message

Your SmartHQ devices will now appear in Home Assistant with entities automatically created based on each appliance's services!

---

## Supported Devices

Because entity creation is **fully service-driven**, any SmartHQ-commissioned appliance whose service types are handled by this integration will work automatically. The devices below have been verified and tested.

### Indoor Smoker (Arden)
- **Sensors**: Cavity temperature, Probe temperature, Cook time remaining, Preheat progress, Signal strength, Firmware version
- **Switches**: Control Lock, Cavity Light, Smoke On/Off, Auto Warm
- **Selects**: Cooking mode (Brisket, Chicken, Wings, Pork Ribs, Pork Butt, Salmon, Custom, Warm), Doneness level, Smoke level, Temperature units, Cook Target Method (Probe / Timer)
- **Numbers**: Cavity target temperature, Probe target temperature, Cook time, Auto Warm hold time, Early alert time
- **Buttons**: Send to Smoker, Restore defaults, Firmware Update
- **Binary Sensors**: Probe connected
- **Switches (Alerts)**: Smoke Clear Alert, Start Alert, Door Alert, Finish Alert, Early Alert, Preheat Complete, Auto Warm Reminder, Software Updates

Total: **~40 entities**

<img width="1492" height="690" alt="image" src="https://github.com/user-attachments/assets/2353d041-47b1-43ef-aa01-206864a775a2" />

### Café Coffee Brewer
- **Sensors**: Run status, Cycle, Sub-cycle
- **Selects**: Brew Strength (Light/Medium/Bold), Brew Size (10/12/14 Oz, Carafe), Brew Temperature (85–95°C)
- **Buttons**: Brew Start, Brew Stop, Firmware Update
- **Binary Sensors**: Pot Present, Out of Water, Out of Beans, Clean Brew Basket
- **Switches (Alerts)**: Add Beans, Add Water, Clean Brew Basket, Lock/Check Brew Basket, Lock/Check Burr Grinder, Align Carafe, Brew Cycle Status, Brewing Completed, Software Updates

Total: **~20 entities**

<img width="1498" height="533" alt="image" src="https://github.com/user-attachments/assets/7f212918-5ae6-45d4-a5aa-e1e13007736a" />

### Dryer
- **Sensors**: Run status, Cycle, Sub-cycle, Spin, Temperature, Rinse, Soil level, Energy meter, Firmware version, Signal strength
- **Buttons**: Start, Stop, Firmware Update
- **Selects**: Remote cycle selection
- **Switches**: Control Lock, Washer Link
- **Switches (Alerts)**: Cycle Complete, Clothes Damp, Cycle Ending Soon, Delay Start, Dryer Sheets alerts, Dryer Vent Blocked, Unattended Clothes, Software Updates

Total: **~30 entities**

### Combination Washer/Dryer
- **Sensors**: Run status, Cycle, Sub-cycle, Spin, Temperature, Rinse, Soil level, Energy meter, Signal strength, Firmware version
- **Switches (Alerts)**: Pre-Cycle End, Wash Complete, Cycle Complete, Lint Filter Clogged, Clean Lint Mesh Filter, Self Clean Reminder, Out of Balance, Smart Dispense Refill, Unattended Clothes, Delayed Cycle Start, Software Updates

Total: **~20 entities**

### Toaster Oven
- **Sensors**: Cook status, Firmware version, Signal strength
- **Selects**: Cooking mode (Bake, Air Fry, Toast, Bagel, Broil, Warm, Pizza, Cookies, Reheat, Custom), Cook option, Numeric option (slices / size)
- **Numbers**: Cavity temperature, Cook time
- **Buttons**: Start Cooking, Stop Cooking, Firmware Update
- **Switches**: Control Lock

Total: **~15 entities**

### Refrigerator (GE Profile 4-door French door with Door-in-Door, e.g. PVD28)
Built from what a PVD28 reports in upstream [#75](https://github.com/geappliances/geappliances-smarthq-integration/pull/75), [#76](https://github.com/geappliances/geappliances-smarthq-integration/issues/76) and [#77](https://github.com/geappliances/geappliances-smarthq-integration/pull/77):
- **Binary Sensors**: one door sensor per door (Fresh Food Left Door, Fresh Food Right Door, Door-in-Door, Convertible Drawer, Freezer Door) and one Door sensor that is on while any door is open
- **Alerts**: Freezer Door Open, Freezer Door Alarm, Fresh Food Left/Right Door Alarm, Door-in-Door Alarm, Convertible Drawer Door Alarm, Fresh Food Ice Maker Full. GE never sends a "cleared" message for the door alarms, so each one now turns off when its door is reported closed.
- **Binary Sensors**: Ice Bucket Full
- **Sensors**: water meter in gallons (device class water, so it can be added to the Energy dashboard's water section); Water Filter Status (Good, Expiring Soon, Expired, Bypass, Leak or Error) next to Water Filter Remaining; Convertible Drawer Setpoint (the active mode's temperature, with the mode in its `mode` attribute); Signal Strength
- **Selects**: Convertible Drawer Mode (Meat, Beverages, Snacks, Wine: the names the refrigerator gives its modes), Fresh Food and Freezer setpoints, temperature units. Each drawer mode's temperature is fixed, so the modes get no setpoint selects of their own.
- **Switches**: whatever the model publishes: turbo cool / turbo freeze, ice maker power, Sabbath, control lock, lights

> **Water meter upgrade note:** the water meter used to have no unit. Home Assistant may raise a repair about the unit changing on its statistics; choose to delete the old statistics, which were unitless counts of fluid ounces.

### Dishwasher (e.g. GE Profile PDT755)
Each entity appears when the model publishes the service behind it.
- **Selects**: Cycle (the cycles the dishwasher accepts remotely, under the names the dishwasher publishes: AutoSense, 1 Hour Wash, Cascade Platinum Plus, ...; shows the cycle set on the machine), Custom Cycle
- **Buttons**: Start Cycle, Stop Cycle, Pause Cycle (when the dishwasher accepts remote start)
- **Sensors**: Run status, Cycle indication, Time remaining, Time elapsed, **Cycle End** (a timestamp: "in 25 minutes"), Delay Remaining and Delay Ends for a delayed start, Pods Remaining, rinse aid status, Signal Strength. Cycle End is unknown while the dishwasher is idle, paused or offline: an idle dishwasher still reports the length of the cycle it has selected as its time remaining.
- **Switches**: UltraFresh Fan, Sound, Sabbath, control lock
- **Binary Sensors**: **Running** is on while a cycle is under way (paused included) and off while the dishwasher is idle or waiting for a delayed start. Cycle Complete and Alert: Paused Cycle exist before the first cycle. Paused Cycle turns off once the dishwasher reports it is idle. Ready to Start and Remote Start show whether a cycle can be started from Home Assistant (Remote Start pressed on the dishwasher, door closed).
- **Cycle options**: Wash Zone, Wash Temp and Heated Dry selects and Bottle Jets, Steam and Silverware Jets switches show the options of the cycle set on the dishwasher, for the options the model reports. Changing one sends that cycle again with its options. Each offers only what the current cycle takes, and is unavailable while the cycle takes no such option (Rinse has no heated dry). The command cannot carry a delayed start, so options can't be changed from Home Assistant while the dishwasher counts one down. GE does not document this command; if the dishwasher refuses a change, Home Assistant shows its answer. Please report it in an issue.

### Range / Oven (e.g. GE Profile PHS930YPFS)
The v2 API exposes little for most ranges (see [Current Limitations](#current-limitations)): typically Sabbath, control lock, temperature units, volume and the notification rules. When GE publishes cooking services for a model, the cook mode, cook temperature, cook time and Start Cooking entities appear by themselves.
- **Notification rules** are named for what they are: "Is On Notification", "Preheat Complete Notification", "Cooktop On Notification". They choose which SmartHQ notifications are sent; they do not turn anything on.
- **Alerts**: the cooktop-on alert is never cleared by GE; it now turns off when the range reports its cooktop off (only on models that report a cooktop status). A finished preheat arrives as the alert `endofcycle.preheat` (sensor "Alert: Preheat Complete"); use the [Alert event](#alert-events) with that event type to react to every preheat, timer or cooktop alert.
- The temperature limits a range publishes (oven 170–550 °F, air fry 300–500 °F) are configuration, not readings, so they get no sensors.

### When an appliance goes offline
An appliance that drops off Wi-Fi shows as unavailable and refuses commands. The integration checks each appliance's connection every 10 minutes; when one comes back online it reads that appliance's state again, so its entities return without a restart. Reloading the integration picks the change up at once.

An appliance that is set up again in the SmartHQ app gets a new device ID, so Home Assistant creates a new device for it, with new entity IDs, and the old device stops updating. Delete the old device from its device page (⋮ → **Delete**); a device SmartHQ still reports cannot be deleted. If automations or dashboards used the old entity IDs, rename the new entities to match once the old ones are gone.

> **Upgrading:** a few entities are no longer created and show as "no longer provided" until you delete them: the range's two always-unavailable temperature-limit sensors, "Mode" sensors that repeated a select (such as the range's alert tone), and the convertible drawer's per-mode setpoint selects. The drawer mode's options changed from "Mode3".."Mode6" to Meat, Beverages, Snacks and Wine, and dishwasher cycles from "1", "Platinumplus" and "Cleaning" to "1 Hour Wash", "Cascade Platinum Plus" and "Dishwasher Cleaning": update automations that select them.

### Over-the-range Microwave (e.g. GE Profile PVM9005)
Most retailer listings for the PVM9005 say it is not Wi-Fi connected. If it does appear, it gets the common entities (alerts, Alert event) plus whatever services it publishes; a vent fan or cooktop light published as a mode service appears as a select. Run `smarthq.diagnose` to see what it publishes.

> **Note**: The list above reflects devices verified during development. Any other SmartHQ appliance with supported service types will also generate entities automatically.

---

## Features

### Automatic Entity Discovery
Entities are created at startup by inspecting each device's **Services** list from the SmartHQ Cloud API — no device-specific code required. When a new appliance is commissioned to your SmartHQ account, simply restart Home Assistant to pick it up.

### Real-time Updates
- WebSocket connection for instant device state changes
- Automatic reconnection on connection loss, retrying with a growing delay (up to 60 seconds) for as long as it takes
- After reconnecting, every appliance is read again, so changes made while the connection was down (a door closed, a cycle finished) are not missed
- A persistent notification after 3 failed attempts in a row, dismissed once the connection is back
- Snapshot-based state management per service ID

### Notification / Alert Toggles
Each device exposes a set of **notification settings** via the REST Settings API. These are surfaced as **switch entities** in the HA **Configuration** section, letting you enable or disable individual alerts (e.g. "Cycle Complete Notification", "Door Alert") directly from Home Assistant. Their names end in "Notification" unless the title already says alert or notification, so a rule such as "Is On" is not mistaken for a power switch.

### Alert Events
Each appliance gets one **Alert** event entity (for example `event.dishwasher_alert`). It fires every time the appliance sends an alert: a cycle ends, a door is held open, the oven is preheated. The "Alert: …" binary sensors latch on the first alert and many are never cleared by GE; the event fires on each one, so it is the reliable trigger for automations.

The event type is the alert code without `cloud.smarthq.alert.`: `endofcycle`, `pausedcycle`, `door.alarm.freezer`, `cooktop.on`. A code not seen before is learned when it first arrives. An alert the cloud resends after a reconnect does not fire twice.

```yaml
automation:
  - alias: Dishwasher finished
    triggers:
      - trigger: state
        entity_id: event.dishwasher_alert
    conditions:
      - condition: state
        entity_id: event.dishwasher_alert
        attribute: event_type
        state: endofcycle
    actions:
      - action: notify.notify
        data:
          message: The dishwasher is done.
```

The `smarthq_alert` event on the Home Assistant event bus is still sent too, including `active: false` when an alert ends (also when it is ended by a door closing).

### Automation Blueprints
Ready-made automations live in [`blueprints/automation/smarthq`](https://github.com/flkns/geappliances-smarthq-integration/tree/main/blueprints/automation/smarthq). Import one with its button, or paste its link under **Settings** → **Automations & scenes** → **Blueprints** → **Import blueprint**. Then create an automation from it and choose what it does, such as send a notification.

| Blueprint | Runs when | Import |
|---|---|---|
| Appliance alert | an appliance sends an alert you choose: `endofcycle` (dishwasher finished), `endofcycle.preheat` (oven preheated), `door.alarm.freezer`, ... | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fflkns%2Fgeappliances-smarthq-integration%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsmarthq%2Fappliance_alert.yaml) |
| Door left open | a door stays open longer than you choose (5 minutes by default) | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fflkns%2Fgeappliances-smarthq-integration%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsmarthq%2Fdoor_left_open.yaml) |
| Water filter | Water Filter Status changes to Expiring Soon, Expired or Leak | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fflkns%2Fgeappliances-smarthq-integration%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsmarthq%2Fwater_filter.yaml) |
| Start the dishwasher later | at a time you choose (01:00 by default) it presses Start Cycle if the dishwasher is Ready to Start, or runs other actions if not. Load it, set the cycle and press Remote Start first | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fflkns%2Fgeappliances-smarthq-integration%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsmarthq%2Fdishwasher_start_later.yaml) |
| Appliance offline | an appliance's Connection sensor stays off (15 minutes by default) | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fflkns%2Fgeappliances-smarthq-integration%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsmarthq%2Fappliance_offline.yaml) |

### Energy Dashboard
The refrigerator's and dishwasher's **Energy Meter** sensors count total energy, so they can be added under **Settings** → **Dashboards** → **Energy** → *Individual devices* to track each appliance's use.

### Connection
Each appliance has a **Connection** binary sensor (diagnostic) that is off while SmartHQ reports the appliance offline. Its other entities keep their last values then.

### Firmware and reported values
An appliance's firmware version (from its firmware service, not the Wi-Fi module's) shows on its device page. Each part that reports a version, the appliance and its Wi-Fi module, also has a **Firmware** / **Wi-Fi Firmware** update entity, so firmware GE offers shows under **Settings** → **Updates**. Install it in the SmartHQ app: the integration does not send firmware commands. Values an appliance may never report, such as a dishwasher timer's elapsed time, get an entity only once the appliance reports them, so they don't sit unavailable.

### Entity Platforms
| Platform | Purpose |
|---|---|
| **sensor** | Status, temperatures, timers, energy, signal strength |
| **binary_sensor** | Door open (one per door on multi-door refrigerators), filter status, problem alerts |
| **event** | One Alert event per appliance, fired on every alert |
| **switch** | On/off toggles (lock, light, smoke) + notification alert toggles |
| **select** | Cooking/laundry modes, brew settings, temperature units |
| **number** | Adjustable setpoints (temperature, timer, smoke level) |
| **button** | Action commands (Start, Stop) |
| **climate** | HVAC-style temperature control |
| **water_heater** | Water heater control |
| **light** | Cavity light with brightness |
| **text** | Free-text input fields |
| **update** | Firmware of each appliance and its Wi-Fi module, read-only |

---

## Debugging

### Download Diagnostics
**Settings** → **Devices & services** → **SmartHQ** → ⋮ → **Download diagnostics** saves a JSON file covering every appliance; the same menu on a device page saves one appliance. For each appliance it lists every service the v2 API publishes (type, domain, service device type, supported commands, config and current state) with the entities created from it, then `services_without_entities`: the services the integration does not turn into entities yet. Attach the file when you ask for support for a feature.

Each appliance also has a `calculated_metrics` entry: what GE's calculated-metrics endpoint returns for it. Nothing uses it yet; if it holds power data, the integration can add power sensors.

Serial numbers, MAC and e-mail addresses, tokens and long IDs are replaced with `**REDACTED**`, and the OAuth tokens are left out. Read the file before you share it.

### Debug Services
- `smarthq.diagnose`: Dump all services and state for a specific device as a persistent notification, with each service's device type and the entities made from it. Call it without `device_id` to list your devices; add `domain_contains` (for example `door`, `cooking` or `dishwasher`) to also list those services' config and supported commands. This shows exactly what your model publishes through the v2 API.
- `smarthq.dump`: Dump full cached device data to HA logs
- `smarthq.alert_snapshot`: Show service state snapshots as persistent notifications

### Logging
Enable debug logging in `configuration.yaml`:
```yaml
logger:
  default: info
  logs:
    custom_components.smarthq: debug
```

---

## Brand Icon/Logo
- Official SmartHQ icons can be submitted to Home Assistant **brands** repository
- See `BRANDS-PR/` folder for required assets:
  - `custom_integrations/smarthq/icon.png` (256×256, transparent background)
  - `custom_integrations/smarthq/logo.png` (512×512, transparent background)
- Until merged, the UI shows the default integration icon

---

## Troubleshooting

### "OAuth2.0 Error" / "User session expired. Please start over"
This error usually comes from the SmartHQ (GE) OAuth server, not from Home Assistant. Check the following in order:
1. **Use a unique app Machine name.** Do **not** name your app `homeassistant` on the [SmartHQ Developer Portal](https://developer.smarthq.com). A duplicate/reserved name causes this exact error. Delete the app and recreate it with a unique name (e.g., `homeassistant_yourname`), then create new Application Credentials in HA with a unique name too.
2. **Verify the Callback URL** in the Developer Portal is exactly `https://my.home-assistant.io/redirect/oauth` (note the trailing `/oauth`).
3. **Complete the login quickly.** The GE OAuth session has a short timeout — click the login link immediately and finish without leaving the tab open.
4. If the GE page still says `User session expired`, clear cookies for `accounts.brillion.geappliances.com` (or use a private/incognito window) and click the link again to start a fresh session.
5. Confirm you can sign in directly at [accounts.brillion.geappliances.com](https://accounts.brillion.geappliances.com/) with the same account.

### "Failed to authenticate"
- Verify your Client ID and Client Secret are correct in Application Credentials
- Ensure the Callback URL in SmartHQ Developer Portal is exactly: `https://my.home-assistant.io/redirect/oauth`
- Try removing and re-adding the Application Credentials

### Entities not appearing
- Check that your devices are online in the SmartHQ mobile app
- Restart Home Assistant after installation
- Check logs for any error messages (**Settings** → **System** → **Logs**)
- Use `smarthq.diagnose` service to inspect what services are detected for a device
- **Download diagnostics** lists the services that have no entity under `services_without_entities`

### WebSocket disconnections
- The integration keeps reconnecting on its own, waiting up to 60 seconds between attempts, and reads every appliance again once it is back
- After 3 failed attempts in a row a persistent notification says so; it goes away when the connection recovers
- Check your internet connection and SmartHQ service status if reconnection fails

---

## Architecture

For detailed architecture and sequence diagrams, see:
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) — Service-based entity discovery, data flow
- [SEQUENCE_DIAGRAMS.md](docs/SEQUENCE_DIAGRAMS.md) — Auth flow, appliance control, real-time updates

**Quick Overview:**
- **Authentication**: OAuth2 authorization code flow with automatic token refresh
- **Boot**: REST API queries all devices + services → entities created automatically
- **Control**: WS commands for service-based entities; REST API for settings toggles
- **Updates**: WebSocket push for real-time state sync (services); 30s polling for settings

---

## Contributing

Contributions are welcome! Because entity creation is fully service-driven, adding support for a new appliance type typically only requires:
1. Identifying the new service types from the SmartHQ Developer Portal
2. Adding the service type constants to `service_registry.py`
3. Adding the entity creation logic to the relevant platform file

A **Download diagnostics** file from someone who owns the appliance shows its services and which of them have no entity yet.

Run the tests with Home Assistant, pytest and pytest-asyncio installed:

```bash
pytest custom_components/smarthq/tests -p asyncio --asyncio-mode=auto
```

---

## Credits
Based on the SmartHQ Cloud API for GE Appliances connected devices.
