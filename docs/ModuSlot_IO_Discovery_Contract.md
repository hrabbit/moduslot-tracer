# ModuSlot I/O Discovery & Message Bus Contract (v1.0.0)

**Document Version**: `1.0.0`  
**Core Registry**: `IoDiscoveryRegistry` (`src/moduslot/core/io_discovery.py`, exposed as `self.context.io_registry`)  
**Transport**: `MqttService` (`self.context.mqtt_service`) + `EventBus` (`self.context.event_bus`)

ModuSlot uses a **zero-knowledge microkernel architecture**. Consumer modules (such as race control, lap timing, telemetry dashboards, or simulators) **never import hardware modules directly** and **never need to know which hardware bridge provides an input or output**. Likewise, hardware providers (such as `scalextric_arc_pro`, `esp32_relay`, `carrera_digital`, `iosimulator`, or third-party plugins) never import consumer modules.

All cross-module I/O discovery, sensor events, and actuator commands flow through **`IoDiscoveryRegistry`**, **`MqttService`**, and **`EventBus`**.

---

## 1. Architecture & Roles

| Role | Responsibility | Key APIs |
| :--- | :--- | :--- |
| **I/O Provider** (Hardware / Virtual / Simulator) | Advertises its online devices and endpoints, publishes input trigger events, and executes inbound output commands. | `publish_device_manifest()`, `clear_device_manifest()`, `publish_input_event()`, `mqtt_service.subscribe("moduslot/io/command/<module_id>/#")` |
| **I/O Consumer** (Race, Telemetry, Track Designer, Display) | Discovers online devices/endpoints, binds logical track roles (`io_nodes`) to `endpoint_key`s, reacts to live input events, and dispatches output commands. | `list_devices()`, `list_endpoints()`, `io_event_received`, `devices_changed`, `send_output_command()` |
| **Bus & Lifecycle Coordinator** (`EventBus` + `MqttService`) | Manages embedded/external MQTT broker state and delivers thread-safe Qt signals across modules. | `EventBus.mqtt_status_changed`, `mqtt_service.is_connected`, `mqtt_service.publish(..., retain=...)` |

---

## 2. Data Models (`src/moduslot/core/io_discovery.py`)

### 2.1 `IoEndpoint`

Describes a single logical input (sensor) or output (actuator/control/display) exposed by a device:

```python
@dataclass
class IoEndpoint:
    endpoint_id: str
    label: str
    direction: Literal["input", "output"]
    kind: str
    commands: list[str] = field(default_factory=list)
```

| Field | Type | Description |
| :--- | :--- | :--- |
| `endpoint_id` | `str` | Unique identifier within the device (e.g., `"optical_lane_1"`, `"sf_gate"`, `"start_gantry"`, `"track_power"`). |
| `label` | `str` | Human-readable label shown in `track_designer` and `iosimulator` (e.g., `"Start/Finish Sensor 1"`). |
| `direction` | `"input" \| "output"` | `"input"` for sensors/triggers; `"output"` for lights, relays, controls, and displays. |
| `kind` | `str` | Standardized capability category (see Section 3). |
| `commands` | `list[str]` | Supported command names for `"output"` endpoints (empty `[]` for `"input"` endpoints). |

### 2.2 `IoDeviceManifest`

Describes a single physical or virtual device owned by a module:

```python
@dataclass
class IoDeviceManifest:
    module_id: str
    device_id: str
    device_name: str
    hardware_type: str
    online: bool = True
    endpoints: list[IoEndpoint] = field(default_factory=list)
```

| Field | Type | Description |
| :--- | :--- | :--- |
| `module_id` | `str` | Owning module ID from `module.json` (e.g., `"esp32_relay"`, `"scalextric_arc_pro"`, `"carrera_digital"`). |
| `device_id` | `str` | Unique device ID within that module (e.g., `"esp32_01"`, `"arcpro_virtual_a1b2"`). |
| `device_name` | `str` | User-facing device name (e.g., `"Main Straight ESP32"`). |
| `hardware_type` | `str` | Hardware/driver family identifier. |
| `online` | `bool` | `True` when the device is enabled and active; `False` when offline. |
| `endpoints` | `list[IoEndpoint]` | List of all `input` and `output` endpoints exposed by this device. |

### 2.3 Canonical Endpoint Key (`endpoint_key`)

Every endpoint across the system is uniquely addressed by a 3-part key:

```python
endpoint_key(module_id, device_id, endpoint_id) -> f"{module_id}/{device_id}/{endpoint_id}"
```

Consumer modules store and match this string (for example, `"esp32_relay/esp32_01/sector_1"`) without parsing or assuming anything about the provider's internal implementation.

---

## 3. Standardized `kind` Taxonomy & Payloads

### 3.1 Input Endpoints (`direction == "input"`)

| `kind` | Purpose | Standard Event Payload Keys |
| :--- | :--- | :--- |
| `"trigger"` | Optical/IR/reed/digital crossing sensors (lap gates, sector gates, pit entry/exit, speed traps). | **Lane-based (analog/lane sensors)**: `{"lane": <int>, "timestamp_ms": <int>}`<br>**Address-based (digital sensors)**: `{"address": <int>, "sector": <int>, "timestamp_ms": <int>}`<br>**Simulated events** (from `iosimulator`): also include `"simulated": true, "source": "iosimulator"`. |

* **Lane numbering**: 1-indexed (`1`, `2`, ...) matching physical track slots, or omitted/`"all"` when non-lane-specific.
* **Digital addressing**: `0..7` (where `6` = autonomous car and `7` = pace car on digital systems); `sector` is `1` (Start/Finish) or `2`/`3` (Check Lanes / Sectors).
* **Pit events**: Triggered on pit entry/exit sensor crossings or pit-lane state transitions, including `"lane"` or `"address"` plus `"timestamp_ms"`.

### 3.2 Output Endpoints (`direction == "output"`)

| `kind` | Purpose | Typical `commands` | Standard Command Payload |
| :--- | :--- | :--- | :--- |
| `"lights"` | Start gantries, sector flag LEDs, track status lights. | `["off", "red_1", ..., "red_5", "green", "yellow", "red", "blue", "start", "reset"]` | `{"state": "<command>"}` |
| `"relay"` | Track power cut/restore relays. | `["on", "off"]` | `{"state": "on" \| "off"}` or `{"power": true \| false}` |
| `"race_control"` | Hardware race state controls (start sequence, pause, reset). | `["start", "pause", "reset"]` | `{"state": "<command>"}` or `{"command": "<command>"}` |
| `"car_control"` | Per-car or per-lane speed, brake, fuel, or power-limit parameters. | `["set_speed", "set_brake", "set_fuel", "set_power_limit"]` | `{"command": "<cmd>", "address": <int>, "lane": <int>, "value": <int>}` |
| `"display"` | External scoreboards, position towers, lap counters. | `["set_pos", "set_lap", "clear"]` | `{"command": "set_pos", "address": <int>, "position": <int>}`, `{"command": "set_lap", "value": <int>}`, or `{"command": "clear"}` |

---

## 4. MQTT Topic Contract & Lifecycle Rules

All I/O discovery and bus traffic uses the `moduslot/io/` prefix on `MqttService`:

| Channel | Topic Pattern | Retain | Direction | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Discovery** | `moduslot/io/discovery/<module_id>/<device_id>` | `true` | Provider -> Registry | JSON-serialized `IoDeviceManifest`. Cleared by publishing `""` with `retain=True` on disable, removal, or module `teardown()`. |
| **Input Events** | `moduslot/io/event/<module_id>/<device_id>/<endpoint_id>` | `false` | Provider -> Registry -> Consumers | JSON event payload emitted when a sensor triggers. |
| **Output Commands** | `moduslot/io/command/<module_id>/<device_id>/<endpoint_id>` | `false` | Consumers -> Provider | JSON command payload dispatched via `send_output_command()`. |

### 4.1 Reactive MQTT Lifecycle (Mandatory for Providers & Consumers)

`MqttService` may not be connected when a module's `initialize()` runs. Every module using `MqttService` or `IoDiscoveryRegistry` **must** follow this lifecycle:

1. Declare `"service_dependencies": ["mqtt"]` in `module.json`.
2. Subscribe to `self.context.event_bus.mqtt_status_changed` in `initialize()`:
   * States emitted: `"connecting"`, `"connected"`, `"disconnected"`, `"error"`.
   * Also check `self.context.mqtt_service.is_connected` in `initialize()` in case MQTT is already connected when the module loads.
3. **Never call `mqtt_service.publish(...)` or `publish_device_manifest(...)` while `mqtt_service.is_connected` is `False`**.
4. On `"disconnected"` or `"error"`, halt hardware polling/publishing cleanly without attempting to publish offline payloads.
5. On `teardown()` / `deactivate()`, disconnect `mqtt_status_changed` safely and clear retained manifests **only** if `mqtt_service.is_connected` is `True`.

---

## 5. `IoDiscoveryRegistry` API & Signals Reference

Access the registry from any module via `self.context.io_registry`.

### 5.1 Signals

| Signal | Signature | Description |
| :--- | :--- | :--- |
| `devices_changed` | `()` | Emitted whenever a device manifest is added, updated, marked offline, or cleared. |
| `io_event_received` | `(endpoint_key: str, payload: dict)` | Emitted whenever an input event arrives on `moduslot/io/event/<module_id>/<device_id>/<endpoint_id>`. |

### 5.2 Consumer Methods

| Method | Signature | Description |
| :--- | :--- | :--- |
| `list_devices` | `(online_only: bool = True) -> list[IoDeviceManifest]` | Returns all discovered `IoDeviceManifest` objects (filtered to `online=True` by default). |
| `list_endpoints` | `(direction: Optional[str] = None) -> list[tuple[IoDeviceManifest, IoEndpoint, str]]` | Returns `(manifest, endpoint, endpoint_key)` tuples, optionally filtered to `"input"` or `"output"`. |
| `send_output_command` | `(mqtt_service, key: str, payload: dict) -> bool` | Publishes `payload` to `moduslot/io/command/<key>` (guards `mqtt_service.is_connected`; returns `True` if published). |

### 5.3 Provider Methods

| Method | Signature | Description |
| :--- | :--- | :--- |
| `publish_device_manifest` | `(mqtt_service, manifest: IoDeviceManifest) -> None` | Publishes retained `IoDeviceManifest` to `moduslot/io/discovery/<module_id>/<device_id>` (guards `mqtt_service.is_connected`). |
| `clear_device_manifest` | `(mqtt_service, module_id: str, device_id: str) -> None` | Clears retained discovery topic (`payload=""`, `retain=True`) when a device is disabled, removed, or torn down. |
| `publish_input_event` | `(mqtt_service, module_id: str, device_id: str, endpoint_id: str, payload: dict) -> None` | Publishes a non-retained sensor event to `moduslot/io/event/<module_id>/<device_id>/<endpoint_id>`. |

---

## 6. Track Layout Bindings (`io_nodes`)

In saved Track Designer layouts (`~/.moduslot/documents/tracks/*.json`), users bind physical track positions to discovered endpoints in the optional top-level **`io_nodes`** array (see `ModuSlot_Track_Designer_File_Specification.md` Section 3.5):

```json
"io_nodes": [
  {
    "node_id": "io_1",
    "label": "Start/Finish Gate",
    "direction": "input",
    "role": "lap_gate",
    "instance_id": "PB_1",
    "lane": "0",
    "offset_mm": 175.0,
    "bound_endpoint": "scalextric_arc_pro/arcpro_359bf834/optical_lane_1"
  },
  {
    "node_id": "io_2",
    "label": "Main Gantry",
    "direction": "output",
    "role": "start_lights",
    "instance_id": "PB_1",
    "lane": "all",
    "offset_mm": 175.0,
    "bound_endpoint": "esp32_relay/esp32_01/start_gantry"
  }
]
```

### Supported `role` Values

* **Inputs (`direction == "input"`)**: `lap_gate`, `sector_gate`, `pit_entry`, `pit_exit`, `speed_trap`
* **Outputs (`direction == "output"`)**: `start_lights`, `flag_indicator`, `power_relay`, `race_control`, `car_control`, `position_tower`

Consumer modules should:
1. Read `track_data.get("io_nodes", [])` to discover which logical roles are configured on the active track and which `bound_endpoint` keys they map to.
2. Check `io_registry.list_endpoints()` to verify which `bound_endpoint`s are currently online and inspect their `kind` and `commands`.
3. Fall back gracefully if `bound_endpoint` is `null`/empty (unbound virtual node) or currently offline.

---

## 7. Integration Examples

### 7.1 Consumer Module Pattern (e.g., Race, Telemetry, or Display Module)

```python
from typing import Any


class TrackIoConsumer:
    def __init__(self, context: Any) -> None:
        self.context = context
        self._role_to_endpoints: dict[str, list[str]] = {}
        self._endpoint_to_node: dict[str, dict] = {}

    def initialize(self) -> None:
        io_registry = self.context.io_registry
        io_registry.devices_changed.connect(self._on_devices_changed)
        io_registry.io_event_received.connect(self._on_io_event)

    def load_track_io(self, track_data: dict) -> None:
        self._role_to_endpoints.clear()
        self._endpoint_to_node.clear()
        for node in track_data.get("io_nodes", []):
            endpoint_key = node.get("bound_endpoint")
            role = node.get("role")
            if endpoint_key and role:
                self._role_to_endpoints.setdefault(role, []).append(endpoint_key)
                self._endpoint_to_node[endpoint_key] = node

    def _on_devices_changed(self) -> None:
        online_keys = {key for _, _, key in self.context.io_registry.list_endpoints()}
        # Update UI readiness indicators for bound endpoints

    def _on_io_event(self, endpoint_key: str, payload: dict) -> None:
        node = self._endpoint_to_node.get(endpoint_key)
        if not node:
            return
        role = node["role"]
        timestamp_ms = payload.get("timestamp_ms")
        # Handle either lane-based or address-based sensors uniformly
        lane = payload.get("lane")
        address = payload.get("address")
        if role == "lap_gate":
            self._handle_lap(lane=lane, address=address, timestamp_ms=timestamp_ms)

    def set_start_lights(self, state: str) -> None:
        for key in self._role_to_endpoints.get("start_lights", []):
            self.context.io_registry.send_output_command(
                self.context.mqtt_service,
                key,
                {"state": state},
            )
```

### 7.2 Provider Module Pattern (Hardware Bridge or Simulator)

```python
from moduslot.core.io_discovery import IoDeviceManifest, IoDiscoveryRegistry, IoEndpoint


class ExampleHardwareBridge:
    def __init__(self, context) -> None:
        self.context = context
        self._module_id = "my_hardware"

    def initialize(self) -> None:
        self.context.event_bus.mqtt_status_changed.connect(self._on_mqtt_status_changed)
        if self.context.mqtt_service.is_connected:
            self._publish_manifests()

    def _on_mqtt_status_changed(self, state: str) -> None:
        if state == "connected":
            self._publish_manifests()

    def _publish_manifests(self) -> None:
        manifest = IoDeviceManifest(
            module_id=self._module_id,
            device_id="unit_01",
            device_name="Track Sensor Unit 1",
            hardware_type="custom_serial",
            online=True,
            endpoints=[
                IoEndpoint("sf_lane_1", "Start/Finish Lane 1", "input", "trigger"),
                IoEndpoint("track_power", "Track Power Relay", "output", "relay", ["on", "off"]),
            ],
        )
        self.context.io_registry.publish_device_manifest(self.context.mqtt_service, manifest)
        self.context.mqtt_service.subscribe(
            f"moduslot/io/command/{self._module_id}/#",
            self._on_command,
        )

    def _on_sensor_triggered(self, lane: int, timestamp_ms: int) -> None:
        IoDiscoveryRegistry.publish_input_event(
            self.context.mqtt_service,
            self._module_id,
            "unit_01",
            f"sf_lane_{lane}",
            {"lane": lane, "timestamp_ms": timestamp_ms},
        )

    def _on_command(self, topic: str, payload: dict) -> None:
        # Handle moduslot/io/command/my_hardware/unit_01/track_power
        pass

    def teardown(self) -> None:
        if self.context.mqtt_service.is_connected:
            self.context.io_registry.clear_device_manifest(
                self.context.mqtt_service, self._module_id, "unit_01"
            )
```
