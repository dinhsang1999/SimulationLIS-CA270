# CA270 LIS Connection Checker - User Guide

## Table of Contents
1. [Introduction](#introduction)
2. [Installation](#installation)
3. [Quick Start](#quick-start)
4. [Understanding Connection Modes](#understanding-connection-modes)
5. [Using the GUI](#using-the-gui)
6. [Using the CLI](#using-the-cli)
7. [Troubleshooting](#troubleshooting)
8. [ASTM Protocol Guide](#astm-protocol-guide)

## Introduction

The CA270 LIS Connection Checker is a professional tool designed to test and monitor communication between your computer and the CA270 clinical chemistry analyzer using the ASTM E1394 protocol.

### Key Features
- **Dual Mode Support**: One-side (manual) and Two-side (automatic) communication
- **Real-time Monitoring**: See all messages as they are sent and received
- **Protocol Compliance**: Full ASTM E1394 implementation
- **Easy to Use**: Intuitive graphical interface
- **Command Line**: Automation support for testing

## Installation

### Prerequisites
- Windows operating system
- Python 3.7 or higher
- Serial port (COM port) connection to CA270

### Step-by-Step Installation

1. **Install Python** (if not already installed)
   - Download from https://www.python.org/downloads/
   - During installation, check "Add Python to PATH"

2. **Install Dependencies**
   - Open Command Prompt
   - Navigate to the application folder:
     ```
     cd d:\read2side
     ```
   - Install required packages:
     ```
     pip install -r requirements.txt
     ```

3. **Verify Installation**
   - Run the application:
     ```
     python ca270_lis_checker.py
     ```
   - The GUI window should appear

## Quick Start

### Method 1: Using the Batch File
1. Double-click `run_checker.bat`
2. The application window will open

### Method 2: Using Python
1. Open Command Prompt
2. Navigate to the application folder
3. Run: `python ca270_lis_checker.py`

### First Connection

1. **Connect the CA270**
   - Connect the CA270 analyzer to your computer using a serial cable
   - Note the COM port number (e.g., COM1, COM3)

2. **Configure the Application**
   - Select the correct COM port from the dropdown
   - Set the baud rate (default: 9600)
   - Choose connection mode:
     - **One Side**: For manual testing
     - **Two Side**: For automatic responses

3. **Connect**
   - Click the "Connect" button
   - Status should change to "Connected" (green)

4. **Test Communication**
   - Click "Send ENQ" to initiate communication
   - Watch the log for responses from the analyzer

## Understanding Connection Modes

### One Side Mode (Manual)

**When to Use:**
- Testing and debugging
- Learning the ASTM protocol
- Manual control needed

**How it Works:**
1. You manually send each control character
2. You decide when to respond to messages
3. Full control over the communication flow

**Example Flow:**
```
You → ENQ → Analyzer
Analyzer → ACK → You
You → Message → Analyzer
Analyzer → ACK → You
You → EOT → Analyzer
```

### Two Side Mode (Automatic)

**When to Use:**
- Production environment
- Automated testing
- Continuous monitoring

**How it Works:**
1. Application automatically responds to ENQ with ACK
2. Application automatically sends ACK after receiving messages
3. Minimal manual intervention required

**Example Flow:**
```
Analyzer → ENQ → Application
Application → ACK (auto) → Analyzer
Analyzer → Message → Application
Application → ACK (auto) → Analyzer
Analyzer → EOT → Application
```

## Using the GUI

### Main Window Components

#### 1. Connection Settings Panel
- **COM Port**: Select the serial port connected to CA270
- **Refresh Button**: Update the list of available ports
- **Baud Rate**: Communication speed (default: 9600)
- **Connection Mode**: Choose One Side or Two Side

#### 2. Control Buttons
- **Connect/Disconnect**: Toggle connection state
- **Send ENQ**: Send Enquiry (start communication)
- **Send ACK**: Send Acknowledgment
- **Send NAK**: Send Negative Acknowledgment (request retransmission)
- **Send EOT**: Send End of Transmission
- **Test Query**: Send a test ASTM query message
- **Clear Log**: Clear the communication log

#### 3. Status Panel
- **Status Indicator**: Shows connection state
  - Red "Disconnected": Not connected
  - Green "Connected": Active connection
- **Mode Display**: Shows current connection mode

#### 4. Communication Log
- **Color Coding**:
  - Blue: Messages you sent
  - Green: Messages received from analyzer
  - Purple: Control characters
  - Red: Errors
  - Black: Information messages
- **Timestamps**: Each message shows exact time
- **Auto-scroll**: Automatically scrolls to show latest messages

### Common Tasks

#### Task 1: Basic Connection Test
1. Select COM port
2. Click "Connect"
3. Click "Send ENQ"
4. Wait for ACK response
5. Click "Send EOT" to end

#### Task 2: Receiving Data from Analyzer
1. Set mode to "Two Side"
2. Click "Connect"
3. Wait for analyzer to send ENQ
4. Application will automatically respond
5. Watch log for incoming data

#### Task 3: Sending Test Query
1. Connect to analyzer
2. Click "Send ENQ"
3. Wait for ACK
4. Click "Test Query"
5. Wait for response
6. Click "Send EOT"

## Using the CLI

The command-line interface is useful for automation and scripting.

### List Available Ports
```bash
python ca270_cli.py list
```

### Test Connection
```bash
python ca270_cli.py test COM1 -b 9600 -m two-side -d 60
```

Parameters:
- `COM1`: Port name
- `-b 9600`: Baud rate
- `-m two-side`: Connection mode
- `-d 60`: Duration in seconds

### Send Test Message
```bash
python ca270_cli.py send COM1 "H|\^&|||TestHost|||||||||20250101120000"
```

## Troubleshooting

### Problem: "No COM ports found"
**Solutions:**
- Check cable connection
- Verify CA270 is powered on
- Check Device Manager for COM port
- Try clicking "Refresh" button

### Problem: "Failed to connect to serial port"
**Solutions:**
- Close other applications using the COM port
- Verify correct COM port selected
- Check cable is properly connected
- Try different USB port (if using USB-to-Serial adapter)

### Problem: "No response from analyzer"
**Solutions:**
- Verify analyzer is in host communication mode
- Check analyzer configuration settings
- Try different baud rate
- Verify cable is not damaged
- Check analyzer manual for communication setup

### Problem: "Garbled messages"
**Solutions:**
- Check baud rate matches analyzer setting
- Verify cable quality
- Check for electromagnetic interference
- Try shorter cable

### Problem: "Connection drops frequently"
**Solutions:**
- Check cable connections
- Verify power supply to analyzer
- Check for loose connectors
- Try different cable

## ASTM Protocol Guide

### Message Structure

Every ASTM message follows this format:
```
<STX><Frame#><Message><CR><ETX><Checksum><CR><LF>
```

**Components:**
- `<STX>`: Start of Text (0x02)
- `<Frame#>`: Frame number (1-7, then repeats)
- `<Message>`: Actual data
- `<CR>`: Carriage Return (0x0D)
- `<ETX>`: End of Text (0x03)
- `<Checksum>`: 2-digit hex checksum
- `<CR><LF>`: Line ending

### Control Characters

| Character | Hex  | Purpose |
|-----------|------|---------|
| ENQ | 0x05 | Request to send data |
| ACK | 0x06 | Positive acknowledgment |
| NAK | 0x15 | Request retransmission |
| EOT | 0x04 | End transmission |
| STX | 0x02 | Start message frame |
| ETX | 0x03 | End message frame |
| ETB | 0x17 | More frames follow |

### Communication Sequence

#### Sender Initiates
```
Sender:   ENQ →
Receiver: ← ACK
Sender:   <STX>1H|...<CR><ETX>CS<CR><LF> →
Receiver: ← ACK
Sender:   <STX>2P|...<CR><ETX>CS<CR><LF> →
Receiver: ← ACK
Sender:   EOT →
```

#### Receiver Requests Retransmission
```
Sender:   <STX>1H|...<CR><ETX>CS<CR><LF> →
Receiver: ← NAK
Sender:   <STX>1H|...<CR><ETX>CS<CR><LF> → (resend)
Receiver: ← ACK
```

### Record Types

CA270 uses these ASTM record types:

| Type | Description | Example |
|------|-------------|---------|
| H | Header | `H|\^&|||CA270\|\|\|\|\|\|\|\|\|20250101120000` |
| P | Patient | `P\|1\|PID123\|\|\|Smith^John\|\|19800101\|M` |
| O | Order | `O\|1\|SID123\|\|^^^GLU\|\|20250101120000` |
| R | Result | `R\|1\|^^^GLU\|95\|mg/dL\|\|\|F` |
| L | Terminator | `L\|1\|N` |

### Field Delimiters

- `|` : Field delimiter
- `^` : Component delimiter
- `&` : Repeat delimiter
- `\` : Escape character

## Advanced Features

### Custom Configuration

Edit `config.json` to customize:
- Default COM port
- Default baud rate
- Window size
- Log settings

### Logging

The application creates detailed logs in `ca270_lis_checker.log`:
- All sent and received messages
- Timestamps
- Error messages
- Connection events

### Automation

Use the CLI for automated testing:

**Example: Continuous Monitoring Script**
```batch
@echo off
:loop
python ca270_cli.py test COM1 -m two-side -d 300
timeout /t 10
goto loop
```

## Best Practices

1. **Always test in One Side mode first** to understand the communication flow
2. **Use Two Side mode for production** to ensure reliable communication
3. **Monitor the log regularly** for errors or unusual patterns
4. **Keep logs for troubleshooting** - they contain valuable diagnostic information
5. **Document your CA270 settings** - baud rate, communication mode, etc.
6. **Test after any changes** to analyzer or computer configuration

## Support and Resources

### Documentation
- `README.md` - Technical overview
- `USER_GUIDE.md` - This document
- CA270 Host Interface Specification (SP-E7229-0B.pdf)

### Log Files
- `ca270_lis_checker.log` - Application log
- Check this first when troubleshooting

### Configuration
- `config.json` - Application settings
- Modify to change defaults

## Appendix: CA270 Configuration

### Typical CA270 Settings
- **Baud Rate**: 9600
- **Data Bits**: 8
- **Parity**: None
- **Stop Bits**: 1
- **Flow Control**: None
- **Protocol**: ASTM E1394

### Accessing CA270 Communication Settings
1. Press Menu on CA270
2. Navigate to System Settings
3. Select Communication
4. Verify settings match application

### Cable Requirements
- **Type**: RS-232 serial cable or USB-to-Serial adapter
- **Wiring**: Straight-through (not null-modem)
- **Length**: Maximum 15 meters (50 feet) recommended

## Glossary

- **ASTM**: American Society for Testing and Materials
- **LIS**: Laboratory Information System
- **ENQ**: Enquiry - request to send
- **ACK**: Acknowledge - positive response
- **NAK**: Negative Acknowledge - request retransmission
- **EOT**: End of Transmission
- **Baud Rate**: Communication speed in bits per second
- **COM Port**: Serial communication port
- **Frame**: Single message unit in ASTM protocol
- **Checksum**: Error detection code

## Version Information

**Application Version**: 1.0.0
**ASTM Protocol**: E1394
**Supported Analyzers**: CA270
**Last Updated**: 2025-12-30
