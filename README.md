# CA270 LIS Connection Checker

A comprehensive Python application for testing and monitoring LIS (Laboratory Information System) connections with CA270 analyzers using the ASTM E1394 protocol.

## Features

### Connection Modes
- **One Side Mode**: Manual control of ASTM communication
- **Two Side Mode**: Automatic acknowledgment of received messages

### Capabilities
- ✅ Serial port connection management
- ✅ ASTM E1394 protocol support
- ✅ Real-time message monitoring
- ✅ Control character transmission (ENQ, ACK, NAK, EOT)
- ✅ Test query generation
- ✅ Automatic checksum calculation
- ✅ Message framing and parsing
- ✅ Comprehensive logging
- ✅ User-friendly GUI interface

## Installation

1. Install Python 3.7 or higher
2. Install required dependencies:
```bash
pip install -r requirements.txt
```

## Usage

### Running the Application
```bash
python ca270_lis_checker.py
```

### Using the GUI

1. **Select COM Port**: Choose the serial port connected to your CA270 analyzer
2. **Set Baud Rate**: Default is 9600 (adjust based on your CA270 configuration)
3. **Choose Connection Mode**:
   - **One Side**: You manually control all responses
   - **Two Side**: Application automatically responds to ENQ with ACK
4. **Click Connect**: Establish connection with the analyzer
5. **Monitor Communication**: View all sent and received messages in the log

### Control Buttons

- **Send ENQ**: Send Enquiry to initiate communication
- **Send ACK**: Send Acknowledgment
- **Send NAK**: Send Negative Acknowledgment
- **Send EOT**: Send End of Transmission
- **Test Query**: Send a test ASTM query message
- **Clear Log**: Clear the communication log

## ASTM E1394 Protocol

The application implements the ASTM E1394 standard for clinical laboratory data exchange:

### Control Characters
- `ENQ (0x05)`: Enquiry - Request to send data
- `ACK (0x06)`: Acknowledge - Positive response
- `NAK (0x15)`: Negative Acknowledge - Request retransmission
- `EOT (0x04)`: End of Transmission - Complete data transfer
- `STX (0x02)`: Start of Text - Begin message frame
- `ETX (0x03)`: End of Text - End message frame
- `ETB (0x17)`: End of Transmission Block - More data follows

### Message Format
```
<STX><Frame#><Message><CR><ETX><Checksum><CR><LF>
```

### Communication Flow

#### One Side Mode
1. User manually sends ENQ
2. Wait for ACK from analyzer
3. Send message frames
4. Wait for ACK after each frame
5. Send EOT to complete

#### Two Side Mode
1. Analyzer sends ENQ
2. Application auto-responds with ACK
3. Receive message frames
4. Application auto-responds with ACK
5. Analyzer sends EOT

## Configuration

### Serial Port Settings
- **Baud Rate**: 9600 (default), configurable
- **Data Bits**: 8
- **Parity**: None
- **Stop Bits**: 1
- **Flow Control**: None

### CA270 Specific Settings
Refer to the CA270 Host Interface Specification (SP-E7229-0B) for:
- Communication parameters
- Message formats
- Record types
- Test codes

## Logging

The application creates two types of logs:

1. **GUI Log**: Real-time display in the application window
   - Blue: Sent messages
   - Green: Received messages
   - Purple: Control characters
   - Red: Errors
   - Black: Information

2. **File Log**: `ca270_lis_checker.log`
   - Detailed logging with timestamps
   - Error tracking
   - Communication history

## Troubleshooting

### Connection Issues
- Verify COM port is correct
- Check cable connections
- Ensure CA270 is powered on
- Verify baud rate matches analyzer settings
- Check that no other application is using the COM port

### No Response from Analyzer
- Try sending ENQ
- Verify analyzer is in host communication mode
- Check analyzer configuration
- Review analyzer manual for communication setup

### Message Errors
- Check checksum calculation
- Verify message format
- Review ASTM protocol specification
- Check for proper message framing

## Technical Details

### Architecture
- **Main Class**: `CA270LISChecker` - Core communication logic
- **GUI Class**: `CA270LISCheckerGUI` - User interface
- **Threading**: Separate thread for receiving data
- **Queue**: Thread-safe message passing

### Dependencies
- **pyserial**: Serial port communication
- **tkinter**: GUI framework (included with Python)
- **threading**: Concurrent operations
- **logging**: Application logging

## File Structure
```
ca270/
├── ca270_lis_checker.py          # LIS Connection Checker (tkinter GUI)
├── ca270_lis_checker_modern.py   # Modern UI version (CustomTkinter)
├── ca270_unified_tool.py         # Unified tool: LIS Host + Analyzer Simulator
├── ca270_analyzer_simulator.py   # Standalone analyzer simulator (interactive)
├── ca270_simulator.py            # Analyzer simulator (scripted test flow)
├── ca270_cli.py                  # Command-line interface for automation
├── config.json                   # Application configuration
├── requirements.txt              # Python dependencies
├── USER_GUIDE.md                 # Detailed user guide
└── README.md                     # This file
```

## References

- ASTM E1394 Standard
- CA270 Host Interface Specification (SP-E7229-0B.pdf)
- Serial Communication Standards

## License

This application is provided as-is for laboratory use.

## Support

For issues or questions:
1. Check the log files for error messages
2. Verify CA270 configuration
3. Review ASTM protocol documentation
4. Check serial port settings

## Version History

### Version 1.0.0
- Initial release
- One-side and two-side communication modes
- ASTM E1394 protocol support
- GUI interface
- Comprehensive logging
- Test query functionality
