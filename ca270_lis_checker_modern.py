"""
CA270 LIS Connection Checker - Modern UI
Standardized ASTM E1394 Implementation with CustomTkinter
"""

import customtkinter as ctk
import tkinter as tk # For some constants and messagebox
from tkinter import messagebox
import serial
import serial.tools.list_ports
import threading
import time
import logging
import logging.handlers
from datetime import datetime
from enum import Enum
import queue
import json
import os

# Configure logging with rotation
log_file = 'ca270_lis_checker.log'
logger = logging.getLogger()
logger.setLevel(logging.INFO)

formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')

# Rotating File Handler (5MB per file, max 3 backups)
file_handler = logging.handlers.RotatingFileHandler(
    log_file, maxBytes=5 * 1024 * 1024, backupCount=3
)
file_handler.setFormatter(formatter)

# Stream Handler (Console)
stream_handler = logging.StreamHandler()
stream_handler.setFormatter(formatter)

logger.addHandler(file_handler)
logger.addHandler(stream_handler)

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

# Standard CA270 Test Mapping
TEST_MAPPING = {
    "AST": "01", "ALT": "02", "GLU": "03", "GLUHK": "03",
    "URE": "04", "CRE": "05", "UA": "06", "TRI": "07",
    "CHOL": "08", "TP": "09", "ALB": "10", "BIL-D": "11",
    "BIL-T": "12", "AMY": "13", "CA": "14", "HDL-C": "17",
    "LDL-C": "18", "CK-NAC": "19", "CK-MB": "20", "GGT": "21",
    "CRP": "22", "CRPHS": "23", "IRON": "24", "FERR": "25",
    "HBA1C": "26", "MG1S": "27", "P": "28", "M-ALB": "29",
    "TFE": "30", "RF": "31", "CRE-S": "32", "TRIER": "50",
    "ISE-NA": "1001", "ISE-K": "1002", "ISE-CL": "1003"
}

class SampleOrderManager:
    """Manages sample IDs and their test orders"""
    
    def __init__(self):
        self.orders = {}  # {sample_id: [test_codes]}
    
    def add_order(self, sample_id, test_codes):
        """Add or update an order for a sample with automatic name mapping"""
        if isinstance(test_codes, str):
            # Split by comma and map names to codes if possible
            raw_items = [t.strip().upper() for t in test_codes.split(',') if t.strip()]
            mapped_codes = []
            for item in raw_items:
                if item in TEST_MAPPING:
                    mapped_codes.append(TEST_MAPPING[item])
                else:
                    mapped_codes.append(item) # Keep as is if not in map
            test_codes = mapped_codes
            
        self.orders[sample_id] = test_codes
        logging.info(f"Added order: Sample {sample_id} -> Tests {test_codes}")
        return test_codes
    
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
        self.results_received = 0
        self.rx_session_active = False
        self.last_received_fn = None
        self.serial_lock = threading.Lock() # Ensure serial writes are atomic
        self.pending_query_id = None # Track query to respond after EOT
        self.current_rx_sample_id = None # Latest SID from P or O record
        self.received_results = {} # {sample_id: {test_code: {"val": v, "unit": u, "ts": t}}}
        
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
            except serial.SerialException as e:
                logging.error(f"Serial error: {e}")
                self.status = ConnectionStatus.ERROR
                self.is_running = False
            except Exception as e:
                logging.error(f"Receive loop unexpected error: {e}")
                time.sleep(1)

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
        """Send ASTM control character with lock"""
        if not self.serial_port or not self.serial_port.is_open:
            return False
        with self.serial_lock:
            self.serial_port.write(char)
        return True

    def send_frame(self, fn, text):
        """Send a single ASTM frame with lock"""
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
        
        with self.serial_lock:
            self.serial_port.write(full_frame)
        self.frames_sent += 1
        
        # Push to message queue for GUI display
        self.message_queue.put({
            'type': 'TX_FRAME',
            'fn': str(fn),
            'text': text,
            'raw': full_frame
        })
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
        
        if not test_codes:
            # No Order Case: Empty Patient ID, Empty Test List
            # Ground truth: O|1|SampleID||||||||||||||02 (16 pipes)
            records = [
                f"H|\\^&|||Host|||||||",
                f"P|1|||||||U",
                f"O|1|{sample_id}||||||||||||||02",
                f"L|1|F"
            ]
        else:
            # Found Order Case
            # Ground truth: O|1|SampleID||^^^1\^^^2\^^^3||||||||||||02 (16 pipes)
            test_string = '\\'.join([f"^^^{code}" for code in test_codes])
            records = [
                f"H|\\^&|||Host|||||||",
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

# --- Modern GUI Implementation ---

ctk.set_appearance_mode("Dark")  # Modes: "System" (standard), "Dark", "Light"
ctk.set_default_color_theme("blue")  # Themes: "blue" (standard), "green", "dark-blue"

class CA270LISCheckerModernGUI(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("CA270 LIS Connection Checker - Professional Edition")
        self.geometry("1200x800")
        self.CONFIG_FILE = "ca270_config.json"

        # Theme Customization
        self.accent_blue = ("#3B8ED0", "#1F6AA5")
        self.accent_green = ("#2DAE60", "#218249")
        self.accent_red = ("#E74C3C", "#C0392B")
        self.slate_bg = ("#F2F2F2", "#1A1C1E")

        self.checker = CA270LISChecker()
        self.update_interval = 100
        self.gui_log_queue = queue.Queue() # For thread-safe logging

        # Layout Configuration
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.setup_sidebar()
        self.setup_main_area()
        
        self.load_settings()
        self._process_gui_logs() # Start log processing loop
        self.update_message_display()

    def setup_sidebar(self):
        self.sidebar_frame = ctk.CTkFrame(self, width=280, corner_radius=0)
        self.sidebar_frame.grid(row=0, column=0, sticky="nsew")
        self.sidebar_frame.grid_rowconfigure(10, weight=1)

        # Title
        self.logo_label = ctk.CTkLabel(self.sidebar_frame, text="CA-270", font=ctk.CTkFont(size=24, weight="bold"), text_color=self.accent_blue[0])
        self.logo_label.grid(row=0, column=0, padx=20, pady=(20, 5))
        ctk.CTkLabel(self.sidebar_frame, text="LIS Connection Tool", font=ctk.CTkFont(size=12)).grid(row=1, column=0, padx=20, pady=(0, 20))

        # Connection Group
        self.conn_group = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        self.conn_group.grid(row=2, column=0, padx=10, pady=10, sticky="ew")
        
        ctk.CTkLabel(self.conn_group, text="SERIAL PORT", font=("Arial", 11, "bold"), text_color="gray").grid(row=0, column=0, padx=10, sticky="w")
        
        self.port_frame = ctk.CTkFrame(self.conn_group, fg_color="transparent")
        self.port_frame.grid(row=1, column=0, padx=10, pady=(5, 10), sticky="ew")
        
        ports = self.checker.get_available_ports()
        self.port_var = ctk.StringVar(value=ports[0] if ports else "")
        self.port_menu = ctk.CTkOptionMenu(self.port_frame, variable=self.port_var, values=ports or ["No Ports"])
        self.port_menu.pack(side="left", fill="x", expand=True, padx=(0, 5))
        ctk.CTkButton(self.port_frame, text="↻", width=30, command=self.refresh_ports).pack(side="right")

        # Config Group
        self.cfg_group = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        self.cfg_group.grid(row=3, column=0, padx=10, pady=10, sticky="ew")
        
        # Baud & Parity in a grid
        ctk.CTkLabel(self.cfg_group, text="BAUD RATE").grid(row=0, column=0, padx=10, sticky="w")
        self.baud_var = ctk.StringVar(value="9600")
        self.baud_menu = ctk.CTkOptionMenu(self.cfg_group, variable=self.baud_var, values=["9600", "19200", "38400", "57600", "115200"], width=100)
        self.baud_menu.grid(row=1, column=0, padx=10, pady=(0, 10))

        ctk.CTkLabel(self.cfg_group, text="PARITY").grid(row=0, column=1, padx=10, sticky="w")
        self.parity_var = ctk.StringVar(value="Even")
        self.parity_menu = ctk.CTkOptionMenu(self.cfg_group, variable=self.parity_var, values=["None", "Even", "Odd"], width=100)
        self.parity_menu.grid(row=1, column=1, padx=10, pady=(0, 10))

        # Advanced Group (Hidden by default or smaller)
        self.adv_group = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        self.adv_group.grid(row=4, column=0, padx=10, pady=5, sticky="ew")
        
        ctk.CTkLabel(self.adv_group, text="DATA").grid(row=0, column=0, padx=5, sticky="w")
        self.databits_var = ctk.StringVar(value="8")
        self.databits_menu = ctk.CTkOptionMenu(self.adv_group, variable=self.databits_var, values=["7", "8"], width=70)
        self.databits_menu.grid(row=1, column=0, padx=5)

        ctk.CTkLabel(self.adv_group, text="STOP").grid(row=0, column=1, padx=5, sticky="w")
        self.stopbits_var = ctk.StringVar(value="1")
        self.stopbits_menu = ctk.CTkOptionMenu(self.adv_group, variable=self.stopbits_var, values=["1", "2"], width=70)
        self.stopbits_menu.grid(row=1, column=1, padx=5)

        ctk.CTkLabel(self.adv_group, text="TO (s)").grid(row=0, column=2, padx=5, sticky="w")
        self.timeout_var = ctk.StringVar(value="1")
        self.timeout_menu = ctk.CTkOptionMenu(self.adv_group, variable=self.timeout_var, values=["0.5", "1", "2", "5"], width=70)
        self.timeout_menu.grid(row=1, column=2, padx=5)

        # Mode & Action
        self.mode_var = ctk.StringVar(value=ConnectionMode.ONE_SIDE.value)
        self.mode_switch = ctk.CTkSwitch(self.sidebar_frame, text="Two-Way Mode", variable=self.mode_var, onvalue=ConnectionMode.TWO_SIDE.value, offvalue=ConnectionMode.ONE_SIDE.value)
        self.mode_switch.grid(row=5, column=0, padx=20, pady=10, sticky="w")

        self.conn_btn = ctk.CTkButton(self.sidebar_frame, text="CONNECT", font=("Arial", 14, "bold"), height=40, fg_color=self.accent_green[1], hover_color=self.accent_green[0], command=self.toggle_connection)
        self.conn_btn.grid(row=6, column=0, padx=20, pady=10, sticky="ew")

        # Manual Controls at bottom
        self.manual_frame = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        self.manual_frame.grid(row=11, column=0, padx=20, pady=20, sticky="ew")
        ctk.CTkLabel(self.manual_frame, text="MANUAL ACTIONS", font=("Arial", 11, "bold"), text_color="gray").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 5))
        
        ctk.CTkButton(self.manual_frame, text="ENQ", width=50, command=self.send_enq).grid(row=1, column=0, padx=2)
        ctk.CTkButton(self.manual_frame, text="ACK", width=50, command=self.send_ack).grid(row=1, column=1, padx=2)
        ctk.CTkButton(self.manual_frame, text="NAK", width=50, command=self.send_nak).grid(row=1, column=2, padx=2)
        ctk.CTkButton(self.manual_frame, text="EOT", width=50, command=self.send_eot).grid(row=1, column=3, padx=2)

    def setup_main_area(self):
        self.main_container = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.main_container.grid(row=0, column=1, sticky="nsew", padx=10, pady=10)
        self.main_container.grid_rowconfigure(0, weight=1)
        self.main_container.grid_columnconfigure(0, weight=1)

        # Tabview for Navigation
        self.tabview = ctk.CTkTabview(self.main_container, corner_radius=10, fg_color=self.slate_bg)
        self.tabview.grid(row=0, column=0, sticky="nsew")
        
        self.tab_dashboard = self.tabview.add("🏠 Dashboard")
        self.tab_orders = self.tabview.add("📝 Orders")
        self.tab_results = self.tabview.add("📊 Results")
        self.tab_logs = self.tabview.add("📜 Full Log")

        self.setup_tab_dashboard()
        self.setup_tab_orders()
        self.setup_tab_results()
        self.setup_tab_logs()

        # Status Bar at bottom of MAIN frame (outside tabview)
        self.status_bar = ctk.CTkLabel(self.main_container, text="Ready", anchor="w", font=("Arial", 12, "bold"))
        self.status_bar.grid(row=1, column=0, sticky="ew", pady=(5, 0))

    def setup_tab_dashboard(self):
        self.tab_dashboard.grid_columnconfigure((0, 1, 2), weight=1)
        
        # Stat Cards
        self.card_rx = self.create_stat_card(self.tab_dashboard, "RX Frames", "0", 0)
        self.card_tx = self.create_stat_card(self.tab_dashboard, "TX Frames", "0", 1)
        self.card_err = self.create_stat_card(self.tab_dashboard, "Checksum Errors", "0", 2, color="red")
        
        self.card_query = self.create_stat_card(self.tab_dashboard, "Queries Detected", "0", 0, row=1)
        self.card_orders = self.create_stat_card(self.tab_dashboard, "Orders Sent", "0", 1, row=1)
        self.card_results = self.create_stat_card(self.tab_dashboard, "Results Received", "0", 2, row=1, color="green")

    def create_stat_card(self, parent, title, value, col, row=0, color=None):
        card = ctk.CTkFrame(parent, corner_radius=10, border_width=1)
        card.grid(row=row, column=col, padx=10, pady=10, sticky="nsew")
        
        lbl_title = ctk.CTkLabel(card, text=title, font=("Arial", 14))
        lbl_title.pack(pady=(15, 5))
        
        txt_color = color if color else self.accent_blue[1]
        lbl_value = ctk.CTkLabel(card, text=value, font=("Arial", 32, "bold"), text_color=txt_color)
        lbl_value.pack(pady=(0, 15))
        
        # Internal reference to update later
        attr_name = f"stat_{title.lower().replace(' ', '_')}"
        setattr(self, attr_name, lbl_value)
        return card

    def setup_tab_logs(self):
        self.tab_logs.grid_columnconfigure(0, weight=1)
        self.tab_logs.grid_rowconfigure(0, weight=1)
        
        self.log_textbox = ctk.CTkTextbox(self.tab_logs, font=("Consolas", 12))
        self.log_textbox.grid(row=0, column=0, sticky="nsew")
        
        self.log_ctrl_frame = ctk.CTkFrame(self.tab_logs, fg_color="transparent")
        self.log_ctrl_frame.grid(row=1, column=0, sticky="ew", pady=(5, 0))
        
        ctk.CTkButton(self.log_ctrl_frame, text="Clear Log", width=100, height=24, command=self.clear_log).pack(side="right")

    def setup_tab_orders(self):
        self.tab_orders.grid_columnconfigure(0, weight=1)
        self.tab_orders.grid_rowconfigure(2, weight=1)

        # Input Area
        self.order_input_frame = ctk.CTkFrame(self.tab_orders, fg_color="transparent")
        self.order_input_frame.grid(row=0, column=0, sticky="ew", padx=10, pady=10)
        
        ctk.CTkLabel(self.order_input_frame, text="Sample ID:").grid(row=0, column=0, padx=5, pady=5)
        self.sample_id_entry = ctk.CTkEntry(self.order_input_frame, placeholder_text="e.g. 41107", width=150)
        self.sample_id_entry.grid(row=0, column=1, padx=5, pady=5)

        ctk.CTkLabel(self.order_input_frame, text="Tests:").grid(row=0, column=2, padx=5, pady=5)
        self.tests_entry = ctk.CTkEntry(self.order_input_frame, placeholder_text="e.g. 01,02", width=200)
        self.tests_entry.grid(row=0, column=3, padx=5, pady=5)

        ctk.CTkButton(self.order_input_frame, text="Add Order", width=100, command=self.add_order).grid(row=0, column=4, padx=5, pady=5)
        ctk.CTkButton(self.order_input_frame, text="Clear All", width=100, fg_color="transparent", border_width=1, border_color=self.accent_red[0], text_color=self.accent_red[0], command=self.clear_orders).grid(row=0, column=5, padx=5, pady=5)

        # Orders List Header
        self.order_list_header = ctk.CTkFrame(self.tab_orders, height=30, fg_color="transparent")
        self.order_list_header.grid(row=1, column=0, sticky="ew", padx=10, pady=(10, 0))
        self.order_list_header.grid_columnconfigure(0, minsize=150)
        self.order_list_header.grid_columnconfigure(1, minsize=250)
        self.order_list_header.grid_columnconfigure(2, weight=1) # Spacer
        self.order_list_header.grid_columnconfigure(3, minsize=16) # Scrollbar buffer
        
        ctk.CTkLabel(self.order_list_header, text="Sample ID", font=("Arial", 12, "bold"), anchor="w").grid(row=0, column=0, sticky="w", padx=20)
        ctk.CTkLabel(self.order_list_header, text="Test Codes", font=("Arial", 12, "bold"), anchor="w").grid(row=0, column=1, sticky="w", padx=20)

        # Orders List Scrollable
        self.order_list_frame = ctk.CTkScrollableFrame(self.tab_orders, corner_radius=0)
        self.order_list_frame.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self.order_list_frame.grid_columnconfigure(0, minsize=150)
        self.order_list_frame.grid_columnconfigure(1, minsize=250)
        self.order_list_frame.grid_columnconfigure(2, weight=1) # Spacer
        
        self.refresh_orders_view()

    def setup_tab_results(self):
        self.tab_results.grid_columnconfigure(0, weight=1)
        self.tab_results.grid_rowconfigure(1, weight=1)

        # Results Header
        self.res_header = ctk.CTkFrame(self.tab_results, height=35, fg_color="transparent")
        self.res_header.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 0))
        self.res_header.grid_columnconfigure(0, minsize=120)
        self.res_header.grid_columnconfigure(1, minsize=100)
        self.res_header.grid_columnconfigure(2, minsize=150)
        self.res_header.grid_columnconfigure(3, minsize=150)
        self.res_header.grid_columnconfigure(4, weight=1) # Spacer
        self.res_header.grid_columnconfigure(5, minsize=16) # Scrollbar buffer
        
        headers = ["Sample ID", "Test", "Value", "Timestamp"]
        for i, h in enumerate(headers):
            ctk.CTkLabel(self.res_header, text=h, font=("Arial", 12, "bold"), anchor="w").grid(row=0, column=i, sticky="w", padx=10)

        # Results Scrollable Frame
        self.results_table = ctk.CTkScrollableFrame(self.tab_results, corner_radius=0)
        self.results_table.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self.results_table.grid_columnconfigure(0, minsize=120)
        self.results_table.grid_columnconfigure(1, minsize=100)
        self.results_table.grid_columnconfigure(2, minsize=150)
        self.results_table.grid_columnconfigure(3, minsize=150)
        self.results_table.grid_columnconfigure(4, weight=1) # Spacer
        
        self.refresh_results_view()

    def refresh_results_view(self):
        for widget in self.results_table.winfo_children():
            widget.destroy()
        
        # Load existing results if any
        for sid, tests in self.checker.received_results.items():
            for code, data in tests.items():
                self.add_result_row(sid, code, data['val'], data['unit'], data['ts'])

    def refresh_orders_view(self):
        # Clear current view
        for widget in self.order_list_frame.winfo_children():
            widget.destroy()
            
        orders = self.checker.order_manager.get_all_orders()
        for i, (sid, tests) in enumerate(orders.items()):
            ctk.CTkLabel(self.order_list_frame, text=sid, anchor="w").grid(row=i, column=0, sticky="w", padx=20, pady=2)
            ctk.CTkLabel(self.order_list_frame, text=", ".join(tests), anchor="w").grid(row=i, column=1, sticky="w", padx=20, pady=2)

    def add_result_row(self, sid, code, val, unit, ts):
        row_idx = len(self.results_table.winfo_children()) // 4
        ctk.CTkLabel(self.results_table, text=sid, anchor="w").grid(row=row_idx, column=0, sticky="w", padx=10, pady=2)
        ctk.CTkLabel(self.results_table, text=code, anchor="w").grid(row=row_idx, column=1, sticky="w", padx=10, pady=2)
        ctk.CTkLabel(self.results_table, text=f"{val} {unit}", font=("Arial", 12, "bold"), anchor="w").grid(row=row_idx, column=2, sticky="w", padx=10, pady=2)
        ctk.CTkLabel(self.results_table, text=ts, font=("Arial", 10), anchor="w").grid(row=row_idx, column=3, sticky="w", padx=10, pady=2)

    def log_message(self, msg, tag='info'):
        """Thread-safe logging to GUI"""
        ts = datetime.now().strftime("%d/%m %H:%M:%S")
        color = "white"
        if tag == 'sent': color = "#3B8ED0"
        elif tag == 'received': color = "#2DAE60"
        elif tag == 'error': color = "#E74C3C"
        elif tag == 'warning': color = "#F39C12"
        
        full_msg = f"[{ts}] {msg}\n"
        self.gui_log_queue.put(full_msg)
        
    def _process_gui_logs(self):
        """Internal method to process logs in the main thread"""
        try:
            while not self.gui_log_queue.empty():
                msg = self.gui_log_queue.get_nowait()
                self.log_textbox.insert("end", msg)
                self.log_textbox.see("end")
        except queue.Empty:
            pass
        self.after(200, self._process_gui_logs)

    def refresh_ports(self):
        ports = self.checker.get_available_ports()
        self.port_menu.configure(values=ports or ["No Ports"])
        if ports:
            self.port_var.set(ports[0])
        else:
            self.port_var.set("No Ports")
        self.log_message("Refreshed COM ports", 'info')

    def toggle_connection(self):
        if self.checker.status == ConnectionStatus.CONNECTED:
            self.checker.stop_receiving()
            self.checker.disconnect()
            self.conn_btn.configure(text="CONNECT", fg_color="green", hover_color="darkgreen")
            self.log_message("Disconnected", 'info')
        else:
            port = self.port_var.get()
            if not port or port == "No Ports":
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
                self.save_settings() # Save settings on successful connection
                self.checker.start_receiving()
                self.conn_btn.configure(text="DISCONNECT", fg_color="red", hover_color="darkred")
                self.checker.connection_mode = ConnectionMode(self.mode_var.get())
                
                # Log detailed settings
                p_char = self.parity_var.get()[0]
                self.log_message(f"Connected: {port} {baud} {databits}{p_char}{stopbits_val} timeout={timeout}s", 'info')
            else:
                messagebox.showerror("Error", "Failed to connect")

    def load_settings(self):
        if os.path.exists(self.CONFIG_FILE):
            try:
                with open(self.CONFIG_FILE, 'r') as f:
                    settings = json.load(f)
                    
                if 'port' in settings: 
                    # Only set if port exists in current list, otherwise keep default or set if list is empty
                    if settings['port'] in self.port_menu._values:
                        self.port_var.set(settings['port'])
                if 'baud' in settings: self.baud_var.set(settings['baud'])
                if 'parity' in settings: self.parity_var.set(settings['parity'])
                if 'databits' in settings: self.databits_var.set(settings['databits'])
                if 'stopbits' in settings: self.stopbits_var.set(settings['stopbits'])
                if 'timeout' in settings: self.timeout_var.set(settings['timeout'])
                if 'mode' in settings: 
                    self.mode_var.set(settings['mode'])
                    if settings['mode'] == ConnectionMode.TWO_SIDE.value:
                        self.mode_switch.select()
                    else:
                        self.mode_switch.deselect()
                        
                self.log_message("Settings loaded", 'info')
            except Exception as e:
                self.log_message(f"Failed to load settings: {e}", 'error')

    def save_settings(self):
        settings = {
            'port': self.port_var.get(),
            'baud': self.baud_var.get(),
            'parity': self.parity_var.get(),
            'databits': self.databits_var.get(),
            'stopbits': self.stopbits_var.get(),
            'timeout': self.timeout_var.get(),
            'mode': self.mode_var.get()
        }
        try:
            with open(self.CONFIG_FILE, 'w') as f:
                json.dump(settings, f, indent=4)
        except Exception as e:
            self.log_message(f"Failed to save settings: {e}", 'error')

    def add_order(self):
        sid = self.sample_id_entry.get().strip()
        tests = self.tests_entry.get().strip()
        if sid and tests:
            mapped = self.checker.order_manager.add_order(sid, tests)
            self.log_message(f"Order added: {sid} -> {mapped} (Original: {tests})")
            self.sample_id_entry.delete(0, "end")
            self.tests_entry.delete(0, "end")
            self.refresh_orders_view()
            self.update_dashboard_stats()
        else:
            messagebox.showwarning("Warning", "Enter Sample ID and Tests")

    def view_orders(self):
        self.tabview.set("📝 Orders")

    def clear_orders(self):
        if messagebox.askyesno("Confirm", "Are you sure you want to clear all orders?"):
            self.checker.order_manager.clear_all()
            self.log_message("All orders cleared", 'info')
            self.refresh_orders_view()
            self.update_dashboard_stats()

    def view_results(self):
        self.tabview.set("📊 Results")

    def clear_log(self):
        self.log_textbox.delete("0.0", "end")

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
                        
                        # Process pending query ONLY in TWO_SIDE mode (Wait for EOT as per workflow)
                        if self.checker.pending_query_id and self.checker.connection_mode == ConnectionMode.TWO_SIDE:
                            sid = self.checker.pending_query_id
                            self.checker.pending_query_id = None
                            if self.checker.order_manager.has_order(sid):
                                tests = self.checker.order_manager.get_order(sid)
                                threading.Thread(target=self.send_order_async, args=(sid, tests), daemon=True).start()
                            else:
                                self.log_message(f"No order found for {sid}, sending empty response", 'warning')
                                threading.Thread(target=self.send_order_async, args=(sid, []), daemon=True).start()
                        elif self.checker.pending_query_id:
                            self.log_message(f"Query for {self.checker.pending_query_id} detected (One Side mode - manual response needed)", 'info')
                            self.checker.pending_query_id = None
                            
                elif item['type'] in ['FRAME', 'TX_FRAME']:
                    is_rx = (item['type'] == 'FRAME')
                    fn = item['fn']
                    text = item['text']
                    
                    # Log raw hex for debugging
                    raw_hex = item['raw'].hex().upper()
                    prefix = "RX" if is_rx else "TX"
                    tag = "info"
                    self.log_message(f"{prefix} FRAME {fn} HEX={raw_hex}", tag)
                    
                    if is_rx:
                        cs_ok = item['checksum_ok']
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
                            
                            # Process Record Types (Universal - regardless of mode)
                            if text.startswith("P|"):
                                parts = text.split('|')
                                if len(parts) >= 3 and parts[2].strip():
                                    self.checker.current_rx_sample_id = parts[2].strip()
                            
                            elif text.startswith("Q|"):
                                self.checker.query_count += 1
                                parts = text.split('|')
                                if len(parts) >= 3:
                                    sample_id = parts[2].strip()
                                    self.checker.current_rx_sample_id = sample_id
                                    self.log_message(f"Query detected for Sample: {sample_id}", 'info')
                                    # Always store pending query to allow manual response later if needed
                                    # However, automatic response only in TWO_SIDE mode
                                    self.checker.pending_query_id = sample_id
    
                            elif text.startswith("O|"):
                                parts = text.split('|')
                                if len(parts) >= 3 and parts[2].strip():
                                    self.checker.current_rx_sample_id = parts[2].strip()
    
                            elif text.startswith("R|"):
                                parts = text.split('|')
                                if len(parts) >= 7:
                                    sid = self.checker.current_rx_sample_id or "UNKNOWN"
                                    test_raw = parts[2].strip() # ^^^03
                                    code = test_raw.split('^')[-1] if '^' in test_raw else test_raw
                                    val = parts[3].strip()
                                    unit = parts[4].strip()
                                    
                                    if sid not in self.checker.received_results:
                                        self.checker.received_results[sid] = {}
                                    
                                    self.checker.received_results[sid][code] = {
                                        "val": val, "unit": unit, "ts": datetime.now().strftime("%d/%m %H:%M:%S")
                                    }
                                    self.checker.results_received += 1
                                    self.log_message(f"Result for {sid}: {code}={val} {unit}", 'received')
                                    self.add_result_row(sid, code, val, unit, datetime.now().strftime("%H:%M:%S"))
    
                        else:
                            self.checker.send_control_char(ASTMControlChars.NAK)
                            self.log_message(f"TX NAK for frame {fn}", 'error')
                    else:
                        # TX FRAME handling
                        self.log_message(f"TX FRAME {fn} | {text.strip()}", 'sent')

        except queue.Empty:
            pass
        
        self.update_dashboard_stats()
        self.after(self.update_interval, self.update_message_display)

    def update_dashboard_stats(self):
        self.stat_rx_frames.configure(text=str(self.checker.frames_received))
        self.stat_tx_frames.configure(text=str(self.checker.frames_sent))
        self.stat_checksum_errors.configure(text=str(self.checker.checksum_errors))
        self.stat_queries_detected.configure(text=str(self.checker.query_count))
        self.stat_orders_sent.configure(text=str(self.checker.orders_sent))
        self.stat_results_received.configure(text=str(self.checker.results_received))
        
        status_text = f"Status: {self.checker.status.value} | Port: {self.port_var.get()} | Mode: {self.checker.connection_mode.value}"
        self.status_bar.configure(text=status_text)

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
    app = CA270LISCheckerModernGUI()
    app.mainloop()
