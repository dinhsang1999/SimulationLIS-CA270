import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox
import serial
import serial.tools.list_ports
import threading
import time
import logging
from datetime import datetime
from enum import Enum
import queue
import json
import os

# --- Shared Constants & Utilities ---

class ASTMControlChars:
    """ASTM E1394 Control Characters"""
    STX = b'\x02'
    ETX = b'\x03'
    EOT = b'\x04'
    ENQ = b'\x05'
    ACK = b'\x06'
    NAK = b'\x15'
    ETB = b'\x17'
    LF = b'\x0A'
    CR = b'\x0D'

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

def calculate_checksum(frame_body):
    """Calculate ASTM checksum."""
    checksum = sum(frame_body) & 0xFF
    return f"{checksum:02X}".upper().encode()

def get_available_ports():
    ports = serial.tools.list_ports.comports()
    return [port.device for port in ports]

# --- LIS HOST ENGINE (From ca270_lis_checker_modern.py) ---

class ConnectionMode(Enum):
    ONE_SIDE = "One Side"
    TWO_SIDE = "Two Side"

class SampleOrderManager:
    def __init__(self):
        self.orders = {}
    
    def add_order(self, sample_id, test_codes):
        if isinstance(test_codes, str):
            test_codes = [t.strip() for t in test_codes.split(',') if t.strip()]
        self.orders[sample_id] = test_codes
    
    def get_order(self, sample_id):
        return self.orders.get(sample_id, [])
    
    def has_order(self, sample_id):
        return sample_id in self.orders
    
    def remove_order(self, sample_id):
        if sample_id in self.orders:
            del self.orders[sample_id]
    
    def clear_all(self):
        self.orders.clear()
    
    def get_all_orders(self):
        return self.orders.copy()

class LISHostEngine:
    def __init__(self):
        self.serial_port = None
        self.is_running = False
        self.connection_mode = ConnectionMode.ONE_SIDE
        self.message_queue = queue.Queue()
        self.receive_thread = None
        self.order_manager = SampleOrderManager()
        
        self.ack_received_event = threading.Event()
        self.nak_received_event = threading.Event()
        
        self.frames_received = 0
        self.frames_sent = 0
        self.checksum_errors = 0
        self.query_count = 0
        self.orders_sent = 0
        self.rx_session_active = False
        self.last_received_fn = None

    def connect(self, port, baudrate=9600, bytesize=8, parity='E', stopbits=1, timeout=1):
        try:
            parity_map = {'N': serial.PARITY_NONE, 'E': serial.PARITY_EVEN, 'O': serial.PARITY_ODD}
            self.serial_port = serial.Serial(
                port=port, baudrate=baudrate, bytesize=bytesize,
                parity=parity_map.get(parity, serial.PARITY_EVEN),
                stopbits=stopbits, timeout=timeout
            )
            return True
        except Exception as e:
            return False

    def disconnect(self):
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.close()

    def extract_frames(self, buffer):
        frames = []
        while True:
            stx_pos = buffer.find(ASTMControlChars.STX)
            if stx_pos == -1:
                for i in range(len(buffer)):
                    char = buffer[i:i+1]
                    if char in [ASTMControlChars.ENQ, ASTMControlChars.ACK, ASTMControlChars.NAK, ASTMControlChars.EOT]:
                        frames.append({'type': 'CONTROL', 'char': char})
                return frames, b''
            
            if stx_pos > 0:
                pre_stx = buffer[:stx_pos]
                for i in range(len(pre_stx)):
                    char = pre_stx[i:i+1]
                    if char in [ASTMControlChars.ENQ, ASTMControlChars.ACK, ASTMControlChars.NAK, ASTMControlChars.EOT]:
                        frames.append({'type': 'CONTROL', 'char': char})
                buffer = buffer[stx_pos:]
                stx_pos = 0

            etx_pos = buffer.find(ASTMControlChars.ETX, stx_pos)
            etb_pos = buffer.find(ASTMControlChars.ETB, stx_pos)
            
            term_pos = -1
            if etx_pos != -1 and etb_pos != -1: term_pos = min(etx_pos, etb_pos)
            elif etx_pos != -1: term_pos = etx_pos
            elif etb_pos != -1: term_pos = etb_pos
            
            if term_pos == -1: return frames, buffer[stx_pos:]
            if len(buffer) < term_pos + 3: return frames, buffer[stx_pos:]

            raw_frame = buffer[stx_pos:term_pos+3]
            frame_body = buffer[stx_pos+1:term_pos+1]
            recv_checksum = buffer[term_pos+1:term_pos+3].decode('ascii', errors='replace')
            
            fn = chr(frame_body[0]) if len(frame_body) > 0 else ''
            text = frame_body[1:-1].decode('ascii', errors='replace')
            
            computed_checksum = calculate_checksum(frame_body).decode('ascii')
            checksum_ok = (computed_checksum == recv_checksum)

            frames.append({
                'type': 'FRAME', 'fn': fn, 'text': text, 'raw': raw_frame,
                'checksum_ok': checksum_ok, 'computed_checksum': computed_checksum, 'recv_checksum': recv_checksum
            })

            buffer = buffer[term_pos+3:]
            while buffer.startswith(ASTMControlChars.CR) or buffer.startswith(ASTMControlChars.LF):
                buffer = buffer[1:]

    def receive_data(self):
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
                                if frame['char'] == ASTMControlChars.ACK: self.ack_received_event.set()
                                elif frame['char'] == ASTMControlChars.NAK: self.nak_received_event.set()
                            self.message_queue.put(frame)
                time.sleep(0.01)
            except Exception:
                time.sleep(0.1)

    def start(self):
        self.is_running = True
        self.receive_thread = threading.Thread(target=self.receive_data, daemon=True)
        self.receive_thread.start()

    def stop(self):
        self.is_running = False
        if self.receive_thread: self.receive_thread.join(timeout=1)

    def send_control_char(self, char):
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.write(char)
            return True
        return False

    def send_frame(self, fn, text):
        if not self.serial_port or not self.serial_port.is_open: return False
        if not text.endswith('\r'): text += '\r'
        frame_body = str(fn).encode() + text.encode() + ASTMControlChars.ETX
        checksum = calculate_checksum(frame_body)
        full_frame = ASTMControlChars.STX + frame_body + checksum + ASTMControlChars.CR + ASTMControlChars.LF
        self.serial_port.write(full_frame)
        self.frames_sent += 1
        return True

    def wait_for_ack(self, timeout=5):
        start_time = time.time()
        while time.time() - start_time < timeout:
            if self.ack_received_event.is_set():
                self.ack_received_event.clear()
                return True
            if self.nak_received_event.is_set():
                self.nak_received_event.clear()
                return False
            time.sleep(0.05)
        return False

    def build_order_message(self, sample_id, test_codes):
        if not test_codes:
            return [
                f"H|\\^&|||Host|||||||",
                f"P|1|||||||U",
                f"O|1|{sample_id}||||||||||||||02",
                f"L|1|F"
            ]
        else:
            test_string = '\\'.join([f"^^^{code}" for code in test_codes])
            return [
                f"H|\\^&|||Host|||||||",
                f"P|1|{sample_id}||||||U",
                f"O|1|{sample_id}||{test_string}||||||||||||02",
                f"L|1|F"
            ]

    def send_order_response(self, sample_id, test_codes):
        try:
            self.ack_received_event.clear()
            self.nak_received_event.clear()
            
            self.send_control_char(ASTMControlChars.ENQ)
            if not self.wait_for_ack(): return False
            
            records = self.build_order_message(sample_id, test_codes)
            for i, record in enumerate(records):
                fn = (i + 1) % 8
                self.send_frame(fn, record)
                if not self.wait_for_ack(): return False
                
            self.send_control_char(ASTMControlChars.EOT)
            self.orders_sent += 1
            return True
        except Exception:
            return False

# --- ANALYZER SIMULATOR ENGINE ---

class AnalyzerEngine(LISHostEngine):
    """Inherits basic ASTM handling from LISHostEngine but implements Analyzer logic"""
    def __init__(self):
        super().__init__()
        # Analyzer specific stats
        self.results_sent = 0
        self.queries_sent = 0

    def send_results(self, sample_id, results_list):
        """
        results_list: list of tuples (test_code, value, unit)
        e.g. [('GLU', '105', 'mg/dL'), ('UREA', '40', 'mg/dL')]
        """
        try:
            self.ack_received_event.clear()
            self.send_control_char(ASTMControlChars.ENQ)
            if not self.wait_for_ack(): return False

            timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            
            # Header
            self.send_frame(1, f"H|\\^&|||CA270|||||||||{timestamp}")
            if not self.wait_for_ack(): return False
            
            # Patient
            self.send_frame(2, f"P|1|{sample_id}||||||U")
            if not self.wait_for_ack(): return False
            
            # Order (Dummy for result upload)
            test_str = "\\".join([f"^^^{r[0]}" for r in results_list])
            self.send_frame(3, f"O|1|{sample_id}||{test_str}||||||||||||02")
            if not self.wait_for_ack(): return False
            
            # Results
            for i, (code, val, unit) in enumerate(results_list):
                fn = (i + 4) % 8 # Start from 4
                if fn == 0: fn = 1 # Avoid 0 if needed, but CA270 uses 0-7 cycling usually
                
                # CA270 Result format approximation
                # R|seq|^^^code|val|unit||N||F||||time
                self.send_frame(fn, f"R|{i+1}|^^^{code}|{val}|{unit}||N||F||||{timestamp}")
                if not self.wait_for_ack(): return False
                
            # Terminator
            last_fn = (len(results_list) + 4) % 8
            self.send_frame(last_fn, "L|1|N")
            if not self.wait_for_ack(): return False
            
            self.send_control_char(ASTMControlChars.EOT)
            self.results_sent += 1
            return True
        except Exception:
            return False

    def send_query(self, sample_id):
        try:
            self.ack_received_event.clear()
            self.send_control_char(ASTMControlChars.ENQ)
            if not self.wait_for_ack(): return False
            
            timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            self.send_frame(1, f"H|\\^&|||CA270|||||||||{timestamp}")
            if not self.wait_for_ack(): return False
            
            self.send_frame(2, f"Q|1|^{sample_id}||ALL||||||||O")
            if not self.wait_for_ack(): return False
            
            self.send_frame(3, "L|1|N")
            if not self.wait_for_ack(): return False
            
            self.send_control_char(ASTMControlChars.EOT)
            self.queries_sent += 1
            return True
        except Exception:
            return False

# --- UNIFIED GUI ---

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

class CA270UnifiedApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("CA270 Unified Tool (Host & Analyzer)")
        self.geometry("1200x800")
        
        self.tabview = ctk.CTkTabview(self)
        self.tabview.pack(fill="both", expand=True, padx=10, pady=10)
        
        self.tab_host = self.tabview.add("LIS Host (PC)")
        self.tab_analyzer = self.tabview.add("Analyzer Simulator")
        
        # Initialize Engines
        self.host_engine = LISHostEngine()
        self.analyzer_engine = AnalyzerEngine()
        
        self.setup_host_tab()
        self.setup_analyzer_tab()
        
        # Start UI Loop
        self.update_host_ui()
        self.update_analyzer_ui()

    # --- HOST TAB SETUP ---
    def setup_host_tab(self):
        # Sidebar for Host
        sidebar = ctk.CTkFrame(self.tab_host, width=200)
        sidebar.pack(side="left", fill="y", padx=5, pady=5)
        
        ctk.CTkLabel(sidebar, text="HOST SETTINGS", font=("Arial", 16, "bold")).pack(pady=10)
        
        # Port Selection
        self.host_port_var = ctk.StringVar()
        self.host_port_menu = ctk.CTkOptionMenu(sidebar, variable=self.host_port_var, values=get_available_ports() or ["No Ports"])
        self.host_port_menu.pack(pady=5, padx=10, fill="x")
        ctk.CTkButton(sidebar, text="Refresh Ports", command=lambda: self.refresh_ports(self.host_port_menu, self.host_port_var)).pack(pady=5)
        
        # Connect Button
        self.host_conn_btn = ctk.CTkButton(sidebar, text="CONNECT", fg_color="green", command=self.toggle_host_connection)
        self.host_conn_btn.pack(pady=20, padx=10, fill="x")
        
        # Mode
        self.host_mode_var = ctk.StringVar(value=ConnectionMode.ONE_SIDE.value)
        ctk.CTkSwitch(sidebar, text="Two Side Mode", variable=self.host_mode_var, onvalue=ConnectionMode.TWO_SIDE.value, offvalue=ConnectionMode.ONE_SIDE.value, command=self.update_host_mode).pack(pady=10)
        
        # Main Area
        main = ctk.CTkFrame(self.tab_host)
        main.pack(side="right", fill="both", expand=True, padx=5, pady=5)
        
        # Orders
        order_frame = ctk.CTkFrame(main)
        order_frame.pack(fill="x", pady=5)
        ctk.CTkLabel(order_frame, text="Sample ID:").pack(side="left", padx=5)
        self.host_sid_entry = ctk.CTkEntry(order_frame, width=100)
        self.host_sid_entry.pack(side="left", padx=5)
        ctk.CTkLabel(order_frame, text="Tests:").pack(side="left", padx=5)
        self.host_tests_entry = ctk.CTkEntry(order_frame, width=150, placeholder_text="GLU,UREA")
        self.host_tests_entry.pack(side="left", padx=5)
        ctk.CTkButton(order_frame, text="Add Order", width=80, command=self.host_add_order).pack(side="left", padx=5)
        ctk.CTkButton(order_frame, text="Clear Orders", width=80, fg_color="red", command=self.host_clear_orders).pack(side="left", padx=5)
        
        # Log
        self.host_log = ctk.CTkTextbox(main, font=("Consolas", 12))
        self.host_log.pack(fill="both", expand=True, pady=5)
        ctk.CTkButton(main, text="Clear Log", command=lambda: self.host_log.delete("0.0", "end")).pack(anchor="e")

    # --- ANALYZER TAB SETUP ---
    def setup_analyzer_tab(self):
        sidebar = ctk.CTkFrame(self.tab_analyzer, width=200)
        sidebar.pack(side="left", fill="y", padx=5, pady=5)
        
        ctk.CTkLabel(sidebar, text="ANALYZER SETTINGS", font=("Arial", 16, "bold")).pack(pady=10)
        
        self.ana_port_var = ctk.StringVar()
        self.ana_port_menu = ctk.CTkOptionMenu(sidebar, variable=self.ana_port_var, values=get_available_ports() or ["No Ports"])
        self.ana_port_menu.pack(pady=5, padx=10, fill="x")
        ctk.CTkButton(sidebar, text="Refresh Ports", command=lambda: self.refresh_ports(self.ana_port_menu, self.ana_port_var)).pack(pady=5)
        
        self.ana_conn_btn = ctk.CTkButton(sidebar, text="CONNECT", fg_color="green", command=self.toggle_analyzer_connection)
        self.ana_conn_btn.pack(pady=20, padx=10, fill="x")
        
        # Actions
        ctk.CTkLabel(sidebar, text="ACTIONS", font=("Arial", 14, "bold")).pack(pady=(20,5))
        
        self.ana_sid_entry = ctk.CTkEntry(sidebar, placeholder_text="Sample ID")
        self.ana_sid_entry.pack(pady=5, padx=10, fill="x")
        
        ctk.CTkButton(sidebar, text="Send Query (Ask)", command=self.analyzer_send_query).pack(pady=5, padx=10, fill="x")
        ctk.CTkButton(sidebar, text="Send Result (Upload)", command=self.analyzer_send_result).pack(pady=5, padx=10, fill="x")
        
        # Main Area
        main = ctk.CTkFrame(self.tab_analyzer)
        main.pack(side="right", fill="both", expand=True, padx=5, pady=5)
        
        self.ana_log = ctk.CTkTextbox(main, font=("Consolas", 12))
        self.ana_log.pack(fill="both", expand=True, pady=5)
        ctk.CTkButton(main, text="Clear Log", command=lambda: self.ana_log.delete("0.0", "end")).pack(anchor="e")

    # --- SHARED METHODS ---
    def refresh_ports(self, menu, var):
        ports = get_available_ports()
        menu.configure(values=ports or ["No Ports"])
        if ports: var.set(ports[0])
        else: var.set("No Ports")

    def log(self, textbox, msg, tag="INFO"):
        ts = datetime.now().strftime("%H:%M:%S")
        textbox.insert("end", f"[{ts}] [{tag}] {msg}\n")
        textbox.see("end")

    # --- HOST LOGIC ---
    def toggle_host_connection(self):
        if self.host_engine.is_running:
            self.host_engine.stop()
            self.host_engine.disconnect()
            self.host_conn_btn.configure(text="CONNECT", fg_color="green")
            self.log(self.host_log, "Disconnected")
        else:
            port = self.host_port_var.get()
            if self.host_engine.connect(port):
                self.host_engine.start()
                self.host_conn_btn.configure(text="DISCONNECT", fg_color="red")
                self.log(self.host_log, f"Connected to {port}")
            else:
                messagebox.showerror("Error", "Failed to connect Host")

    def update_host_mode(self):
        self.host_engine.connection_mode = ConnectionMode(self.host_mode_var.get())
        self.log(self.host_log, f"Mode changed to: {self.host_mode_var.get()}")

    def host_add_order(self):
        sid = self.host_sid_entry.get().strip()
        tests = self.host_tests_entry.get().strip()
        if sid:
            self.host_engine.order_manager.add_order(sid, tests)
            self.log(self.host_log, f"Order Added: {sid} -> {tests}")
            self.host_sid_entry.delete(0, "end")
            self.host_tests_entry.delete(0, "end")

    def host_clear_orders(self):
        if messagebox.askyesno("Confirm", "Clear all orders?"):
            self.host_engine.order_manager.clear_all()
            self.log(self.host_log, "All orders cleared")

    def update_host_ui(self):
        try:
            while not self.host_engine.message_queue.empty():
                item = self.host_engine.message_queue.get_nowait()
                if item['type'] == 'CONTROL':
                    char = item['char']
                    name = CONTROL_NAME_MAP.get(char, "UNK")
                    self.log(self.host_log, f"RX {name}", "RX")
                    
                    if char == ASTMControlChars.ENQ:
                        self.host_engine.send_control_char(ASTMControlChars.ACK)
                        self.log(self.host_log, "TX ACK (Auto)", "TX")
                        self.host_engine.rx_session_active = True
                        self.host_engine.last_received_fn = None
                    elif char == ASTMControlChars.EOT:
                        self.host_engine.rx_session_active = False
                        self.log(self.host_log, "Session Ended", "INFO")
                        
                elif item['type'] == 'FRAME':
                    fn = item['fn']
                    text = item['text']
                    if item['checksum_ok']:
                        if self.host_engine.last_received_fn == fn:
                            self.host_engine.send_control_char(ASTMControlChars.ACK)
                        else:
                            self.host_engine.last_received_fn = fn
                            self.host_engine.send_control_char(ASTMControlChars.ACK)
                            self.log(self.host_log, f"RX Frame {fn}: {text}", "RX")
                            
                            # Query Detection
                            if self.host_engine.connection_mode == ConnectionMode.TWO_SIDE and "Q|" in text:
                                parts = text.split('|')
                                if len(parts) >= 3:
                                    sid = parts[2].strip().replace('^', '') # Clean ID
                                    self.log(self.host_log, f"Query for {sid}", "QUERY")
                                    
                                    # Schedule Response
                                    if self.host_engine.order_manager.has_order(sid):
                                        tests = self.host_engine.order_manager.get_order(sid)
                                        threading.Thread(target=self.host_send_response, args=(sid, tests), daemon=True).start()
                                    else:
                                        self.log(self.host_log, f"No order for {sid}, sending empty", "WARN")
                                        threading.Thread(target=self.host_send_response, args=(sid, []), daemon=True).start()
                    else:
                        self.host_engine.send_control_char(ASTMControlChars.NAK)
                        self.log(self.host_log, f"Checksum Error Frame {fn}", "ERR")
        except queue.Empty:
            pass
        self.after(100, self.update_host_ui)

    def host_send_response(self, sid, tests):
        time.sleep(1)
        self.log(self.host_log, f"Sending Order Response for {sid}...", "TX")
        if self.host_engine.send_order_response(sid, tests):
            self.log(self.host_log, "Order Response Sent", "SUCCESS")
        else:
            self.log(self.host_log, "Order Response Failed", "FAIL")

    # --- ANALYZER LOGIC ---
    def toggle_analyzer_connection(self):
        if self.analyzer_engine.is_running:
            self.analyzer_engine.stop()
            self.analyzer_engine.disconnect()
            self.ana_conn_btn.configure(text="CONNECT", fg_color="green")
            self.log(self.ana_log, "Disconnected")
        else:
            port = self.ana_port_var.get()
            if self.analyzer_engine.connect(port):
                self.analyzer_engine.start()
                self.ana_conn_btn.configure(text="DISCONNECT", fg_color="red")
                self.log(self.ana_log, f"Connected to {port}")
            else:
                messagebox.showerror("Error", "Failed to connect Analyzer")

    def analyzer_send_query(self):
        sid = self.ana_sid_entry.get().strip()
        if not sid: return
        threading.Thread(target=self.run_analyzer_task, args=(self.analyzer_engine.send_query, sid), daemon=True).start()

    def analyzer_send_result(self):
        sid = self.ana_sid_entry.get().strip()
        if not sid: return
        # Dummy results
        results = [('GLU', '100', 'mg/dL'), ('UREA', '40', 'mg/dL')]
        threading.Thread(target=self.run_analyzer_task, args=(self.analyzer_engine.send_results, sid, results), daemon=True).start()

    def run_analyzer_task(self, func, *args):
        self.log(self.ana_log, "Starting Transmission...", "INFO")
        if func(*args):
            self.log(self.ana_log, "Transmission Completed", "SUCCESS")
        else:
            self.log(self.ana_log, "Transmission Failed", "FAIL")

    def update_analyzer_ui(self):
        try:
            while not self.analyzer_engine.message_queue.empty():
                item = self.analyzer_engine.message_queue.get_nowait()
                if item['type'] == 'CONTROL':
                    self.log(self.ana_log, f"RX {CONTROL_NAME_MAP.get(item['char'])}", "RX")
                    if item['char'] == ASTMControlChars.ENQ:
                        self.analyzer_engine.send_control_char(ASTMControlChars.ACK)
                        self.log(self.ana_log, "TX ACK (Auto)", "TX")
                elif item['type'] == 'FRAME':
                    self.analyzer_engine.send_control_char(ASTMControlChars.ACK)
                    self.log(self.ana_log, f"RX Frame {item['fn']}: {item['text']}", "RX")
        except queue.Empty:
            pass
        self.after(100, self.update_analyzer_ui)

if __name__ == "__main__":
    app = CA270UnifiedApp()
    app.mainloop()
