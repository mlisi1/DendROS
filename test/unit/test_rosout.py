"""`dendros rosout` and `dendros log <bag>`: lib/rosout.py (/rosout messages as console lines,
bag detection/reading, the live source's line generator) and lib/config_select.py's
node_colors.yaml fallback. The bag tests write a real rosbag2 bag and are skipped when ROS 2
(rosbag2_py, rclpy) isn't sourced."""
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from conftest import REPO_ROOT, assert_segment_colored, assert_segment_uncolored, strip_ansi

from lib import rosout as ro
from lib.config_select import add_shared_colors
from lib.line_colorizer import base_defaults, make_colorizer

LOG_SCRIPT = os.path.join(REPO_ROOT, 'dendROS', 'dendros_log.py')
ROSOUT_SCRIPT = os.path.join(REPO_ROOT, 'dendROS', 'dendros_rosout.py')

CONFIG = """\
groups:
  speech:
    color: "34"
    label: "SP"
    nodes: [talker]
"""


def _msg(name, level, msg, sec=1795618607, nanosec=5):
    return SimpleNamespace(name=name, level=level, msg=msg,
                           stamp=SimpleNamespace(sec=sec, nanosec=nanosec))


class TestLevelName:
    @pytest.mark.parametrize('level,name', [(10, 'DEBUG'), (20, 'INFO'), (30, 'WARN'),
                                            (40, 'ERROR'), (50, 'FATAL')])
    def test_known(self, level, name):
        assert ro.level_name(level) == name

    def test_unknown_rounds_down(self):
        assert ro.level_name(35) == 'WARN'
        assert ro.level_name(0) == 'DEBUG'
        assert ro.level_name(99) == 'FATAL'


class TestFormatLog:
    def test_info_uncolored(self):
        assert ro.format_log('talker', 20, 12, 5, 'talker', 'hi') == [
            '[talker] [INFO] [12.000000005] [talker]: hi']

    def test_warn_in_rcutils_color(self):
        assert ro.format_log('talker', 30, 12, 0, 'talker', 'slow') == [
            '[talker] \033[33m[WARN] [12.000000000] [talker]: slow\033[0m']

    def test_multiline_message_tagged_and_colored_per_line(self):
        assert ro.format_log('t', 40, 1, 0, 't', 'boom\n  at x') == [
            '[t] \033[31m[ERROR] [1.000000000] [t]: boom\033[0m',
            '[t] \033[31m  at x\033[0m']

    def test_line_feeds_the_pipeline(self):
        """The formatted line is the shape _colorize() expects: identity and badge come out."""
        colorize = make_colorizer({'talker': '34'}, {'talker': 'SP'}, {}, {}, {},
                                  {**base_defaults({}), 'tag_position': 'before'})
        line = ro.format_log('talker', 30, 1, 0, 'talker', 'slow')[0]
        colored, node, logger = colorize(line)
        assert (node, logger) == ('talker', 'talker')
        assert_segment_colored(colored, '[SP]', '34')
        assert_segment_colored(colored, '[talker]', '34')


class TestTagger:
    def test_plain_and_namespaced(self):
        tag = ro.make_tagger({})
        assert tag('talker') == 'talker'
        assert tag('ns.talker') == 'ns/talker'
        assert tag('/talker') == 'talker'

    def test_child_logger_falls_back_to_configured_node(self):
        tag = ro.make_tagger({'talker': '34'})
        assert tag('talker.planner') == 'talker'

    def test_full_name_wins_when_it_matches(self):
        tag = ro.make_tagger({'talker': '34', 'planner': '33'})
        assert tag('talker.planner') == 'talker/planner'  # basename `planner` is configured

    def test_empty_name(self):
        assert ro.make_tagger({})('') == 'rosout'


class TestSharedColors:
    def _write(self, tmp_path, data):
        p = tmp_path / 'node_colors.yaml'
        p.write_text(yaml.dump(data))
        return str(p)

    def test_adds_only_names_configs_lack(self, tmp_path):
        path = self._write(tmp_path, {'color_map': {'slam_toolbox': '34', 'talker': '31'},
                                      'tag_map': {'slam_toolbox': 'LOC'},
                                      'style_map': {'slam_toolbox': 'inverted'}})
        color, tag, style = {'talker': '32'}, {}, {}
        assert add_shared_colors(color, tag, style, path) == 1
        assert color == {'talker': '32', 'slam_toolbox': '34'}  # config's talker kept
        assert tag == {'slam_toolbox': 'LOC'} and style == {'slam_toolbox': 'inverted'}

    def test_missing_or_broken_file(self, tmp_path):
        assert add_shared_colors({}, {}, {}, str(tmp_path / 'nope.yaml')) == 0
        bad = tmp_path / 'bad.yaml'
        bad.write_text('color_map: [unclosed\n')
        assert add_shared_colors({}, {}, {}, str(bad)) == 0


class TestIsBag:
    def test_bag_dir_and_files(self, tmp_path):
        bag = tmp_path / 'bag'
        bag.mkdir()
        assert not ro.is_bag(str(bag))
        (bag / 'metadata.yaml').write_text('')
        assert ro.is_bag(str(bag))
        for name, expected in (('a.mcap', True), ('a.db3', True), ('a.log', False)):
            f = tmp_path / name
            f.write_text('')
            assert ro.is_bag(str(f)) is expected

    def test_storage_id(self, tmp_path):
        bag = tmp_path / 'bag'
        bag.mkdir()
        (bag / 'x_0.db3').write_text('')
        assert ro._storage_id(str(bag)) == 'sqlite3'
        (bag / 'metadata.yaml').write_text(
            yaml.dump({'rosbag2_bagfile_information': {'storage_identifier': 'mcap'}}))
        assert ro._storage_id(str(bag)) == 'mcap'
        assert ro._storage_id(str(tmp_path / 'y.mcap')) == 'mcap'


class TestRosoutSourceLines:
    def test_lines_until_stopped_then_drained(self):
        src = ro.RosoutSource(ro.make_tagger({}))
        src._q.put(_msg('talker', 20, 'one'))
        src._q.put(_msg('talker', 30, 'two\nthree'))
        src.stop()  # stopped: what's already queued still comes out, then the generator ends
        assert [strip_ansi(l) for l in src.lines()] == [
            '[talker] [INFO] [1795618607.000000005] [talker]: one\n',
            '[talker] [WARN] [1795618607.000000005] [talker]: two\n',
            '[talker] three\n']


# ── real bags (needs ROS 2 sourced) ──────────────────────────────────────────

def _ros_available():
    try:
        import rosbag2_py  # noqa: F401
        from rclpy.serialization import serialize_message  # noqa: F401
        from rcl_interfaces.msg import Log  # noqa: F401
        return True
    except Exception:
        return False


needs_ros = pytest.mark.skipif(not _ros_available(), reason='ROS 2 (rosbag2_py) not sourced')


def _write_bag(path, messages, storage_id='mcap', topic='/rosout'):
    import rosbag2_py
    from rclpy.serialization import serialize_message
    from rcl_interfaces.msg import Log
    from builtin_interfaces.msg import Time
    writer = rosbag2_py.SequentialWriter()
    writer.open(rosbag2_py.StorageOptions(uri=str(path), storage_id=storage_id),
                rosbag2_py.ConverterOptions('cdr', 'cdr'))
    fields = dict(name=topic, type='rcl_interfaces/msg/Log', serialization_format='cdr')
    try:
        meta = rosbag2_py.TopicMetadata(id=0, **fields)  # Jazzy+
    except TypeError:
        meta = rosbag2_py.TopicMetadata(**fields)  # Humble
    writer.create_topic(meta)
    for i, (name, level, text) in enumerate(messages):
        m = Log(stamp=Time(sec=1795618607 + i, nanosec=0), level=level, name=name, msg=text)
        writer.write(topic, serialize_message(m), (1795618607 + i) * 10**9)
    del writer  # closes the bag


@needs_ros
class TestBag:
    MESSAGES = [('talker', 20, "Publishing: 'Hello 1'"), ('listener', 20, 'I heard it'),
                ('talker', 40, 'boom')]

    def test_read_bag(self, tmp_path):
        _write_bag(tmp_path / 'bag', self.MESSAGES)
        lines, count = ro.read_bag(str(tmp_path / 'bag'), ro.make_tagger({}))
        assert count == 3
        assert [strip_ansi(l) for l in lines] == [
            "[talker] [INFO] [1795618607.000000000] [talker]: Publishing: 'Hello 1'",
            '[listener] [INFO] [1795618608.000000000] [listener]: I heard it',
            '[talker] [ERROR] [1795618609.000000000] [talker]: boom']

    def test_bag_without_rosout(self, tmp_path):
        _write_bag(tmp_path / 'bag', self.MESSAGES, topic='/other')
        with pytest.raises(RuntimeError, match='no /rosout topic'):
            ro.read_bag(str(tmp_path / 'bag'), ro.make_tagger({}))

    def test_dendros_log_on_bag(self, tmp_path):
        _write_bag(tmp_path / 'bag', self.MESSAGES)
        cfg = tmp_path / 'my.yaml'
        cfg.write_text(CONFIG)
        env = {**os.environ, 'HOME': str(tmp_path), 'ROS_LOG_DIR': str(tmp_path)}
        r = subprocess.run([sys.executable, LOG_SCRIPT, '-p', '-c', str(cfg), str(tmp_path / 'bag')],
                           capture_output=True, text=True, env=env, timeout=60)
        assert r.returncode == 0, r.stderr
        assert strip_ansi(r.stderr).strip() == '[dendROS] log: bag bag, 3 /rosout messages'
        out = r.stdout.splitlines()
        assert_segment_colored(out[0], '[SP]', '34')
        assert_segment_colored(out[0], '[talker]', '34')
        assert_segment_uncolored(out[1], '[listener]')


class TestRosoutEntryPoint:
    def test_unknown_config_fails_before_subscribing(self, tmp_path):
        env = {**os.environ, 'HOME': str(tmp_path), 'AMENT_PREFIX_PATH': ''}
        r = subprocess.run([sys.executable, ROSOUT_SCRIPT, '-p', '-c', 'no_such_package_xyz'],
                           capture_output=True, text=True, env=env, timeout=30)
        assert r.returncode == 1 and 'config not found' in strip_ansi(r.stderr)
