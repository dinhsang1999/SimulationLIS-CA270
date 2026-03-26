import serial
import time
import threading
import queue

class ASTMControlChars:
    STX = b'\x02'
    ETX = b'\x03'
    EOT = b'\x04'
    ENQ = b'\x05'
    ACK = b'\x06'
    NAK = b'\x15'
    ETB = b'\x17'
    LF = b'\x0A'
    CR = b'\x0D'

class CA270Simulator:
    def __init__(self, port, baudrate=9600):
        self.ser = serial.Serial(port, baudrate, timeout=1)
        self.running = True
        self.ack_event = threading.Event()
        self.rx_thread = threading.Thread(target=self.receive_loop, daemon=True)
        self.rx_thread.start()
        print(f"Simulator connected on {port}")

    def calculate_checksum(self, frame_body):
        checksum = sum(frame_body) & 0xFF
        return f"{checksum:02X}".upper().encode()

    def receive_loop(self):
        buffer = b''
        while self.running:
            if self.ser.in_waiting:
                data = self.ser.read(self.ser.in_waiting)
                buffer += data
                
                # Simple parser for ACK/ENQ/Frames
                while len(buffer) > 0:
                    if buffer.startswith(ASTMControlChars.ACK):
                        print("<< RX: ACK")
                        self.ack_event.set()
                        buffer = buffer[1:]
                    elif buffer.startswith(ASTMControlChars.NAK):
                        print("<< RX: NAK")
                        buffer = buffer[1:]
                    elif buffer.startswith(ASTMControlChars.ENQ):
                        print("<< RX: ENQ (LIS wants to send)")
                        self.ser.write(ASTMControlChars.ACK)
                        print(">> TX: ACK")
                        buffer = buffer[1:]
                    elif buffer.startswith(ASTMControlChars.EOT):
                        print("<< RX: EOT (Transmission End)")
                        buffer = buffer[1:]
                    elif ASTMControlChars.STX in buffer:
                        # Frame handling
                        stx_idx = buffer.find(ASTMControlChars.STX)
                        if stx_idx > 0:
                            buffer = buffer[stx_idx:] # Discard garbage
                        
                        # Look for end
                        if ASTMControlChars.LF in buffer:
                            end_idx = buffer.find(ASTMControlChars.LF)
                            frame = buffer[:end_idx+1]
                            print(f"<< RX FRAME: {frame}")
                            self.ser.write(ASTMControlChars.ACK) # Auto ACK frames
                            print(">> TX: ACK")
                            buffer = buffer[end_idx+1:]
                        else:
                            break # Wait for more data
                    else:
                        buffer = b'' # Discard unknown
            time.sleep(0.01)

    def send_frame(self, fn, text):
        frame_body = str(fn).encode() + text.encode() + ASTMControlChars.ETX
        checksum = self.calculate_checksum(frame_body)
        frame = ASTMControlChars.STX + frame_body + checksum + ASTMControlChars.CR + ASTMControlChars.LF
        
        self.ser.write(frame)
        print(f">> TX FRAME {fn}: {text}")
        
        if not self.ack_event.wait(timeout=3):
            print("!! Timeout waiting for ACK")
            return False
        self.ack_event.clear()
        return True

    def send_enq(self):
        self.ack_event.clear()
        self.ser.write(ASTMControlChars.ENQ)
        print(">> TX: ENQ")
        if not self.ack_event.wait(timeout=3):
            print("!! Timeout waiting for ACK")
            return False
        self.ack_event.clear()
        return True

    def send_eot(self):
        self.ser.write(ASTMControlChars.EOT)
        print(">> TX: EOT")

    def send_results(self, sample_id):
        print(f"\n--- Sending Results for {sample_id} ---")
        if not self.send_enq(): return

        # Header
        self.send_frame(1, r"H|\^&|||CA270|||||||||20240101")
        # Patient
        self.send_frame(2, f"P|1|{sample_id}||||||U")
        # Order
        self.send_frame(3, f"O|1|{sample_id}||^^^1\^^^2||||||||||||02")
        # Results
        self.send_frame(4, "R|1|^^^1|10.5|mg/dL||N||F||||20240101")
        self.send_frame(5, "R|2|^^^2|145|mmol/L||N||F||||20240101")
        # Terminator
        self.send_frame(6, "L|1|N")
        
        self.send_eot()
        print("--- Done ---\n")

    def send_query(self, sample_id):
        print(f"\n--- Sending Query for {sample_id} ---")
        if not self.send_enq(): return

        self.send_frame(1, r"H|\^&|||CA270|||||||||20240101")
        self.send_frame(2, f"Q|1|^{sample_id}||ALL||||||||O")
        self.send_frame(3, "L|1|N")
        
        self.send_eot()
        print("--- Done (Waiting for LIS response...) ---\n")

if __name__ == "__main__":
    # EDIT THIS PORT TO MATCH YOUR VIRTUAL PAIR (e.g. if Tool is COM1, put COM2 here)
    PORT = "COM2" 
    
    try:
        sim = CA270Simulator(PORT)
        
        while True:
            print("1. Send Result (Upload)")
            print("2. Send Query (Ask for Order)")
            print("3. Exit")
            choice = input("Select: ")
            
            if choice == '1':
                sid = input("Sample ID: ")
                sim.send_results(sid)
            elif choice == '2':
                sid = input("Sample ID: ")
                sim.send_query(sid)
            elif choice == '3':
                break
    except Exception as e:
        print(f"Error: {e}")
