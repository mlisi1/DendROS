"""`/rosout` as console lines: shared by `dendros rosout` (live subscription) and
`dendros log <bag>` (read from a rosbag).

Every ROS 2 node also publishes what it logs on /rosout as rcl_interfaces/msg/Log (stamp,
level, logger name, msg, ...), so the log of a running system can be read without having
launched it, and a recorded bag carries it too. `format_log()` turns one message into the
lines a `ros2 launch` console shows for it — `[tag] [LEVEL] [sec.nsec] [logger]: msg`, in
rcutils' severity color, one line per message line — so it goes through the normal
colorization pipeline (lib/line_colorizer.py) unchanged: node identity, badges, focus/mute.

There is no launch process tag on /rosout, so the leading `[tag]` is derived from the logger
name (`make_tagger()`): `ns.talker` (node /ns/talker) -> `ns/talker`, and a child logger
`talker.planner` -> `talker` when only the node is in the config.

Pure formatting is unit-tested; subscribe()/read_bag() import rclpy/rosbag2_py lazily and are
covered by manual testing (and a bag round-trip test when ROS is sourced).
"""

import os
import queue
import threading

from lib.config_loader import resolve_node

LEVEL_NAMES = {10: 'DEBUG', 20: 'INFO', 30: 'WARN', 40: 'ERROR', 50: 'FATAL'}
_SEVERITY_SGR = {'DEBUG': '32', 'WARN': '33', 'ERROR': '31', 'FATAL': '31'}
BAG_EXTENSIONS = ('.mcap', '.db3')


def level_name(level):
    """Log.level (10/20/30/40/50) -> 'INFO' etc.; an unknown value -> the nearest lower one."""
    if level in LEVEL_NAMES:
        return LEVEL_NAMES[level]
    known = [k for k in sorted(LEVEL_NAMES) if k <= level]
    return LEVEL_NAMES[known[-1]] if known else 'DEBUG'


def make_tagger(color_map, tag_map=None):
    """-> tag(logger_name): the `[tag]` a /rosout logger is shown under. The whole name with
    `.` as `/` (a namespaced node's logger `ns.talker` is node /ns/talker), unless only a
    shorter leading part of it is in the config: then that part, so a child logger
    (`talker.planner`) keeps its node's color and badge. Cached per name."""
    tag_map = tag_map or {}
    cache = {}

    def tag(name):
        if name in cache:
            return cache[name]
        parts = [p for p in name.lstrip('/').split('.') if p] or ['rosout']
        full = '/'.join(parts)
        result = full
        if resolve_node(full, color_map, tag_map)[0] is None:
            for k in range(len(parts) - 1, 0, -1):
                candidate = '/'.join(parts[:k])
                if resolve_node(candidate, color_map, tag_map)[0] is not None:
                    result = candidate
                    break
        cache[name] = result
        return result
    return tag


def format_log(tag, level, sec, nanosec, name, msg):
    """One /rosout message -> the console lines it stands for (a multi-line message gives
    several, each with the `[tag] ` prefix and the severity color, as launch prints them)."""
    lvl = level_name(level)
    sgr = _SEVERITY_SGR.get(lvl)
    lines = (msg or '').split('\n') or ['']
    out = []
    for i, text in enumerate(lines):
        body = f'[{lvl}] [{sec}.{nanosec:09d}] [{name}]: {text}' if i == 0 else text
        if sgr:
            body = f'\033[{sgr}m{body}\033[0m'
        out.append(f'[{tag}] {body}')
    return out


def format_msg(msg, tagger):
    """rcl_interfaces/msg/Log -> console lines (see format_log)."""
    return format_log(tagger(msg.name), msg.level, msg.stamp.sec, msg.stamp.nanosec,
                      msg.name, msg.msg)


# ── rosbags ──────────────────────────────────────────────────────────────────

def is_bag(path):
    """A rosbag2 directory (has metadata.yaml) or a single .mcap/.db3 file."""
    if os.path.isdir(path):
        return os.path.isfile(os.path.join(path, 'metadata.yaml'))
    return os.path.isfile(path) and path.endswith(BAG_EXTENSIONS)


def _storage_id(path):
    meta = os.path.join(path, 'metadata.yaml') if os.path.isdir(path) else None
    if meta and os.path.isfile(meta):
        try:
            import yaml
            with open(meta) as f:
                info = (yaml.safe_load(f) or {}).get('rosbag2_bagfile_information', {})
            if info.get('storage_identifier'):
                return info['storage_identifier']
        except Exception:
            pass
    target = path
    if os.path.isdir(path):
        files = sorted(os.listdir(path))
        target = next((f for f in files if f.endswith(BAG_EXTENSIONS)), '')
    return 'mcap' if target.endswith('.mcap') else 'sqlite3'


def read_bag(path, tagger):
    """All /rosout messages of a bag, in recorded order -> (lines, message count).
    Raises RuntimeError with a message for the user when ROS isn't available or the bag
    can't be opened."""
    try:
        import rosbag2_py
        from rclpy.serialization import deserialize_message
        from rcl_interfaces.msg import Log
    except ImportError as e:
        raise RuntimeError(f'reading a bag needs ROS 2 sourced (rosbag2_py, rclpy): {e}')
    reader = rosbag2_py.SequentialReader()
    try:
        reader.open(rosbag2_py.StorageOptions(uri=path, storage_id=_storage_id(path)),
                    rosbag2_py.ConverterOptions('', ''))
    except Exception as e:
        raise RuntimeError(f'cannot open bag {path}: {e}')
    if not any(t.name == '/rosout' for t in reader.get_all_topics_and_types()):
        raise RuntimeError(f'no /rosout topic in {path} (record it: ros2 bag record /rosout ...)')
    reader.set_filter(rosbag2_py.StorageFilter(topics=['/rosout']))
    lines, count = [], 0
    while reader.has_next():
        _, data, _ = reader.read_next()
        lines.extend(format_msg(deserialize_message(data, Log), tagger))
        count += 1
    return lines, count


# ── live subscription ────────────────────────────────────────────────────────

class RosoutSource:
    """A live /rosout subscription as a line generator (`lines()`), for the TUI reader thread
    or the print loop. rclpy spins in its own thread; `stop()` (first Ctrl-C) ends the
    generator, so the viewer shows `-- process finished --` and keeps its scrollback.

    QoS: reliable + volatile, depth 1000 — compatible with every reliable /rosout publisher
    (nodes offer transient-local, `ros2 bag play` replays the recorded QoS)."""

    def __init__(self, tagger, node_name=None):
        self._tagger = tagger
        self._q = queue.Queue()
        self._stop = threading.Event()
        self._node_name = node_name or f'_dendros_rosout_{os.getpid()}'
        self._thread = None
        self._error = None

    def start(self):
        """Create the node and start spinning. Raises RuntimeError if rclpy isn't usable."""
        try:
            import rclpy
            from rclpy.executors import SingleThreadedExecutor
            from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
            from rcl_interfaces.msg import Log
        except ImportError as e:
            raise RuntimeError(f'dendros rosout needs ROS 2 sourced (rclpy): {e}')
        try:
            from rclpy.signals import SignalHandlerOptions
            rclpy.init(signal_handler_options=SignalHandlerOptions.NO)  # Ctrl-C stays ours
        except ImportError:
            rclpy.init()
        self._rclpy = rclpy
        self._node = rclpy.create_node(self._node_name)
        qos = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=1000,
                         reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.VOLATILE)
        own = self._node_name.lstrip('/')
        self._node.create_subscription(
            Log, '/rosout', lambda m: None if m.name == own else self._q.put(m), qos)
        self._executor = SingleThreadedExecutor()
        self._executor.add_node(self._node)
        self._thread = threading.Thread(target=self._spin, daemon=True)
        self._thread.start()

    def _spin(self):
        try:
            while not self._stop.is_set():
                self._executor.spin_once(timeout_sec=0.1)
        except Exception as e:
            self._error = e
            self._stop.set()

    def stop(self):
        self._stop.set()

    def lines(self):
        """Yield console lines (each ending in '\\n') until stop()."""
        while not self._stop.is_set() or not self._q.empty():
            try:
                msg = self._q.get(timeout=0.1)
            except queue.Empty:
                continue
            for line in format_msg(msg, self._tagger):
                yield line + '\n'

    def shutdown(self):
        self.stop()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            try:
                self._executor.shutdown()
                self._node.destroy_node()
                self._rclpy.try_shutdown()
            except Exception:
                pass
