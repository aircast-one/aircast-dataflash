from fakes import Clock
from link import BLOCK, START, Link, frames, mavlink


def packed(message, component=1):
    wire = mavlink.MAVLink(None, srcSystem=1, srcComponent=component)
    return bytes(message.pack(wire))


def heartbeat(armed=False):
    return mavlink.MAVLink_heartbeat_message(2, 3, 128 if armed else 0, 0, 3, 3)


def test_several_frames_in_one_message_are_split():
    one, two = packed(heartbeat()), packed(mavlink.MAVLink_log_entry_message(1, 1, 1, 0, 5))
    assert list(frames(one + two)) == [one, two]


def test_a_log_block_is_read_with_the_zeros_mavlink_cuts_off():
    link, seen = Link(Clock()), []
    link.listeners[BLOCK] = lambda number, data: seen.append((number, data))
    content = b"\xa3\x95" + bytes(198)
    link.hear(packed(mavlink.MAVLink_remote_log_data_block_message(1, 194, 7, content), 155))
    assert seen == [(7, content)]


def test_the_vehicle_and_its_logging_health_are_followed():
    link = Link(Clock())
    link.hear(packed(heartbeat(armed=True)))
    bit = mavlink.MAV_SYS_STATUS_LOGGING
    link.hear(packed(mavlink.MAVLink_sys_status_message(bit, bit, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)))
    assert (link.live().armed, link.live().healthy) == (True, False)
    link.clock.time += 6
    assert link.live() is None


def test_the_answers_go_to_the_logger_from_our_own_address():
    link, sent = Link(Clock()), []
    link.hear(packed(heartbeat()))
    link.socket = type("Socket", (), {"send": lambda self, data: sent.append(data)})()
    link.status_of_block(START)
    answer = mavlink.MAVLink(None).decode(bytearray(sent[0]))
    assert (answer.get_srcComponent(), answer.target_component, answer.seqno, answer.status) == (194, 155, START, 1)


def test_a_changed_setting_counts_only_after_a_restart():
    link = Link(Clock())

    def hear(message):
        link.hear(packed(message))

    def backend(value):
        hear(mavlink.MAVLink_param_value_message(b"LOG_BACKEND_TYPE", value, 9, 1370, 5))

    def uptime(seconds):
        hear(mavlink.MAVLink_global_position_int_message(seconds * 1000, 0, 0, 0, 0, 0, 0, 0, 0))

    hear(heartbeat())
    uptime(100)
    backend(1)
    backend(3)
    uptime(101)
    assert (link.running, link.params["LOG_BACKEND_TYPE"]) == (1, 3)
    uptime(4)
    assert (link.running, link.params) == (None, {})
    backend(3)
    assert link.running == 3
