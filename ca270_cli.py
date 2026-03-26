"""
CA270 LIS Connection Checker - Command Line Interface
For testing and automation purposes
"""

import argparse
import sys
import time
from ca270.ca270_lis_checker import CA270LISChecker, ASTMControlChars, ConnectionMode
from datetime import datetime

def test_connection(port, baudrate, mode, duration=30):
    """Test connection for specified duration"""
    print(f"CA270 LIS Connection Test")
    print(f"Port: {port}")
    print(f"Baud Rate: {baudrate}")
    print(f"Mode: {mode}")
    print(f"Duration: {duration} seconds")
    print("-" * 50)
    
    checker = CA270LISChecker()
    
    # Set connection mode
    if mode.lower() == "two-side":
        checker.connection_mode = ConnectionMode.TWO_SIDE
    else:
        checker.connection_mode = ConnectionMode.ONE_SIDE
    
    # Connect
    if not checker.connect(port, baudrate):
        print("ERROR: Failed to connect to serial port")
        return False
    
    print(f"✓ Connected to {port}")
    
    # Start receiving
    checker.start_receiving()
    
    # Send initial ENQ
    print("Sending ENQ...")
    checker.send_control_char(ASTMControlChars.ENQ)
    
    # Monitor for specified duration
    start_time = time.time()
    message_count = 0
    
    try:
        while (time.time() - start_time) < duration:
            # Check for messages
            if not checker.message_queue.empty():
                msg_type, msg_subtype, data = checker.message_queue.get()
                message_count += 1
                
                timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                
                if msg_type == 'CONTROL':
                    print(f"[{timestamp}] Received: <{msg_subtype}>")
                    
                    # Auto-respond in two-side mode
                    if checker.connection_mode == ConnectionMode.TWO_SIDE:
                        if msg_subtype == 'ENQ':
                            checker.send_control_char(ASTMControlChars.ACK)
                            print(f"[{timestamp}] Sent: <ACK>")
                
                elif msg_type == 'MESSAGE':
                    decoded = data.decode('utf-8', errors='replace')
                    print(f"[{timestamp}] Received: {decoded}")
                    
                    # Auto-respond in two-side mode
                    if checker.connection_mode == ConnectionMode.TWO_SIDE:
                        checker.send_control_char(ASTMControlChars.ACK)
                        print(f"[{timestamp}] Sent: <ACK>")
            
            time.sleep(0.1)
    
    except KeyboardInterrupt:
        print("\nTest interrupted by user")
    
    finally:
        # Cleanup
        checker.stop_receiving()
        checker.disconnect()
        print("-" * 50)
        print(f"Test completed")
        print(f"Messages received: {message_count}")
        print(f"Duration: {time.time() - start_time:.2f} seconds")
    
    return True

def send_test_message(port, baudrate, message):
    """Send a test message"""
    print(f"Sending test message to {port}")
    
    checker = CA270LISChecker()
    
    if not checker.connect(port, baudrate):
        print("ERROR: Failed to connect to serial port")
        return False
    
    print(f"✓ Connected")
    
    # Send ENQ
    print("Sending ENQ...")
    checker.send_control_char(ASTMControlChars.ENQ)
    time.sleep(0.5)
    
    # Send message
    print(f"Sending message: {message}")
    checker.send_message(message)
    time.sleep(0.5)
    
    # Send EOT
    print("Sending EOT...")
    checker.send_control_char(ASTMControlChars.EOT)
    
    # Cleanup
    checker.disconnect()
    print("✓ Complete")
    
    return True

def list_ports():
    """List available COM ports"""
    checker = CA270LISChecker()
    ports = checker.get_available_ports()
    
    print("Available COM Ports:")
    if ports:
        for port in ports:
            print(f"  - {port}")
    else:
        print("  No COM ports found")
    
    return True

def main():
    parser = argparse.ArgumentParser(
        description='CA270 LIS Connection Checker - Command Line Interface'
    )
    
    subparsers = parser.add_subparsers(dest='command', help='Commands')
    
    # List ports command
    subparsers.add_parser('list', help='List available COM ports')
    
    # Test command
    test_parser = subparsers.add_parser('test', help='Test connection')
    test_parser.add_argument('port', help='COM port (e.g., COM1)')
    test_parser.add_argument('-b', '--baudrate', type=int, default=9600, help='Baud rate (default: 9600)')
    test_parser.add_argument('-m', '--mode', choices=['one-side', 'two-side'], default='one-side', help='Connection mode')
    test_parser.add_argument('-d', '--duration', type=int, default=30, help='Test duration in seconds (default: 30)')
    
    # Send command
    send_parser = subparsers.add_parser('send', help='Send test message')
    send_parser.add_argument('port', help='COM port (e.g., COM1)')
    send_parser.add_argument('message', help='Message to send')
    send_parser.add_argument('-b', '--baudrate', type=int, default=9600, help='Baud rate (default: 9600)')
    
    args = parser.parse_args()
    
    if args.command == 'list':
        list_ports()
    elif args.command == 'test':
        test_connection(args.port, args.baudrate, args.mode, args.duration)
    elif args.command == 'send':
        send_test_message(args.port, args.baudrate, args.message)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
