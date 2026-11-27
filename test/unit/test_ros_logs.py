"""`dendros log`: lib/ros_logs.py (finding and rebuilding ROS 2 logs), lib/line_colorizer.py
(the pipeline shared with dendROS_pipe.py) and dendros_log.py end-to-end."""
import os
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, assert_segment_colored, assert_segment_uncolored, strip_ansi

from lib import ros_logs as rl
from lib.discovery import scan_configs
from lib.line_colorizer import base_defaults, make_colorizer

LOG_SCRIPT = os.path.join(REPO_ROOT, 'dendROS', 'dendros_log.py')

RUN = '2026-11-25-15-56-46-776594-host-1000'
LAUNCH_LOG = """\
1795618606.7770855 [INFO] [launch]: All log files can be found below /x
1795618606.8811266 [INFO] [talker-1]: process started with pid [4242]
1795618606.8812199 [INFO] [listener-2]: process started with pid [4343]
1795618609.0000000 [ERROR] [talker-1]: process has died [pid 4242, exit code -6, cmd 'talker'].
"""
TALKER_LOG = """\
[INFO] [1795618607.000000000] [talker]: Publishing: 'Hello 1'
[WARN] [1795618608.000000000] [talker]: slow
  second line of the warning
"""
LISTENER_LOG = """\
[INFO] [1795618607.500000000] [listener]: I heard: 'Hello 1'
"""
CONFIG = """\
groups:
  speech:
    color: "34"
    label: "SP"
    nodes: [talker]
"""


@pytest.fixture
def log_dir(tmp_path):
    """A ROS log dir with one launch run plus its two node log files."""
    run = tmp_path / RUN
    run.mkdir()
    (run / 'launch.log').write_text(LAUNCH_LOG)
    (tmp_path / 'talker_4242_1795618606890.log').write_text(TALKER_LOG)
    (tmp_path / 'listener_4343_1795618606891.log').write_text(LISTENER_LOG)
    (tmp_path / 'latest').symlink_to(run)
    return tmp_path


class TestLogDir:
    def test_ros_log_dir_wins(self):
        assert rl.ros_log_dir({'ROS_LOG_DIR': '/a', 'ROS_HOME': '/b'}) == '/a'

    def test_ros_home(self):
        assert rl.ros_log_dir({'ROS_HOME': '/b'}) == '/b/log'

    def test_default(self):
        assert rl.ros_log_dir({}) == os.path.join(os.path.expanduser('~'), '.ros', 'log')

    def test_run_time(self):
        assert rl.run_time(RUN) == '2026-11-25 15:56:46'
        assert rl.run_time('odd') == 'odd'


class TestResolveTarget:
    def test_runs_newest_first_skip_latest(self, log_dir):
        older = log_dir / '2026-11-24-10-00-00-000000-host-1'
        older.mkdir()
        (older / 'launch.log').write_text('')
        (log_dir / 'no_launch_log_dir').mkdir()
        assert [os.path.basename(r) for r in rl.list_runs(str(log_dir))] == [RUN, older.name]

    def test_default_is_latest_run(self, log_dir):
        assert rl.resolve_target(None, str(log_dir)) == str(log_dir / RUN / 'launch.log')

    def test_index(self, log_dir):
        assert rl.resolve_target('1', str(log_dir)).endswith(f'{RUN}/launch.log')
        with pytest.raises(ValueError, match='run 2 not found'):
            rl.resolve_target('2', str(log_dir))

    def test_run_dir(self, log_dir):
        assert rl.resolve_target(str(log_dir / RUN), str(log_dir)) == str(log_dir / RUN / 'launch.log')

    def test_file_and_missing(self, log_dir):
        f = str(log_dir / 'talker_4242_1795618606890.log')
        assert rl.resolve_target(f, str(log_dir)) == f
        with pytest.raises(ValueError, match='no such file'):
            rl.resolve_target(str(log_dir / 'nope.log'), str(log_dir))

    def test_empty_log_dir(self, tmp_path):
        with pytest.raises(ValueError, match='no launch runs'):
            rl.resolve_target(None, str(tmp_path))


class TestParse:
    def test_launch_log_epoch_stripped_and_processes(self):
        records, procs = rl.parse_launch_log(LAUNCH_LOG.splitlines())
        assert records[1] == (1795618606.8811266,
                              '[INFO] [talker-1]: process started with pid [4242]')
        assert procs == [('talker-1', 4242, 1795618606.8811266),
                         ('listener-2', 4343, 1795618606.8812199)]

    def test_node_log_tagged_and_severity_colored(self):
        out = rl.parse_node_log(TALKER_LOG.splitlines(), 'talker-1')
        assert out[0] == (1795618607.0, "[talker-1] [INFO] [1795618607.000000000] [talker]: Publishing: 'Hello 1'")
        assert out[1] == (1795618608.0, '[talker-1] \033[33m[WARN] [1795618608.000000000] [talker]: slow\033[0m')
        # continuation: same time, tag and color as its record
        assert out[2] == (1795618608.0, '[talker-1] \033[33m  second line of the warning\033[0m')

    def test_standalone_node_log_tagged_by_logger(self):
        out = rl.parse_node_log(['[ERROR] [1.5] [/ns/driver]: boom'])
        assert out == [(1.5, '[ns/driver] \033[31m[ERROR] [1.5] [/ns/driver]: boom\033[0m')]

    def test_find_node_log_by_pid_closest_in_time(self, log_dir):
        (log_dir / 'talker_4242_1700000000000.log').write_text('')  # reused pid, other run
        (log_dir / 'talker_42420_1795618606890.log').write_text('')  # pid prefix only
        assert rl.find_node_log(str(log_dir), 4242, 1795618606.88) == str(log_dir / 'talker_4242_1795618606890.log')
        assert rl.find_node_log(str(log_dir), 4242, 1795619999.0) is None  # outside the window
        assert rl.find_node_log(str(log_dir), 999, 1795618606.88) is None


class TestAssemble:
    def test_merged_in_time_order(self, log_dir):
        lines, label = rl.load_log(str(log_dir / RUN / 'launch.log'))
        assert label == 'run 2026-11-25 15:56:46, 2/2 node logs'
        assert [strip_ansi(l) for l in lines] == [
            '[INFO] [launch]: All log files can be found below /x',
            '[INFO] [talker-1]: process started with pid [4242]',
            '[INFO] [listener-2]: process started with pid [4343]',
            "[talker-1] [INFO] [1795618607.000000000] [talker]: Publishing: 'Hello 1'",
            "[listener-2] [INFO] [1795618607.500000000] [listener]: I heard: 'Hello 1'",
            '[talker-1] [WARN] [1795618608.000000000] [talker]: slow',
            '[talker-1]   second line of the warning',
            "[ERROR] [talker-1]: process has died [pid 4242, exit code -6, cmd 'talker'].",
        ]

    def test_output_already_in_launch_log_not_duplicated(self):
        launch = ['1795618601.0 [INFO] [talker-1]: process started with pid [7]',
                  '1795618602.0 [talker-1] [INFO] [1795618602.0] [talker]: hi']
        out = rl.assemble_run(launch, {'talker-1': ['[INFO] [1795618602.0] [talker]: hi']})
        assert out == ['[INFO] [talker-1]: process started with pid [7]',
                       '[talker-1] [INFO] [1795618602.0] [talker]: hi']

    def test_missing_node_log_counted(self, log_dir):
        os.remove(log_dir / 'listener_4343_1795618606891.log')
        _, label = rl.load_log(str(log_dir / RUN / 'launch.log'))
        assert label.endswith('1/2 node logs')

    def test_proc_output_file(self, tmp_path):
        f = tmp_path / 'talker-1-stdout.log'
        f.write_text('hello\n')
        assert rl.load_log(str(f)) == (['[talker-1] hello'], 'talker-1-stdout.log')

    def test_other_file_unchanged(self, tmp_path):
        f = tmp_path / 'notes.txt'
        f.write_text('plain\n')
        assert rl.load_log(str(f))[0] == ['plain']

    def test_run_summary(self, log_dir):
        assert rl.run_summary(str(log_dir / RUN)) == ['talker', 'listener']


class TestLineColorizer:
    def _colorize(self, **over):
        defaults = {**base_defaults({'tag_position': 'before'}), **over}
        return make_colorizer({'talker': '34'}, {'talker': 'SP'}, {}, {}, {}, defaults)

    def test_identity_and_badge(self):
        colored, node, logger = self._colorize()('[talker-1] [INFO] [1.0] [listener]: x')
        assert (node, logger) == ('talker', 'listener')
        assert_segment_colored(colored, '[SP]', '34')
        assert_segment_colored(colored, '[talker-1]', '34')

    def test_on_maps_changed_called_on_discovery(self):
        calls = []
        color_map = {'talker': '34'}
        c = make_colorizer(color_map, {}, {}, {}, {}, base_defaults({}),
                           on_maps_changed=lambda: calls.append(1))
        c('[talker-1] [INFO] [1.0] [talker_logger]: x')
        assert color_map['talker_logger'] == '34' and calls == [1]


class TestScanConfigs:
    def test_prefix_order_first_wins(self, tmp_path, monkeypatch):
        for prefix, pkg in (('a', 'p1'), ('b', 'p1'), ('b', 'p2')):
            d = tmp_path / prefix / 'share' / pkg / 'config'
            d.mkdir(parents=True)
            (d / 'dendROS.yaml').write_text('groups: {}\n')
        monkeypatch.setenv('AMENT_PREFIX_PATH', f'{tmp_path / "a"}:{tmp_path / "b"}')
        assert scan_configs() == [str(tmp_path / 'a/share/p1/config/dendROS.yaml'),
                                  str(tmp_path / 'b/share/p2/config/dendROS.yaml')]


def _run_log(log_dir, *args, home=None):
    env = {**os.environ, 'ROS_LOG_DIR': str(log_dir), 'HOME': str(home or log_dir),
           'AMENT_PREFIX_PATH': ''}
    env.pop('ROS_HOME', None)
    return subprocess.run([sys.executable, LOG_SCRIPT, *args], capture_output=True,
                          text=True, env=env, timeout=30)


class TestEntryPoint:
    def test_print_with_config(self, log_dir, tmp_path):
        cfg = tmp_path / 'my.yaml'
        cfg.write_text(CONFIG)
        r = _run_log(log_dir, '-p', '-c', str(cfg))
        assert r.returncode == 0, r.stderr
        out = r.stdout.splitlines()
        talker = next(l for l in out if 'Publishing' in l)
        assert_segment_colored(talker, '[SP]', '34')
        assert_segment_colored(talker, '[talker-1]', '34')
        listener = next(l for l in out if 'I heard' in l)
        assert_segment_uncolored(listener, '[listener-2]')
        assert strip_ansi(r.stderr).strip() == '[dendROS] log: run 2026-11-25 15:56:46, 2/2 node logs'
        # the death wasn't recovered from: final crash banner printed last
        assert 'CRASH ALERT' in strip_ansi(out[-1]) and 'talker' in strip_ansi(out[-1])

    def test_package_dir_config(self, log_dir, tmp_path):
        pkg = tmp_path / 'my_pkg' / 'config'
        pkg.mkdir(parents=True)
        (pkg / 'dendROS.yaml').write_text(CONFIG)
        r = _run_log(log_dir, '-p', '-c', str(tmp_path / 'my_pkg'))
        assert_segment_colored(next(l for l in r.stdout.splitlines() if 'Publishing' in l), '[SP]', '34')

    def test_package_name_wins_over_dir_without_config(self, log_dir, tmp_path):
        """`-c my_pkg` from a directory holding a same-named folder without a config (e.g. the
        workspace) still finds the installed package."""
        share = tmp_path / 'prefix' / 'share' / 'my_pkg' / 'config'
        share.mkdir(parents=True)
        (share / 'dendROS.yaml').write_text(CONFIG)
        cwd = tmp_path / 'home'
        (cwd / 'my_pkg').mkdir(parents=True)
        env = {**os.environ, 'ROS_LOG_DIR': str(log_dir), 'HOME': str(log_dir),
               'AMENT_PREFIX_PATH': str(tmp_path / 'prefix'), 'PATH': '/usr/bin:/bin'}
        r = subprocess.run([sys.executable, LOG_SCRIPT, '-p', '-c', 'my_pkg'], cwd=cwd,
                           capture_output=True, text=True, env=env, timeout=30)
        assert r.returncode == 0, r.stderr
        assert_segment_colored(next(l for l in r.stdout.splitlines() if 'Publishing' in l), '[SP]', '34')

    def test_unknown_config_fails(self, log_dir):
        r = _run_log(log_dir, '-p', '-c', 'no_such_package_xyz')
        assert r.returncode == 1 and 'config not found' in strip_ansi(r.stderr)

    def test_broken_config_fails(self, log_dir, tmp_path):
        cfg = tmp_path / 'bad.yaml'
        cfg.write_text('groups: [unclosed\n')
        r = _run_log(log_dir, '-p', '-c', str(cfg))
        assert r.returncode == 1 and 'config error' in strip_ansi(r.stderr)

    def test_ctrl_c_cascade_is_not_a_crash(self, log_dir):
        (log_dir / RUN / 'launch.log').write_text(
            LAUNCH_LOG.replace('1795618609.0000000 [ERROR]',
                               '1795618608.9 [WARNING] [launch]: user interrupted with ctrl-c (SIGINT)\n'
                               '1795618609.0000000 [ERROR]'))
        r = _run_log(log_dir, '-p')
        assert 'CRASH ALERT' not in strip_ansi(r.stdout)

    def test_non_tty_prints(self, log_dir):
        r = _run_log(log_dir)  # stdout is a pipe: prints even without -p
        assert r.returncode == 0 and 'Publishing' in r.stdout

    def test_list(self, log_dir):
        r = _run_log(log_dir, '-l')
        assert r.returncode == 0
        assert '1  2026-11-25 15:56:46  talker, listener' in strip_ansi(r.stdout)

    def test_missing_run(self, log_dir):
        r = _run_log(log_dir, '5', '-p')
        assert r.returncode == 1 and 'run 5 not found' in strip_ansi(r.stderr)
