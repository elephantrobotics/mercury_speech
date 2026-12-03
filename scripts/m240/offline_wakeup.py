import json
import queue
import struct
import threading

import serial
from serial.tools.list_ports import comports


def control_port(legacy_port=None):
    ports = list(comports())

    def hub(port):
        return port.location.split(':')[0].rpartition('.')[0]

    # The M2 exposes its audio port and WCH control bridge on the same USB hub.
    hubs = {hub(p) for p in ports if (p.vid, p.pid) == (0x2208, 0x0001) and p.location}
    if not hubs and legacy_port is not None:
        return legacy_port
    controls = [p.device for p in ports if (p.vid, p.pid) == (0x1a86, 0x55d4)
                and p.location and hub(p) in hubs]
    if len(controls) != 1:
        raise serial.SerialException("Could not identify one M2 control port; specify port explicitly.")
    return controls[0]


class OfflineWakeup:
    def __init__(self, port=None, baudrate=115200, timeout=1):
        """
        初始化 OfflineWakeup 类，用于通过串口通信实现离线唤醒功能。

        :param port: auto-detect the M2 control port, falling back to /dev/ttyACM4
        :param baudrate: 串口通信的波特率，默认值为 115200
        :param timeout: 串口通信的超时时间（秒），默认值为 1 秒
        """
        self.port = control_port('/dev/ttyACM4') if port is None else port
        self.baudrate = baudrate
        self.timeout = timeout
        self.ser = None
        self.events = queue.Queue()

        # 初始化串口
        try:
            self.ser = serial.Serial(
                port=self.port,                 # 串口设备
                baudrate=self.baudrate,         # 波特率 115200
                bytesize=serial.EIGHTBITS,      # 数据位 8
                parity=serial.PARITY_NONE,      # 奇偶校验 无
                stopbits=serial.STOPBITS_ONE,   # 停止位 1
                timeout=self.timeout            # 读取超时时间
            )
            if self.ser.is_open:
                print(f"Serial port {self.port} initialized successfully with baudrate {self.baudrate}.")        
            self.running = True  # 控制线程的运行状态
            self.thread = threading.Thread(target=self._listen_serial) # 线程监听离线唤醒词
            self.thread.start()
        except serial.SerialException as e:
            print(f"Failed to initialize serial port: {e}")
            raise

    def _listen_serial(self):
        """
        解析串口数据，寻找唤醒的 JSON 数据。
        """
        buffer = bytearray()
        while self.running:
            try:
                buffer.extend(self.ser.read(self.ser.in_waiting or 1))
                while len(buffer) >= 7:
                    start = buffer.find(b'\xa5\x01')
                    if start < 0:
                        del buffer[:-1]
                        break
                    del buffer[:start]
                    if len(buffer) < 7:
                        break
                    kind, length, msg_id = struct.unpack_from('<BHH', buffer, 2)
                    if length > 10232:
                        del buffer[:1]
                        continue
                    end = 8 + length
                    if len(buffer) < end:
                        break
                    if sum(buffer[:end]) & 0xff:
                        del buffer[:1]
                        continue
                    payload = bytes(buffer[7:end - 1])
                    del buffer[:end]
                    if kind == 0x01 and payload == b'\xa5\x00\x00\x00':
                        ack = struct.pack('<BBBHH', 0xa5, 1, 0xff, 4, msg_id) + payload
                        self.ser.write(ack + bytes([(-sum(ack)) & 0xff]))
                    elif kind == 0x04:
                        try:
                            event = json.loads(payload.decode('utf-8'))
                        except ValueError:
                            continue
                        if isinstance(event, dict) and event.get('type') == 'aiui_event':
                            self.events.put(event)
            except serial.SerialException as e:
                if self.running:
                    print(f"Error reading serial data: {e}")
                break

    def get_wakeup_info(self):
        try:
            return self.events.get_nowait()
        except queue.Empty:
            return None

    def close_serial(self):
        """
        关闭串口连接。
        """
        self.running = False
        if self.thread.is_alive():
            self.ser.cancel_read()
        self.thread.join()
        self.ser.close()
