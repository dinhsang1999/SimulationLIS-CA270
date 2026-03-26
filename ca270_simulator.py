"""
CA270 Analyzer Simulator
Simulates the CA270 machine side of the ASTM E1394 protocol.
Used to test the CA270 LIS Connection Checker.
"""

import serial
import time
import logging

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - [SIMULATOR] - %(message)s')

class ASTMChars:
    STX = b'\x02'
    ETX = b'\x03'
    EOT = b'\x04'
    ENQ = b'\x05'
    ACK = b'\x06'
    NAK = b'\x15'
    CR = b'\x0D'
    LF = b'\x0A'

def calculate_checksum(frame_body):
    checksum = sum(frame_body) & 0xFF
    return f"{checksum:02X}".upper().encode()

def send_frame(ser, fn, text):
    if not text.endswith('\r'):
        text += '\r'
    frame_body = str(fn).encode() + text.encode() + ASTMChars.ETX
    checksum = calculate_checksum(frame_body)
    full_frame = ASTMChars.STX + frame_body + checksum + ASTMChars.CR + ASTMChars.LF
    ser.write(full_frame)
    logging.info(f"Sent Frame {fn}: {text.strip()}")

def run_simulator(port, baudrate=9600):
    try:
        ser = serial.Serial(port, baudrate, timeout=1)
        logging.info(f"Simulator started on {port}")
        
        # --- PHASE 1: Analyzer sends Query ---
        logging.info("--- Phase 1: Sending Query to LIS ---")
        
        # 1. Send ENQ
        ser.write(ASTMChars.ENQ)
        logging.info("Sent ENQ")
        
        # 2. Wait for ACK
        resp = ser.read(1)
        if resp != ASTMChars.ACK:
            logging.error("Did not receive ACK after ENQ")
            return

        # 3. Send Header
        send_frame(ser, 1, "H|\\^&|||Analyzer|||||||||20251230154500")
        if ser.read(1) != ASTMChars.ACK:
            logging.error("Did not receive ACK for Header")
            return

        # 4. Send Query for Sample TEST1234
        send_frame(ser, 2, "Q|1|TEST1234||||||||||N")
        if ser.read(1) != ASTMChars.ACK:
            logging.error("Did not receive ACK for Query")
            return

        # 5. Send Terminator
        send_frame(ser, 3, "L|1|N")
        if ser.read(1) != ASTMChars.ACK:
            logging.error("Did not receive ACK for Terminator")
            return

        # 6. Send EOT
        ser.write(ASTMChars.EOT)
        logging.info("Sent EOT. Query session finished.")

        # --- PHASE 2: Wait for LIS Response ---
        logging.info("--- Phase 2: Waiting for LIS Order Response ---")
        
        while True:
            char = ser.read(1)
            if char == ASTMChars.ENQ:
                logging.info("Received ENQ from LIS")
                ser.write(ASTMChars.ACK)
                logging.info("Sent ACK")
                
                # Receive frames until EOT
                while True:
                    line = ser.read_until(ASTMChars.LF)
                    if not line:
                        # Check if it's EOT
                        if ser.in_waiting == 0:
                            # Might be EOT coming next
                            char = ser.read(1)
                            if char == ASTMChars.EOT:
                                logging.info("Received EOT. Order session finished.")
                                break
                        continue
                    
                    if ASTMChars.STX in line:
                        # Simple parse
                        stx_idx = line.find(ASTMChars.STX)
                        etx_idx = line.find(ASTMChars.ETX)
                        if etx_idx != -1:
                            content = line[stx_idx+2:etx_idx].decode('utf-8', errors='replace')
                            logging.info(f"Received Record: {content.strip()}")
                            ser.write(ASTMChars.ACK)
                            logging.info("Sent ACK")
                    
                    if char == ASTMChars.EOT:
                        break
                break
            
            time.sleep(0.1)

        logging.info("--- Sample Case Completed Successfully ---")
        ser.close()

    except Exception as e:
        logging.error(f"Simulator error: {e}")

if __name__ == "__main__":
    import sys
    port = sys.argv[1] if len(sys.argv) > 1 else "COM2"
    run_simulator(port)
