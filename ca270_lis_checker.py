"""
CA270 LIS Connection Checker
Standardized ASTM E1394 Implementation
"""

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
import serial
import serial.tools.list_ports
import threading
import time
import logging
from datetime import datetime
from enum import Enum
import queue

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('ca270_lis_checker.log'),
        logging.StreamHandler()
    ]
)

class ASTMControlChars:
    """ASTM E1394 Control Characters"""
    STX = b'\x02'  # Start of Text
    ETX = b'\x03'  # End of Text
    EOT = b'\x04'  # End of Transmission
    ENQ = b'\x05'  # Enquiry
    ACK = b'\x06'  # Acknowledge
    NAK = b'\x15'  # Negative Acknowledge
    ETB = b'\x17'  # End of Transmission Block
    LF = b'\x0A'   # Line Feed
    CR = b'\x0D'   # Carriage Return

CONTROL_NAME_MAP = {
    ASTMControlChars.ENQ: "ENQ",
    ASTMControlChars.ACK: "ACK",
    ASTMControlChars.NAK: "NAK",
    ASTMControlChars.EOT: "EOT",
    ASTMControlChars.STX: "STX",
    ASTMControlChars.ETX: "ETX",
    ASTMControlChars.ETB: "ETB",
    ASTMControlChars.CR:  "CR",
    ASTMControlChars.LF:  "LF",
}

class ConnectionMode(Enum):
    """Connection modes for CA270"""
    ONE_SIDE = "One Side"
    TWO_SIDE = "Two Side"

class ConnectionStatus(Enum):
    """Connection status"""
    DISCONNECTED = "Disconnected"
    CONNECTING = "Connecting"
    CONNECTED = "Connected"
    ERROR = "Error"

class SampleOrderManager:
    """Manages sample IDs and their test orders"""
    
    def __init__(self):
        self.orders = {}  # {sample_id: [test_codes]}
    
    def add_order(self, sample_id, test_codes):
        """Add or update an order for a sample"""
        if isinstance(test_codes, str):
            test_codes = [t.strip() for t in test_codes.split(',') if t.strip()]
        self.orders[sample_id] = test_codes
        logging.info(f"Added order: Sample {sample_id} -> Tests {test_codes}")
    
    def get_order(self, sample_id):
        """Get test codes for a sample ID"""
        return self.orders.get(sample_id, [])
    
    def has_order(self, sample_id):
        """Check if sample has an order"""
        return sample_id in self.orders
    
    def remove_order(self, sample_id):
        """Remove an order"""
        if sample_id in self.orders:
            del self.orders[sample_id]
            logging.info(f"Removed order for sample {sample_id}")
    
    def clear_all(self):
        """Clear all orders"""
        self.orders.clear()
        logging.info("Cleared all orders")
    
    def get_all_orders(self):
        """Get all orders"""
        return self.orders.copy()

class CA270LISChecker:
    """Main class for CA270 LIS Connection Checker"""
    
    def __init__(self):
        self.serial_port = None
        self.is_running = False
        self.connection_mode = ConnectionMode.ONE_SIDE
        self.status = ConnectionStatus.DISCONNECTED
        self.message_queue = queue.Queue()
        self.receive_thread = None
        self.order_manager = SampleOrderManager()
        
        # Thread synchronization for ACK/NAK
        self.ack_received_event = threading.Event()
        self.nak_received_event = threading.Event()
        
        # Session stats
        self.frames_received = 0
        self.frames_sent = 0
        self.checksum_errors = 0
        self.query_count = 0
        self.orders_sent = 0
        self.rx_session_active = False
        self.last_received_fn = None
        
    def get_available_ports(self):
        """Get list of available COM ports"""
        ports = serial.tools.list_ports.comports()
        return [port.device for port in ports]
    
    def connect(self, port, baudrate=9600, bytesize=8, parity='E', stopbits=1, timeout=1):
        """Connect to serial port with full parameters"""
        try:
            # Map parity string to constant
            parity_map = {
                'N': serial.PARITY_NONE,
                'E': serial.PARITY_EVEN,
                'O': serial.PARITY_ODD,
                'M': serial.PARITY_MARK,
                'S': serial.PARITY_SPACE
            }
            
            # Map stopbits
            stopbits_map = {
                1: serial.STOPBITS_ONE,
                1.5: serial.STOPBITS_ONE_POINT_FIVE,
                2: serial.STOPBITS_TWO
            }
            
            # Map bytesize
            bytesize_map = {
                7: serial.SEVENBITS,
                8: serial.EIGHTBITS
            }

            self.serial_port = serial.Serial(
                port=port,
                baudrate=baudrate,
                bytesize=bytesize_map.get(bytesize, serial.EIGHTBITS),
                parity=parity_map.get(parity, serial.PARITY_EVEN),
                stopbits=stopbits_map.get(stopbits, serial.STOPBITS_ONE),
                timeout=timeout
            )
            self.status = ConnectionStatus.CONNECTED
            logging.info(f"Connected to {port} at {baudrate} baud")
            return True
        except Exception as e:
            self.status = ConnectionStatus.ERROR
            logging.error(f"Connection error: {e}")
            return False
    
    def disconnect(self):
        """Disconnect from serial port"""
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.close()
            self.status = ConnectionStatus.DISCONNECTED
            logging.info("Disconnected from serial port")
    
    def calculate_checksum(self, frame_body):
        """
        Calculate ASTM checksum.
        Computed over bytes from FN through ETX (inclusive).
        Returns 2 ASCII hex characters.
        """
        checksum = sum(frame_body) & 0xFF
        return f"{checksum:02X}".upper().encode()
    
    def extract_frames(self, buffer):
        """
        Extract ASTM frames from buffer.
        Returns (list of frames, remaining buffer).
        Frame: {fn, text, raw, checksum_ok, computed_checksum, recv_checksum}
        """
        frames = []
        frames = []
        while True:
            stx_pos = buffer.find(ASTMControlChars.STX)
            
            if stx_pos == -1:
                # No STX, check for control chars in the entire buffer
                for i in range(len(buffer)):
                    char = buffer[i:i+1]
                    if char in [ASTMControlChars.ENQ, ASTMControlChars.ACK, ASTMControlChars.NAK, ASTMControlChars.EOT]:
                        frames.append({'type': 'CONTROL', 'char': char})
                return frames, b''
            
            # STX found. First, check for control chars BEFORE the STX
            if stx_pos > 0:
                pre_stx_buffer = buffer[:stx_pos]
                for i in range(len(pre_stx_buffer)):
                    char = pre_stx_buffer[i:i+1]
                    if char in [ASTMControlChars.ENQ, ASTMControlChars.ACK, ASTMControlChars.NAK, ASTMControlChars.EOT]:
                        frames.append({'type': 'CONTROL', 'char': char})
                
                # Discard processed part, keep STX onwards
                buffer = buffer[stx_pos:]
                stx_pos = 0 # STX is now at index 0

            # Found STX, look for ETX or ETB
            etx_pos = buffer.find(ASTMControlChars.ETX, stx_pos)
            etb_pos = buffer.find(ASTMControlChars.ETB, stx_pos)
            
            # Determine which terminator comes first
            term_pos = -1
            if etx_pos != -1 and etb_pos != -1:
                term_pos = min(etx_pos, etb_pos)
            elif etx_pos != -1:
                term_pos = etx_pos
            elif etb_pos != -1:
                term_pos = etb_pos
            
            if term_pos == -1:
                # Incomplete frame
                return frames, buffer[stx_pos:]

            # Check if we have enough for checksum (2 bytes)
            if len(buffer) < term_pos + 3:
                return frames, buffer[stx_pos:]

            # Extract frame components
            raw_frame = buffer[stx_pos:term_pos+3]
            frame_body = buffer[stx_pos+1:term_pos+1] # FN through ETX/ETB
            recv_checksum = buffer[term_pos+1:term_pos+3].decode('ascii', errors='replace')
            
            fn = chr(frame_body[0]) if len(frame_body) > 0 else ''
            text = frame_body[1:-1].decode('ascii', errors='replace') # Exclude FN and ETX/ETB
            
            computed_checksum = self.calculate_checksum(frame_body).decode('ascii')
            checksum_ok = (computed_checksum == recv_checksum)

            frames.append({
                'type': 'FRAME',
                'fn': fn,
                'text': text,
                'raw': raw_frame,
                'checksum_ok': checksum_ok,
                'computed_checksum': computed_checksum,
                'recv_checksum': recv_checksum
            })

            # Move buffer past this frame and any trailing CR/LF
            buffer = buffer[term_pos+3:]
            while buffer.startswith(ASTMControlChars.CR) or buffer.startswith(ASTMControlChars.LF):
                buffer = buffer[1:]

    def receive_data(self):
        """Receive data from serial port"""
        buffer = b''
        while self.is_running:
            try:
                if self.serial_port and self.serial_port.is_open:
                    if self.serial_port.in_waiting > 0:
                        data = self.serial_port.read(self.serial_port.in_waiting)
                        buffer += data
                        
                        frames, buffer = self.extract_frames(buffer)
                        for frame in frames:
                            if frame['type'] == 'CONTROL':
                                if frame['char'] == ASTMControlChars.ACK:
                                    self.ack_received_event.set()
                                elif frame['char'] == ASTMControlChars.NAK:
                                    self.nak_received_event.set()
                            self.message_queue.put(frame)
                
                time.sleep(0.01)
            except Exception as e:
                logging.error(f"Receive error: {e}")
                time.sleep(0.1)

    def start_receiving(self):
        """Start receiving thread"""
        self.is_running = True
        self.receive_thread = threading.Thread(target=self.receive_data, daemon=True)
        self.receive_thread.start()

    def stop_receiving(self):
        """Stop receiving thread"""
        self.is_running = False
        if self.receive_thread:
            self.receive_thread.join(timeout=2)

    def send_control_char(self, char):
        """Send ASTM control character"""
        if not self.serial_port or not self.serial_port.is_open:
            return False
        self.serial_port.write(char)
        return True

    def send_frame(self, fn, text):
        """Send a single ASTM frame: STX + FN + TEXT + CR + ETX + CS + CR + LF"""
        if not self.serial_port or not self.serial_port.is_open:
            return False
        
        # Ensure text ends with CR
        if not text.endswith('\r'):
            text += '\r'
            
        frame_body = str(fn).encode() + text.encode() + ASTMControlChars.ETX
        checksum = self.calculate_checksum(frame_body)
        
        full_frame = (
            ASTMControlChars.STX +
            frame_body +
            checksum +
            ASTMControlChars.CR +
            ASTMControlChars.LF
        )
        
        self.serial_port.write(full_frame)
        self.frames_sent += 1
        return True

    def wait_for_ack(self, timeout=5):
        """Wait for ACK using thread event"""
        start_time = time.time()
        while time.time() - start_time < timeout:
            if self.ack_received_event.is_set():
                self.ack_received_event.clear()
                return True
            if self.nak_received_event.is_set():
                self.nak_received_event.clear()
                logging.warning("Received NAK")
                return False
            time.sleep(0.05)
        return False

    def build_order_message(self, sample_id, test_codes):
        """Build ASTM records for order response"""
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        test_string = '\\'.join([f"^^^{code}" for code in test_codes])
        
        records = [
            f"H|\\^&|||Host|||||||||{timestamp}",
            f"P|1|{sample_id}||||||U",
            f"O|1|{sample_id}||{test_string}||||||||||||02",
            f"L|1|F"
        ]
        return records

    def send_order_response(self, sample_id, test_codes):
        """Complete transmission sequence for order response"""
        if not self.serial_port or not self.serial_port.is_open:
            return False

        try:
            # Clear events before starting
            self.ack_received_event.clear()
            self.nak_received_event.clear()

            # 1. Send ENQ
            self.send_control_char(ASTMControlChars.ENQ)
            
            # 2. Wait for ACK
            if not self.wait_for_ack():
                logging.error("Timeout waiting for ACK after ENQ")
                return False

            # 3. Send records
            records = self.build_order_message(sample_id, test_codes)
            for i, record in enumerate(records):
                # Cycle FN 1..7 then 0 (CA-270 spec)
                fn = (i + 1) % 8
                
                self.send_frame(fn, record)
                
                # Wait for ACK
                if not self.wait_for_ack():
                    logging.error(f"Timeout waiting for ACK for frame {fn}")
                    return False

            # 4. Send EOT
            self.send_control_char(ASTMControlChars.EOT)
            self.orders_sent += 1
            return True

        except Exception as e:
            logging.error(f"Error in send_order_response: {e}")
            return False

class CA270LISCheckerGUI:
    """GUI for CA270 LIS Connection Checker"""
    
    def __init__(self, root):
        self.root = root
        self.root.title("CA270 LIS Connection Checker (Standardized)")
        self.root.geometry("900x750")
        
        self.checker = CA270LISChecker()
        self.update_interval = 100
        
        self.setup_ui()
        self.update_message_display()
    
    def setup_ui(self):
        style = ttk.Style()
        style.theme_use('clam')
        
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        
        # Connection Settings
        settings_frame = ttk.LabelFrame(main_frame, text="Connection Settings", padding="10")
        settings_frame.grid(row=0, column=0, sticky="ew", pady=5)
        
        ttk.Label(settings_frame, text="Port:").grid(row=0, column=0, padx=5)
        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(settings_frame, textvariable=self.port_var, values=self.checker.get_available_ports())
        self.port_combo.grid(row=0, column=1, padx=5)
        if self.port_combo['values']: self.port_combo.current(0)
        
        ttk.Label(settings_frame, text="Baud:").grid(row=0, column=2, padx=5)
        self.baud_var = tk.StringVar(value="9600")
        ttk.Combobox(settings_frame, textvariable=self.baud_var, values=["1200", "2400", "4800", "9600", "19200", "38400", "57600", "115200"], width=8).grid(row=0, column=3, padx=5)
        
        # Advanced Settings Row
        adv_frame = ttk.Frame(settings_frame)
        adv_frame.grid(row=1, column=0, columnspan=6, sticky="w", pady=5)
        
        # Parity
        ttk.Label(adv_frame, text="Parity:").pack(side=tk.LEFT, padx=5)
        self.parity_var = tk.StringVar(value="Even")
        ttk.Combobox(adv_frame, textvariable=self.parity_var, values=["None", "Even", "Odd", "Mark", "Space"], width=6, state='readonly').pack(side=tk.LEFT, padx=5)
        
        # Data Bits
        ttk.Label(adv_frame, text="Data:").pack(side=tk.LEFT, padx=5)
        self.databits_var = tk.StringVar(value="8")
        ttk.Combobox(adv_frame, textvariable=self.databits_var, values=["7", "8"], width=3, state='readonly').pack(side=tk.LEFT, padx=5)
        
        # Stop Bits
        ttk.Label(adv_frame, text="Stop:").pack(side=tk.LEFT, padx=5)
        self.stopbits_var = tk.StringVar(value="1")
        ttk.Combobox(adv_frame, textvariable=self.stopbits_var, values=["1", "1.5", "2"], width=4, state='readonly').pack(side=tk.LEFT, padx=5)
        
        # Timeout
        ttk.Label(adv_frame, text="Timeout:").pack(side=tk.LEFT, padx=5)
        self.timeout_var = tk.StringVar(value="1")
        ttk.Combobox(adv_frame, textvariable=self.timeout_var, values=["0.5", "1", "2", "5", "10"], width=4).pack(side=tk.LEFT, padx=5)

        # Connection Mode Row
        mode_frame = ttk.Frame(settings_frame)
        mode_frame.grid(row=2, column=0, columnspan=6, sticky="w", pady=5)
        
        ttk.Label(mode_frame, text="Mode:").pack(side=tk.LEFT, padx=5)
        self.mode_var = tk.StringVar(value=ConnectionMode.ONE_SIDE.value)
        ttk.Radiobutton(mode_frame, text="One Side", variable=self.mode_var, value=ConnectionMode.ONE_SIDE.value).pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(mode_frame, text="Two Side", variable=self.mode_var, value=ConnectionMode.TWO_SIDE.value).pack(side=tk.LEFT, padx=5)
        
        # Order Management
        order_frame = ttk.LabelFrame(main_frame, text="Sample Order Management", padding="10")
        order_frame.grid(row=1, column=0, sticky="ew", pady=5)
        
        ttk.Label(order_frame, text="Sample ID:").grid(row=0, column=0, padx=5)
        self.sample_id_var = tk.StringVar()
        ttk.Entry(order_frame, textvariable=self.sample_id_var).grid(row=0, column=1, padx=5)
        
        ttk.Label(order_frame, text="Tests (comma separated):").grid(row=0, column=2, padx=5)
        self.tests_var = tk.StringVar()
        ttk.Entry(order_frame, textvariable=self.tests_var).grid(row=0, column=3, padx=5)
        
        ttk.Button(order_frame, text="Add Order", command=self.add_order).grid(row=0, column=4, padx=5)
        ttk.Button(order_frame, text="View Orders", command=self.view_orders).grid(row=0, column=5, padx=5)
        
        # Controls
        ctrl_frame = ttk.Frame(main_frame, padding="5")
        ctrl_frame.grid(row=2, column=0, sticky="ew")
        
        self.conn_btn = ttk.Button(ctrl_frame, text="Connect", command=self.toggle_connection)
        self.conn_btn.pack(side=tk.LEFT, padx=5)
        
        ttk.Button(ctrl_frame, text="Send ENQ", command=self.send_enq).pack(side=tk.LEFT, padx=5)
        ttk.Button(ctrl_frame, text="Send ACK", command=self.send_ack).pack(side=tk.LEFT, padx=5)
        ttk.Button(ctrl_frame, text="Send NAK", command=self.send_nak).pack(side=tk.LEFT, padx=5)
        ttk.Button(ctrl_frame, text="Send EOT", command=self.send_eot).pack(side=tk.LEFT, padx=5)
        ttk.Button(ctrl_frame, text="Clear Log", command=self.clear_log).pack(side=tk.LEFT, padx=5)
        
        # Log
        self.log_text = scrolledtext.ScrolledText(main_frame, height=20, font=('Consolas', 10))
        self.log_text.grid(row=3, column=0, sticky="nsew", pady=5)
        main_frame.rowconfigure(3, weight=1)
        
        self.log_text.tag_config('sent', foreground='blue')
        self.log_text.tag_config('received', foreground='green')
        self.log_text.tag_config('error', foreground='red')
        self.log_text.tag_config('info', foreground='black')
        
        # Summary
        self.summary_var = tk.StringVar(value="Ready")
        ttk.Label(main_frame, textvariable=self.summary_var, font=("Arial", 10, "bold")).grid(row=4, column=0, sticky="w")

    def log_message(self, msg, tag='info'):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{ts}] {msg}\n", tag)
        self.log_text.see(tk.END)

    def toggle_connection(self):
        if self.checker.status == ConnectionStatus.CONNECTED:
            self.checker.stop_receiving()
            self.checker.disconnect()
            self.conn_btn.config(text="Connect")
            self.log_message("Disconnected", 'info')
        else:
            # Validate inputs
            port = self.port_var.get()
            if not port:
                messagebox.showerror("Error", "Select a COM port")
                return
                
            try:
                baud = int(self.baud_var.get())
                databits = int(self.databits_var.get())
                stopbits_val = self.stopbits_var.get()
                stopbits = float(stopbits_val) if '.' in stopbits_val else int(stopbits_val)
                timeout = float(self.timeout_var.get())
            except ValueError:
                messagebox.showerror("Error", "Invalid numeric settings")
                return

            # Map settings
            parity_map = {
                "None": 'N', "Even": 'E', "Odd": 'O', 
                "Mark": 'M', "Space": 'S'
            }
            parity = parity_map.get(self.parity_var.get(), 'E')

            # Connect
            if self.checker.connect(port, baud, databits, parity, stopbits, timeout):
                self.checker.start_receiving()
                self.conn_btn.config(text="Disconnect")
                self.checker.connection_mode = ConnectionMode(self.mode_var.get())
                
                # Log detailed settings
                p_char = self.parity_var.get()[0]
                self.log_message(f"Connected: {port} {baud} {databits}{p_char}{stopbits_val} timeout={timeout}s", 'info')
            else:
                messagebox.showerror("Error", "Failed to connect")

    def add_order(self):
        sid = self.sample_id_var.get().strip()
        tests = self.tests_var.get().strip()
        if sid and tests:
            self.checker.order_manager.add_order(sid, tests)
            self.log_message(f"Order added: {sid} -> {tests}")
        else:
            messagebox.showwarning("Warning", "Enter Sample ID and Tests")

    def view_orders(self):
        orders = self.checker.order_manager.get_all_orders()
        msg = "\n".join([f"{k}: {v}" for k, v in orders.items()]) if orders else "No orders"
        messagebox.showinfo("Current Orders", msg)

    def clear_log(self):
        self.log_text.delete(1.0, tk.END)

    def send_enq(self):
        if self.checker.send_control_char(ASTMControlChars.ENQ):
            self.log_message("TX ENQ", 'sent')

    def send_ack(self):
        if self.checker.send_control_char(ASTMControlChars.ACK):
            self.log_message("TX ACK", 'sent')

    def send_nak(self):
        if self.checker.send_control_char(ASTMControlChars.NAK):
            self.log_message("TX NAK", 'sent')

    def send_eot(self):
        if self.checker.send_control_char(ASTMControlChars.EOT):
            self.log_message("TX EOT", 'sent')

    def update_message_display(self):
        try:
            while not self.checker.message_queue.empty():
                item = self.checker.message_queue.get_nowait()
                
                if item['type'] == 'CONTROL':
                    char = item['char']
                    name = CONTROL_NAME_MAP.get(char, f"0x{char.hex().upper()}")
                    self.log_message(f"RX {name} (0x{char.hex().upper()})", 'received')
                    
                    # Always auto-ACK ENQ in both modes (CA-270 requirement)
                    if char == ASTMControlChars.ENQ:
                        self.checker.send_control_char(ASTMControlChars.ACK)
                        self.log_message("TX ACK (Auto)", 'sent')
                        self.checker.rx_session_active = True
                        self.checker.last_received_fn = None # Reset FN tracking
                    
                    elif char == ASTMControlChars.EOT:
                        self.checker.rx_session_active = False
                        self.show_session_summary()
                        self.checker.last_received_fn = None
                            
                elif item['type'] == 'FRAME':
                    fn = item['fn']
                    text = item['text']
                    cs_ok = item['checksum_ok']
                    
                    # Log raw hex for debugging
                    raw_hex = item['raw'].hex().upper()
                    self.log_message(f"RX FRAME {fn} HEX={raw_hex}", 'info')
                    
                    status = "OK" if cs_ok else f"FAIL (Recv:{item['recv_checksum']} Calc:{item['computed_checksum']})"
                    self.log_message(f"RX FRAME {fn} CS:{status} | {text.strip()}", 'received' if cs_ok else 'error')
                    
                    if not cs_ok:
                        self.checker.checksum_errors += 1
                    
                    if cs_ok:
                        # Check for duplicate frame
                        if self.checker.last_received_fn == fn:
                            self.log_message(f"Duplicate Frame {fn} ignored", 'info')
                            self.checker.send_control_char(ASTMControlChars.ACK)
                            continue
                            
                        self.checker.last_received_fn = fn
                        
                        # Always ACK valid frames in both modes (CA-270 requirement)
                        self.checker.send_control_char(ASTMControlChars.ACK)
                        self.log_message(f"TX ACK for frame {fn}", 'sent')
                        self.checker.frames_received += 1
                        
                        if self.checker.connection_mode == ConnectionMode.TWO_SIDE:
                            # Detect Query
                            if "Q|" in text:
                                self.checker.query_count += 1
                                parts = text.split('|')
                                if len(parts) >= 3:
                                    sample_id = parts[2].strip()
                                    self.log_message(f"Query detected for Sample: {sample_id}", 'info')
                                    if self.checker.order_manager.has_order(sample_id):
                                        tests = self.checker.order_manager.get_order(sample_id)
                                        threading.Thread(target=self.send_order_async, args=(sample_id, tests), daemon=True).start()
                                    else:
                                        self.log_message(f"No order found for {sample_id}", 'error')
                    else:
                        self.checker.send_control_char(ASTMControlChars.NAK)
                        self.log_message(f"TX NAK for frame {fn}", 'error')

        except queue.Empty:
            pass
        
        self.summary_var.set(f"RX Frames: {self.checker.frames_received} | TX Frames: {self.checker.frames_sent} | CS Errors: {self.checker.checksum_errors} | Queries: {self.checker.query_count} | Orders Sent: {self.checker.orders_sent}")
        self.root.after(self.update_interval, self.update_message_display)

    def send_order_async(self, sample_id, tests):
        time.sleep(1) # Small delay to let RX session finish
        self.log_message(f"Starting order response for {sample_id}...", 'info')
        if self.checker.send_order_response(sample_id, tests):
            self.log_message(f"Order response for {sample_id} COMPLETED", 'sent')
        else:
            self.log_message(f"Order response for {sample_id} FAILED", 'error')

    def show_session_summary(self):
        summary = (f"Session Ended\n"
                  f"Frames Received: {self.checker.frames_received}\n"
                  f"Checksum Errors: {self.checker.checksum_errors}\n"
                  f"Queries Detected: {self.checker.query_count}\n"
                  f"Orders Sent: {self.checker.orders_sent}\n"
                  f"Status: {'PASS' if self.checker.checksum_errors == 0 and self.checker.frames_received > 0 else 'FAIL'}")
        self.log_message(summary, 'info')

if __name__ == "__main__":
    root = tk.Tk()
    app = CA270LISCheckerGUI(root)
    root.mainloop()
