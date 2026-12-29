from link import START, STOP, Vehicle, mavlink


class Clock:
    def __init__(self):
        self.time = 1000.0

    def __call__(self):
        return self.time


class FakeLink:
    def __init__(self, clock):
        self.clock = clock
        self.vehicle = Vehicle(1, 2, True, False, clock(), True)
        self.params = {"LOG_BACKEND_TYPE": 3.0, "LOG_BITMASK": 180222.0}
        self.running = 3
        self.restarted = 0
        self.unreachable = False
        self.acks, self.sent, self.spoken, self.asked = [], [], [], []
        self.answer = lambda message: None

    def live(self):
        return self.vehicle if self.vehicle and self.clock() - self.vehicle.heard < 5 else None

    def status_of_block(self, number):
        self.acks.append({START: "start", STOP: "stop"}.get(number, number))

    def send(self, message):
        self.sent.append(message)
        self.answer(message)

    def say(self, text):
        self.spoken.append(text)

    def ask_param(self, name):
        self.asked.append(name)


def entry(number, size, count, written=0):
    return mavlink.MAVLink_log_entry_message(number, count, count, written, size)


def data(number, offset, chunk):
    return mavlink.MAVLink_log_data_message(number, offset, len(chunk), chunk.ljust(90, b"\0"))


def library(folder, cap=10**9, free=10**12):
    from library import Library

    return Library(folder, lambda: cap, lambda path: free)
