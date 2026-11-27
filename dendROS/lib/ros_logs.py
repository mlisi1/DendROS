"""`dendros log`, pure layer: find ROS 2 log files and rebuild a launch's output from them.

Where ROS 2 writes logs (`ros_log_dir()`): `$ROS_LOG_DIR`, else `$ROS_HOME/log`, else
`~/.ros/log`. Each `ros2 launch` gets a run directory `<log_dir>/<date>-<host>-<pid>/` with a
`launch.log` (`latest` symlinks to the newest). With the usual `output='screen'` that file
only holds launch-framework lines (`<epoch> [INFO] [talker-1]: process started with pid
[1234]`); each node's own log output goes to `<log_dir>/<exe>_<pid>_<epoch_ms>.log` as
`[INFO] [<ts>] [<logger>]: msg` lines, without color or the `[talker-1]` process tag.

`load_log()` turns either kind of file into the lines the console showed: launch.log's epoch
prefix is dropped, every node file of the run (found by the pid of its "process started"
line) is merged in by timestamp, each line gets its `[talker-1] ` tag back, and the level
bracket gets rcutils' severity color back (what `RCUTILS_COLORIZED_OUTPUT=1` prints live).
The result goes through the normal colorization pipeline (lib/line_colorizer.py).
"""

import glob
import os
import re

from lib.rosout import is_bag

# launch.log: "1795618606.8811266 [INFO] [talker-1]: msg" (logging's `created`, 7 decimals)
_EPOCH_RE = re.compile(r'^(\d{9,}\.\d+) ')
_STARTED_RE = re.compile(r'^\[INFO\] \[([a-zA-Z0-9_./-]+)\]: process started with pid \[(\d+)\]')
# node log record: "[WARN] [1773831940.413159148] [waypoint_follower]: msg"
_RECORD_RE = re.compile(r'^\[(DEBUG|INFO|WARN|ERROR|FATAL)\] \[(\d+(?:\.\d+)?)\] \[([^\]]+)\]')
# node log file name: "<exe>_<pid>_<epoch_ms>.log"
_NODE_FILE_RE = re.compile(r'^(.+)_(\d+)_(\d{10,})\.log$')
# launch's per-process output file (output='log'): "<name>-<N>-stdout.log" & co.
_PROC_FILE_RE = re.compile(r'^(.+-\d+)-(?:stdout|stderr|stdout_stderr)\.log$')

# rcutils' colors for RCUTILS_COLORIZED_OUTPUT=1 (INFO is left uncolored).
_SEVERITY_SGR = {'DEBUG': '32', 'WARN': '33', 'ERROR': '31', 'FATAL': '31'}
# A node file is matched to a launch process by pid; its name's epoch must be this close to the
# "process started" time (pids get reused across runs and reboots).
_PID_MATCH_WINDOW_S = 120.0


# Run directory names start with the launch time: 2026-11-25-15-56-46-776594-<host>-<pid>
_RUN_NAME_RE = re.compile(r'^(\d{4}-\d{2}-\d{2})-(\d{2})-(\d{2})-(\d{2})-')


def run_time(run_name):
    """`2026-11-25-15-56-46-776594-host-123` -> `2026-11-25 15:56:46` (other names unchanged)."""
    m = _RUN_NAME_RE.match(run_name)
    return f'{m.group(1)} {m.group(2)}:{m.group(3)}:{m.group(4)}' if m else run_name


def ros_log_dir(env=None):
    env = os.environ if env is None else env
    if env.get('ROS_LOG_DIR'):
        return os.path.expanduser(env['ROS_LOG_DIR'])
    if env.get('ROS_HOME'):
        return os.path.join(os.path.expanduser(env['ROS_HOME']), 'log')
    return os.path.join(os.path.expanduser('~'), '.ros', 'log')


def list_runs(log_dir):
    """Launch run directories (those holding a launch.log), newest first. Names start with
    the launch date (`2026-11-25-15-56-46-776594-...`), so name order is time order."""
    try:
        names = os.listdir(log_dir)
    except OSError:
        return []
    runs = [os.path.join(log_dir, n) for n in names
            if n != 'latest' and os.path.isfile(os.path.join(log_dir, n, 'launch.log'))]
    return sorted(runs, key=os.path.basename, reverse=True)


def resolve_target(arg, log_dir):
    """What `dendros log [ARG]` opens -> a file path, or raise ValueError with the reason.
    None = the latest run; an integer N = the N-th most recent run (1 = latest); a run
    directory = its launch.log; a rosbag (directory or .mcap/.db3) = itself; anything else
    must be an existing file."""
    if arg is None or (arg.isdigit() and not os.path.exists(arg)):
        n = int(arg) if arg else 1
        runs = list_runs(log_dir)
        if n < 1 or n > len(runs):
            if not runs:
                raise ValueError(f'no launch runs in {log_dir}')
            raise ValueError(f'run {n} not found: {log_dir} has {len(runs)} '
                             f'launch run{"s" if len(runs) != 1 else ""}')
        return os.path.join(runs[n - 1], 'launch.log')
    path = os.path.expanduser(arg)
    if is_bag(path):
        return path
    if os.path.isdir(path):
        launch_log = os.path.join(path, 'launch.log')
        if not os.path.isfile(launch_log):
            raise ValueError(f'no launch.log in {path}')
        return launch_log
    if not os.path.isfile(path):
        raise ValueError(f'no such file or directory: {arg}')
    return path


def _read_lines(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read().splitlines()


def parse_launch_log(lines):
    """launch.log lines -> (records, processes). records: [(ts, text)] with the epoch prefix
    dropped (lines without one, e.g. a multi-line message's continuation, inherit the
    previous line's time). processes: [(proc_tag, pid, start_ts)] from the "process started"
    lines."""
    records, processes = [], []
    ts = 0.0
    for line in lines:
        m = _EPOCH_RE.match(line)
        if m:
            ts = float(m.group(1))
            line = line[m.end():]
        records.append((ts, line))
        sm = _STARTED_RE.match(line)
        if sm:
            processes.append((sm.group(1), int(sm.group(2)), ts))
    return records, processes


def parse_node_log(lines, proc_tag=None, start_ts=0.0):
    """A node log file's lines -> [(ts, text)] as the console showed them: `[proc_tag] ` in
    front of every line (a standalone file with no launch: the record's logger name), the
    level bracket in its severity color. Continuation lines of a multi-line message keep the
    record's time, tag and color."""
    out = []
    ts, tag, sgr = start_ts, proc_tag, None
    for line in lines:
        m = _RECORD_RE.match(line)
        if m:
            ts = float(m.group(2))
            tag = proc_tag or m.group(3).lstrip('/')
            sgr = _SEVERITY_SGR.get(m.group(1))
        text = f'\033[{sgr}m{line}\033[0m' if sgr else line
        out.append((ts, f'[{tag}] {text}' if tag else text))
    return out


def find_node_log(log_dir, pid, start_ts):
    """The node log file `<exe>_<pid>_<ms>.log` written by process `pid` started at
    `start_ts`, or None. Of several candidates (reused pid) the closest in time wins."""
    best, best_dt = None, _PID_MATCH_WINDOW_S
    for path in glob.glob(os.path.join(glob.escape(log_dir), f'*_{pid}_*.log')):
        m = _NODE_FILE_RE.match(os.path.basename(path))
        if not m or int(m.group(2)) != pid:
            continue
        dt = abs(int(m.group(3)) / 1000.0 - start_ts)
        if dt <= best_dt:
            best, best_dt = path, dt
    return best


def assemble_run(launch_lines, processes_logs):
    """Merge a run's launch.log with its processes' node logs, in time order.

    launch_lines: launch.log's lines. processes_logs: {proc_tag: node-log lines} for the
    processes found. A process whose output launch.log already carries (output='log'/'both'
    prints `[talker-1] ...` lines there) is skipped, so nothing shows twice. Returns
    [text]; equal timestamps keep launch.log first, then file order."""
    records, _ = parse_launch_log(launch_lines)
    already = {m.group(1) for _, text in records
               for m in [re.match(r'^\[([a-zA-Z0-9_./-]+-\d+)\] ', text)] if m}
    merged = [(ts, 0, i, text) for i, (ts, text) in enumerate(records)]
    for src, (proc_tag, lines) in enumerate(sorted(processes_logs.items()), start=1):
        if proc_tag in already:
            continue
        merged.extend((ts, src, i, text)
                      for i, (ts, text) in enumerate(parse_node_log(lines, proc_tag)))
    merged.sort(key=lambda r: (r[0], r[1], r[2]))
    return [text for _, _, _, text in merged]


def load_log(path, log_dir=None):
    """`dendros log`'s input: the lines to colorize for `path`, and a short description of
    what was read (header label). launch.log -> the whole run (assemble_run); a node log ->
    its records tagged by logger name; a launch `<name>-N-stdout.log` -> its lines tagged
    `[name-N]`; any other file -> its lines unchanged."""
    lines = _read_lines(path)
    name = os.path.basename(path)
    if name == 'launch.log':
        if log_dir is None:
            log_dir = os.path.dirname(os.path.dirname(os.path.abspath(path)))
        _, processes = parse_launch_log(lines)
        logs = {}
        for proc_tag, pid, start_ts in processes:
            node_file = find_node_log(log_dir, pid, start_ts)
            if node_file:
                try:
                    logs[proc_tag] = _read_lines(node_file)
                except OSError:
                    pass
        run = os.path.basename(os.path.dirname(os.path.abspath(path)))
        return assemble_run(lines, logs), (
            f'run {run_time(run)}, {len(logs)}/{len(processes)} node logs')
    pm = _PROC_FILE_RE.match(name)
    if pm:
        return [f'[{pm.group(1)}] {line}' for line in lines], name
    if any(_RECORD_RE.match(line) for line in lines[:20]):
        return [text for _, text in parse_node_log(lines)], name
    return lines, name


def run_summary(run_dir):
    """`dendros log --list` row details: the processes a run started (tags without `-N`)."""
    try:
        _, processes = parse_launch_log(_read_lines(os.path.join(run_dir, 'launch.log')))
    except OSError:
        return []
    names = []
    for proc_tag, _, _ in processes:
        base = re.sub(r'-\d+$', '', proc_tag)
        if base not in names:
            names.append(base)
    return names
