# Furuno CA270 LIS Connection Simulator & Protocol Harness

ASTM E1381/E1394 bidirectional serial communication harness and laboratory analyzer simulator for Furuno CA270 clinical chemistry analyzers. Eliminates hardware dependencies during Laboratory Information System (LIS) development, integration, and verification testing.

![Python](https://img.shields.io/badge/Python-3.8+-blue?style=flat-square&logo=python)
![Protocol](https://img.shields.io/badge/Protocol-ASTM_E1381%2FE1394-FF6B00?style=flat-square)
![Interface](https://img.shields.io/badge/Interface-RS--232%20Serial-green?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-0D9488?style=flat-square)

---

## Architecture & Communication Flow

The harness implements the dual-layer ASTM clinical protocol stack: **ASTM E1381** (Physical & Data Link framing) and **ASTM E1394** (Message records & Clinical semantics).

```mermaid
sequenceDiagram
    autonumber
    participant LIS as LIS Host / Checker
    participant CA270 as CA270 Analyzer / Simulator

    Note over LIS,CA270: 1. Establishment Phase
    CA270->>LIS: <ENQ> (0x05)
    LIS-->>CA270: <ACK> (0x06)

    Note over LIS,CA270: 2. Transfer Phase (Framed Packets)
    CA270->>LIS: <STX>1H|\^&|||CA270^1|||||||P|1<CR><ETX>[CS]<CR><LF>
    LIS-->>CA270: <ACK> (0x06)
    CA270->>LIS: <STX>2P|1||||Doe^John||19800101|M||||||||||||||||<CR><ETX>[CS]<CR><LF>
    LIS-->>CA270: <ACK> (0x06)
    CA270->>LIS: <STX>3O|1|SAMPLE001||^^^GLU\^^^CHOL|R||||||A||||||||||||||O<CR><ETX>[CS]<CR><LF>
    LIS-->>CA270: <ACK> (0x06)
    CA270->>LIS: <STX>4R|1|^^^GLU|5.4|mmol/L||N||F||||20261031120000<CR><ETX>[CS]<CR><LF>
    LIS-->>CA270: <ACK> (0x06)
    CA270->>LIS: <STX>5L|1|N<CR><ETX>[CS]<CR><LF>
    LIS-->>CA270: <ACK> (0x06)

    Note over LIS,CA270: 3. Termination Phase
    CA270->>LIS: <EOT> (0x04)
```

---

## Graphical Interface & Protocol Inspector

<div align="center">
  <img src="docs/images/ca270_ui.png" alt="CA270 Modern GUI Simulator" width="85%" />
  <p><i>Real-time ASTM E1381/E1394 communication monitor, control character inspector, and laboratory test execution engine.</i></p>
</div>

---

## Features

- **Dual-Mode Operation**:
  - **Analyzer Simulator**: Emulates a real Furuno CA270 sending specimen demographics, query requests, and test results.
  - **LIS Host Checker**: Emulates a hospital LIS receiver verifying incoming ASTM frames, validating modulo-256 checksums, and auto-responding.
- **Protocol Fidelity**:
  - Full ASTM E1381 link-layer control (`ENQ`, `ACK`, `NAK`, `EOT`, `STX`, `ETX`, `ETB`).
  - Automated frame numbering (modulo 8) and two-character hexadecimal checksum computation.
- **Multiple Interfaces**:
  - **Modern GUI (`CustomTkinter`)**: Real-time traffic monitoring with color-coded protocol byte inspector.
  - **Lightweight GUI (`Tkinter`)**: Native zero-dependency graphical interface.
  - **CLI Automation (`ca270_cli.py`)**: Scriptable harness for CI pipelines and automated regression tests.

---

## Serial Port Specifications

Standard null-modem serial interface according to the Furuno CA270 Host Interface Specification (SP-E7229-0B):

| Parameter | Default Value | Options |
| --- | --- | --- |
| **Baud Rate** | `9600` | 4800, 9600, 19200 |
| **Data Bits** | `8` | 7, 8 |
| **Parity** | `None` | None, Even, Odd |
| **Stop Bits** | `1` | 1, 2 |
| **Handshake** | `None` | Software ASTM ACK/NAK |

---

## Project Structure

```
.
├── ca270_lis_checker_modern.py   # Modern CustomTkinter LIS test interface
├── ca270_lis_checker.py          # Native Tkinter LIS connection checker
├── ca270_analyzer_simulator.py   # Standalone interactive CA270 device simulator
├── ca270_simulator.py            # Automated scripted batch simulator
├── ca270_cli.py                  # Headless command-line runner for automation
├── ca270_unified_tool.py         # Combined LIS + Simulator dual-instance console
├── config.json                   # Serial port & communication parameters
├── requirements.txt              # Python dependencies (pyserial, customtkinter)
├── USER_GUIDE.md                 # Step-by-step laboratory workflow manual
└── README.md
```

---

## Getting Started

### Prerequisites

- Python 3.8 or higher
- A physical COM port, USB-to-RS232 adapter, or virtual serial pair (e.g. `com0com`, `socat`)

### Installation

```bash
git clone https://github.com/DinhLucent/Simulation-LIS-Analyzer-CA270.git
cd Simulation-LIS-Analyzer-CA270
pip install -r requirements.txt
```

### Quick Start: Virtual Loopback Testing

To test LIS integration on a single machine without physical hardware:

1. Create a virtual COM pair (e.g. `COM1` <-> `COM2` on Windows, or `pty` pair on Linux).
2. Start the CA270 Analyzer Simulator on `COM1`:
   ```bash
   python ca270_analyzer_simulator.py
   ```
3. Launch the Modern LIS Checker on `COM2`:
   ```bash
   python ca270_lis_checker_modern.py
   ```
4. Connect both ports at 9600 baud. Transmit test queries or automated chemistry result batches and inspect the protocol frame exchange.

---

## ASTM Frame Reference

```
<STX> [Frame#] [Record Data] <CR> <ETX> [Checksum] <CR> <LF>
```

- `STX`: Start of Text (`0x02`)
- `Frame#`: Single ASCII digit `1` to `7`, wrapping back to `0`
- `Checksum`: Sum of ASCII values from `Frame#` through `<ETX>` modulo 256, formatted as 2 uppercase hex digits (`00`-`FF`).

---

## License

MIT License. Copyright (c) 2022-present Đinh Hoàng Sáng.

---
Built by [DinhLucent](https://github.com/DinhLucent)
