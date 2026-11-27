#!/usr/bin/env python3
"""`dendros log`: open a ROS 2 log with DendROS colors.

    dendros log [RUN|FILE] [-c CONFIG]... [-p] [-l]

RUN/FILE: nothing = the latest launch run in the ROS log directory, N = the N-th most recent
run, a run directory or its launch.log = that run (launch.log merged with every node log it
started, lib/ros_logs.py), any other log file = that file alone. CONFIG (repeatable, the first
wins conflicts and supplies the package `defaults:`): a dendROS.yaml path, a package directory
or a package name. Without -c, every dendROS.yaml on AMENT_PREFIX_PATH is merged.

Opens in the read-only TUI that `dendros reopen` uses (find/grep/focus/level/mute/tee all
work) when stdout is a terminal and launch_mode is tui; otherwise, or with -p, prints the
colorized lines (`dendros log -p | less -R`).
"""

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.colors import DENDROS_TAG, set_ignore_bold
from lib.config_loader import load_config, merge_color_maps, resolve_node
from lib.discovery import find_config, scan_configs
from lib.global_config import load_global_config
from lib.line_colorizer import base_defaults, make_colorizer
from lib.ros_logs import ros_log_dir, list_runs, resolve_target, load_log, run_summary, run_time
import lib.crash_alert as ca
import lib.traceback_color as tc

_SIGINT_RE = re.compile(r'^\[WARN(?:ING)?\] \[launch\]: user interrupted with ctrl-c')


def _err(msg):
    print(f'{DENDROS_TAG} {msg}', file=sys.stderr)


def resolve_config_arg(arg):
    """-c value -> dendROS.yaml path, or None: a file, a package directory (its
    config/dendROS.yaml, or a dendROS.yaml right in it), or an installed package's name. A
    directory without a config doesn't stop the package lookup: `-c dendros_demo` run from
    the home directory must still find the package, not the same-named workspace folder."""
    path = os.path.expanduser(arg)
    if os.path.isfile(path):
        return path
    if os.path.isdir(path):
        for candidate in (os.path.join(path, 'config', 'dendROS.yaml'),
                          os.path.join(path, 'dendROS.yaml')):
            if os.path.isfile(candidate):
                return candidate
    return find_config(arg)


def load_configs(paths, global_cfg, strict):
    """Merge the configs in `paths` (first wins) -> (maps 5-tuple, defaults). Only the first
    config's `defaults:` apply. strict: a broken config is an error (explicit -c) rather than
    skipped with a warning (the AMENT_PREFIX_PATH scan)."""
    maps = ({}, {}, {}, {}, {})
    defaults = base_defaults(global_cfg)
    first = True
    for path in paths:
        try:
            color, tag, mode, style, kw, pkg_defaults = load_config(path)
        except Exception as e:
            if strict:
                raise ValueError(f'config error ({path}): {e}')
            _err(f'config error ({path}): {e}')
            continue
        if first:
            maps = (color, tag, mode, style, kw)
            defaults = {**defaults, **pkg_defaults}
            first = False
        else:
            maps = merge_color_maps(*maps, [(color, tag, mode, style, kw)])
    return maps, defaults


def colorize_lines(lines, colorize, color_map, tag_map):
    """Run each line through the pipeline -> [(colored, node_name, logger_name)], plus the
    final crash banner (deaths the launch didn't recover from; '' if none)."""
    banner = ['']
    ca.set_sink(lambda text: banner.__setitem__(0, text))
    out = []
    for line in lines:
        if _SIGINT_RE.match(line):
            ca.enter_shutdown_mode()  # later deaths are the Ctrl-C cascade, not crashes
        dead_node, exit_code = ca.detect_death(line)
        if dead_node:
            ca.record_death(dead_node, exit_code, resolve_node(dead_node, color_map, tag_map)[0])
        else:
            restarted = ca.detect_restart(line)
            if restarted:
                ca.handle_restart(restarted)
        out.append(colorize(line))
    ca.print_alert_banner()
    ca.set_sink(None)
    return out, banner[0]


def _list(log_dir):
    runs = list_runs(log_dir)
    if not runs:
        _err(f'no launch runs in {log_dir}')
        return 1
    print(f'Launch runs in {log_dir} (newest first):')
    for i, run in enumerate(runs[:20], start=1):
        name = os.path.basename(run)
        when = run_time(name)
        nodes = ', '.join(run_summary(run)) or '(no processes)'
        print(f'  {i:>2}  {when}  \033[2m{nodes}\033[0m')
    if len(runs) > 20:
        print(f'  ... {len(runs) - 20} older')
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog='dendros log', description='Open a ROS 2 log with DendROS colors.')
    p.add_argument('target', nargs='?', metavar='RUN|FILE',
                   help='N = N-th most recent launch run (default 1 = latest), a run directory, or a log file')
    p.add_argument('-c', '--config', action='append', default=[], metavar='CONFIG',
                   help='dendROS.yaml path, package directory or package name (repeatable; first wins)')
    p.add_argument('-p', '--print', dest='print_only', action='store_true',
                   help='print the colorized log instead of opening the TUI')
    p.add_argument('-l', '--list', action='store_true', help='list recent launch runs')
    args = p.parse_args(argv)

    log_dir = ros_log_dir()
    if args.list:
        return _list(log_dir)

    try:
        path = resolve_target(args.target, log_dir)
    except ValueError as e:
        _err(str(e))
        return 1

    global_cfg = load_global_config()
    set_ignore_bold(global_cfg.get('ignore_bold', False))
    tc.set_mode(global_cfg.get('traceback_color', 'fancy'))
    ca.setup(enabled=bool(global_cfg.get('crash_alert', True)),
             color=global_cfg.get('crash_alert_color', 'node'), interval=0)

    if args.config:
        paths = []
        for arg in args.config:
            cfg_path = resolve_config_arg(arg)
            if cfg_path is None:
                _err(f'config not found: {arg} (a dendROS.yaml, a package directory or an installed package)')
                return 1
            paths.append(cfg_path)
    else:
        paths = scan_configs()
    try:
        (color_map, tag_map, mode_map, style_map, keyword_map), defaults = load_configs(
            paths, global_cfg, strict=bool(args.config))
    except ValueError as e:
        _err(str(e))
        return 1

    try:
        lines, label = load_log(path)
    except OSError as e:
        _err(f'cannot read {path}: {e}')
        return 1

    colorize = make_colorizer(color_map, tag_map, mode_map, style_map, keyword_map, defaults)
    colored, banner = colorize_lines(lines, colorize, color_map, tag_map)

    use_tui = (not args.print_only and sys.stdin.isatty() and sys.stdout.isatty()
               and global_cfg.get('launch_mode', 'tui') == 'tui')
    if use_tui:
        try:
            from lib.launch_tui_review import review_tui
            from lib.tui_pure import segments_from_ansi
        except Exception as e:
            _err(f'TUI unavailable ({e}), printing instead')
            use_tui = False
    if use_tui:
        entries = []
        for text, node_name, logger_name in colored:
            segments = segments_from_ansi(text.rstrip('\r\n'))
            entries.append((segments, ''.join(s[0] for s in segments), node_name, logger_name))
        try:
            review_tui({'entries': entries, 'banner': banner}, label=f'log: {label}', persist=False)
        except KeyboardInterrupt:
            pass
        return 0

    _err(f'log: {label}')  # stderr: `| less -R` gets only the log
    try:
        for text, _, _ in colored:
            sys.stdout.write(text.rstrip('\r\n') + '\n')
        if banner:
            sys.stdout.write(banner + '\n')
        sys.stdout.flush()
    except BrokenPipeError:
        try:
            sys.stdout = open(os.devnull, 'w')  # `| head`: no traceback at exit
        except OSError:
            pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
