#!/usr/bin/env python3
"""`dendros rosout`: show a running system's log live, from the /rosout topic.

    dendros rosout [-c CONFIG]... [-p]

For nodes you didn't launch from this terminal: another machine or container, a launch
started by systemd, or `ros2 bag play` of a bag that recorded /rosout. Each rcl_interfaces/Log
message is rebuilt as the console line `ros2 launch` would print (lib/rosout.py) and colorized
by the same pipeline (lib/line_colorizer.py). CONFIG works as in `dendros log`
(lib/config_select.py); without -c every installed dendROS.yaml is merged.

Opens the live TUI (lib/launch_tui_run.run_tui — same viewer, console, remote `dendros …`
commands, `dendros reopen` afterwards) when stdin/stdout are terminals and launch_mode is tui;
otherwise, or with -p, prints. The first Ctrl-C stops listening and keeps the scrollback (`q`
quits); a second one quits.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.colors import DENDROS_TAG, set_ignore_bold
from lib.config_select import add_shared_colors, select_configs
from lib.global_config import load_global_config
from lib.line_colorizer import make_colorizer
from lib.rosout import RosoutSource, make_tagger
import lib.crash_alert as ca
import lib.param_watcher as pw
import lib.traceback_color as tc


def _err(msg):
    print(f'{DENDROS_TAG} {msg}', file=sys.stderr)


class _StopOnShutdown:
    """lib.crash_alert for run_tui(), except that entering shutdown mode (the viewer's first
    Ctrl-C) also stops the /rosout subscription — there is no child process to interrupt, so
    this is what makes the stream end and the viewer show `-- process finished --`."""

    def __init__(self, source):
        self._source = source

    def enter_shutdown_mode(self):
        ca.enter_shutdown_mode()
        self._source.stop()

    def __getattr__(self, name):
        return getattr(ca, name)


def main(argv=None):
    p = argparse.ArgumentParser(prog='dendros rosout',
                                description='Show the live /rosout log with DendROS colors.')
    p.add_argument('-c', '--config', action='append', default=[], metavar='CONFIG',
                   help='dendROS.yaml path, package directory or package name (repeatable; first wins)')
    p.add_argument('-p', '--print', dest='print_only', action='store_true',
                   help='print the colorized lines instead of opening the TUI')
    args = p.parse_args(argv)

    global_cfg = load_global_config()
    set_ignore_bold(global_cfg.get('ignore_bold', False))
    tc.set_mode(global_cfg.get('traceback_color', 'fancy'))
    ca.setup(enabled=False, color='node', interval=0)  # /rosout has no process deaths

    try:
        (color_map, tag_map, mode_map, style_map, keyword_map), defaults = select_configs(
            args.config, global_cfg)
    except ValueError as e:
        _err(str(e))
        return 1

    add_shared_colors(color_map, tag_map, style_map)
    source = RosoutSource(make_tagger(color_map, tag_map))
    try:
        source.start()
    except RuntimeError as e:
        _err(str(e))
        return 1

    colorize = make_colorizer(color_map, tag_map, mode_map, style_map, keyword_map, defaults)
    show_tag = defaults.get('show_group_tag', True)
    tag_style = defaults.get('tag_style', 'normal')
    param_alert = bool(global_cfg.get('param_change_alert', False))
    param_alert_style = global_cfg.get('param_change_alert_style', 'inline')
    if param_alert:
        pw.setup(color_map, tag_map, global_cfg.get('param_change_alert_scope', 'tracked'))

    use_tui = (not args.print_only and sys.stdin.isatty() and sys.stdout.isatty()
               and global_cfg.get('launch_mode', 'tui') == 'tui')
    try:
        if use_tui:
            try:
                from lib.launch_tui_run import run_tui
            except Exception as e:
                _err(f'TUI unavailable ({e}), printing instead')
                use_tui = False
        if use_tui:
            run_tui(source.lines(), colorize, _StopOnShutdown(source), pw,
                    param_alert, param_alert_style, color_map, tag_map, style_map,
                    tag_style, show_tag, global_cfg, launch_argv=['rosout'],
                    source_label='/rosout')
            return 0

        _err('listening on /rosout (Ctrl-C to stop)')
        try:
            for line in source.lines():
                colored, _, _ = colorize(line)
                sys.stdout.write(colored)
                if param_alert:
                    for notif in pw.drain(color_map, tag_map, style_map, tag_style, show_tag,
                                          param_alert_style):
                        sys.stdout.write(notif)
                sys.stdout.flush()
        except KeyboardInterrupt:
            pass
        except BrokenPipeError:
            try:
                sys.stdout = open(os.devnull, 'w')
            except OSError:
                pass
        return 0
    finally:
        source.shutdown()


if __name__ == '__main__':
    sys.exit(main())
