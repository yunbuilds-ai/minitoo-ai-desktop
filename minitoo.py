"""MiniToo LCD transport and photo framing for Windows."""
from contextlib import contextmanager
from io import BytesIO
import select
import socket
from struct import pack
from time import monotonic, sleep

IMAGE_COMMAND = 0x8B
CHUNK_SIZE = 256
CHUNK_RESEND_LIMIT = 6
MAX_JPEG_BYTES = 4350
MAX_FRAME_BUFFER = 32768
READY = bytes.fromhex("04 8b 55 00 01")
RESEND = bytes.fromhex("04 8b 55 01")
FINAL_ACK = bytes.fromhex("04 bd 55 13 01 05 00")


class DisplayError(RuntimeError):
    pass


class UnconfirmedImage(DisplayError):
    """The device had requested chunks, but the transaction did not complete."""


class DisplayImageError(DisplayError):
    """A local image cannot be encoded within the validated transport budget."""


def packet(command, body=b""):
    data = pack("<HB", len(body) + 3, command) + body
    return b"\x01" + data + pack("<H", sum(data) & 0xFFFF) + b"\x02"


def lcd_payload(image):
    if image.size != (160, 128):
        raise DisplayImageError("Expected a 160x128 landscape image")
    pixels = image.convert("RGB")
    # Keep the same 160×128 JPEG framing. Smaller images reduce RF chunk load.
    for quality in (84, 76, 68, 59, 50, 42, 32, 22, 12):
        with BytesIO() as buffer:
            pixels.save(buffer, "JPEG", quality=quality, optimize=True)
            jpeg = buffer.getvalue()
        if len(jpeg) <= MAX_JPEG_BYTES:
            return bytes.fromhex("23 01 00 00 08 0a 01") + pack(">I", len(jpeg)) + jpeg
    raise DisplayImageError("Image exceeds the validated JPEG payload limit")


class FrameReader:
    """All bytes on this socket pass through one bounded stream parser."""
    def __init__(self, read):
        self.read = read
        self.buffer = bytearray()
        self.offset = 0

    @property
    def received(self):
        return self.offset + len(self.buffer)

    def take(self, count):
        del self.buffer[:count]
        self.offset += count

    def append(self, response):
        if len(self.buffer) + len(response) > MAX_FRAME_BUFFER:
            raise DisplayError("RFCOMM receive buffer limit")
        self.buffer.extend(response)

    def buffered(self):
        while self.buffer:
            start = self.buffer.find(b"\x01")
            self.take(len(self.buffer) if start < 0 else start)
            if len(self.buffer) < 3:
                return None
            declared = int.from_bytes(self.buffer[1:3], "little")
            if not 3 <= declared <= 512:
                self.take(1)
                continue
            length = declared + 4
            if len(self.buffer) < length:
                return None
            candidate = self.buffer[:length]
            expected = int.from_bytes(candidate[-3:-1], "little")
            if candidate[-1] == 2 and sum(candidate[1:-3]) & 0xFFFF == expected:
                offset = self.offset
                self.take(length)
                return offset, bytes(candidate[3:-3])
            self.take(1)
        return None

    def next(self, deadline):
        while monotonic() < deadline:
            if frame := self.buffered():
                return frame
            response = self.read(max(0, deadline - monotonic()))
            if not response:
                return None
            self.append(response)
        return None

    def collect(self, poll):
        for _ in range(16):
            response = poll()
            if not response:
                return
            self.append(response)
        raise DisplayError("RFCOMM receive burst limit")


@contextmanager
def rfcomm_pipe(address, log):
    with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM) as connection:
        connection.settimeout(10)
        mac = ":".join(address[index:index + 2] for index in range(0, 12, 2))
        connection.connect((mac, 1))
        log("rfcomm_connected", channel=1)

        def write(data):
            connection.settimeout(10)
            connection.sendall(data)

        def read(timeout):
            connection.settimeout(timeout)
            try:
                data = connection.recv(2048)
            except (TimeoutError, BlockingIOError):
                return b""
            if not data:
                raise DisplayError("RFCOMM socket closed by peer")
            return data

        def poll():
            readable, _, errors = select.select([connection], [], [connection], 0)
            if errors:
                raise DisplayError("RFCOMM socket reported an error")
            return read(0) if readable else b""

        yield write, read, poll


class Display:
    def __init__(self, write, read, log, pace=0.060, poll=lambda: b""):
        self.write = write
        self.reader = FrameReader(read)
        self.log = log
        self.pace = pace
        self.poll = poll
        self.next_start = 0

    def observe(self, body, phase):
        if body.startswith(b"\x04\xf7\x55"):
            self.log("heartbeat", phase=phase)
        elif body == FINAL_ACK or body == READY or body.startswith(RESEND):
            self.log("unmatched_image_reply", phase=phase)
        elif len(body) >= 2 and body[0] == 4:
            self.log("response", opcode=body[1], phase=phase)

    def health(self):
        self.reader.collect(self.poll)
        while frame := self.reader.buffered():
            self.observe(frame[1], "idle")

    def upload(self, image):
        payload = lcd_payload(image)
        size = pack("<I", len(payload))
        chunks = [
            packet(IMAGE_COMMAND, b"\x01" + size + pack("<H", index // CHUNK_SIZE)
                   + payload[index:index + CHUNK_SIZE])
            for index in range(0, len(payload), CHUNK_SIZE)
        ]
        start = packet(IMAGE_COMMAND, b"\x00" + size)
        # Allow the previous completion to settle without touching the audio link.
        if (remaining := self.next_start - monotonic()) > 0:
            sleep(remaining)
        self.health()
        start_floor = self.reader.received
        self.log("image_start", payload_bytes=len(payload), chunks=len(chunks))
        self.write(start)
        sent = set()
        retries = {}
        ready = False
        ack_floor = None
        finish_by = monotonic() + 45
        deadline = monotonic() + 8
        while (frame := self.reader.next(deadline)) is not None:
            offset, body = frame
            if offset < start_floor:
                self.observe(body, "before_start")
                continue
            if body == FINAL_ACK and ack_floor is not None and offset >= ack_floor:
                self.log("image_ack", chunks=len(chunks))
                self.next_start = monotonic() + 0.5
                return
            if body == READY and not ready:
                ready = True
                self.log("image_ready")
                indices = range(len(chunks))
            elif ready and body.startswith(RESEND) and len(body) == 6:
                index = int.from_bytes(body[4:6], "little")
                if index >= len(chunks):
                    raise DisplayError("MiniToo requested an out-of-range image chunk")
                retries[index] = retries.get(index, 0) + 1
                if retries[index] > CHUNK_RESEND_LIMIT:
                    raise UnconfirmedImage("MiniToo exceeded the image chunk resend limit")
                self.log("image_resend", chunk=index, attempt=retries[index])
                indices = (index,)
            else:
                self.observe(body, "await_ack" if ready else "await_ready")
                continue
            self.log("image_request", count=len(indices))
            for index in indices:
                if monotonic() >= finish_by:
                    raise DisplayError("MiniToo image transfer exceeded its time budget")
                # Snapshot pending bytes before a write that can enable completion.
                # A coalesced reply received before the write cannot commit it.
                if ack_floor is None and index not in sent and len(sent) == len(chunks) - 1:
                    self.reader.collect(self.poll)
                    ack_floor = self.reader.received
                self.write(chunks[index])
                sent.add(index)
                sleep(self.pace)
            deadline = min(finish_by, monotonic() + 12)
        if not ready:
            raise DisplayError("No MiniToo image request after START")
        raise UnconfirmedImage(f"MiniToo final ACK missing after {len(sent)}/{len(chunks)} chunks")
