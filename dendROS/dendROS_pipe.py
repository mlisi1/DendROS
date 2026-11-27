#!/usr/bin/env python3
"""DendROS colorizer pipe — reads ros2 output from stdin and colorizes by node group."""

import os
import sys
import time

try:
    import termios as _termios
    _OPOST = getattr(_termios, 'OPOST', 1)
except ImportError:
    _termios = None
    _OPOST = 1

try:
    import yaml
except ImportError:
    for line in sys.stdin:
        sys.stdout.write(line)
        sys.stdout.flush()
    sys.exit(0)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.colors import DENDROS_TAG, set_ignore_bold
from lib.config_loader import load_config, merge_color_maps, resolve_node
from lib.line_colorizer import base_defaults, make_colorizer
from lib.discovery import (
    extract_package_name, extract_launch_file, find_config,
    find_launch_file, extract_included_packages,
)
from lib.global_config import load_global_config, get_node_colors_path, is_disable_flag_set
import lib.crash_alert as ca
import lib.traceback_color as tc
import lib.param_watcher as pw

_DEBUG = os.environ.get('DENDROS_DEBUG', '') not in ('', '0')

def _dbg(msg):
    print(f'{DENDROS_TAG} {msg}', file=sys.stderr, flush=True)


def _save_node_colors(color_map, tag_map, style_map):
    """Write color/tag/style maps to the shared node_colors file for cross-terminal use.

    Always overwrites the file with the current in-memory maps so stale entries
    from a previous launch's config never survive into the current run.
    """
    import tempfile
    path = get_node_colors_path()
    cfg_dir = os.path.dirname(path)

    data = {
        'color_map': dict(color_map),
        'tag_map':   dict(tag_map),
        'style_map': dict(style_map),
    }

    try:
        os.makedirs(cfg_dir, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=cfg_dir, suffix='.tmp')
        with os.fdopen(fd, 'w') as f:
            yaml.dump(data, f, default_flow_style=False)
        os.replace(tmp, path)
    except Exception:
        pass


def main():
    global _DEBUG
    argv = sys.argv[1:]

    global_cfg = load_global_config()
    if global_cfg.get('debug', False):
        _DEBUG = True

    set_ignore_bold(global_cfg.get('ignore_bold', False))
    tc.set_mode(global_cfg.get('traceback_color', 'fancy'))

    try:
        interval = float(global_cfg.get('crash_alert_interval', 30))
    except (TypeError, ValueError):
        interval = 30.0
    ca.setup(
        enabled=bool(global_cfg.get('crash_alert', False)),
        color=global_cfg.get('crash_alert_color', 'node'),
        interval=interval,
    )

    pkg_name    = extract_package_name(argv) if argv else None
    config_path = find_config(pkg_name) if pkg_name else None

    base = base_defaults(global_cfg)

    color_map, tag_map, mode_map, style_map, keyword_map, defaults = {}, {}, {}, {}, {}, base
    if config_path:
        try:
            color_map, tag_map, mode_map, style_map, keyword_map, pkg_defaults = load_config(config_path)
            defaults = {**base, **pkg_defaults}
        except Exception as e:
            print(f'{DENDROS_TAG} config error ({config_path}): {e}',
                  file=sys.stderr, flush=True)

    config_merge = global_cfg.get('config_merge', True)
    if config_merge and argv and argv[0] == 'launch':
        launch_file_name = extract_launch_file(argv)
        launch_file_path = find_launch_file(pkg_name, launch_file_name) if launch_file_name else None
        if launch_file_path:
            included_pkgs = extract_included_packages(launch_file_path)
            for inc_pkg in included_pkgs:
                if inc_pkg == pkg_name:
                    continue
                inc_config_path = find_config(inc_pkg)
                if not inc_config_path:
                    continue
                try:
                    inc_color, inc_tag, inc_mode, inc_style, inc_kw, _ = load_config(inc_config_path)
                    color_map, tag_map, mode_map, style_map, keyword_map = merge_color_maps(
                        color_map, tag_map, mode_map, style_map, keyword_map,
                        [(inc_color, inc_tag, inc_mode, inc_style, inc_kw)]
                    )
                    if _DEBUG:
                        _dbg(f'merged: {inc_pkg} ({inc_config_path})  +{len(inc_color)} node{"s" if len(inc_color) != 1 else ""}')
                except Exception as e:
                    print(f'{DENDROS_TAG} config error ({inc_config_path}): {e}',
                          file=sys.stderr, flush=True)

    if config_path:
        _save_node_colors(color_map, tag_map, style_map)

    param_alert         = bool(global_cfg.get('param_change_alert', False))
    param_alert_scope   = global_cfg.get('param_change_alert_scope', 'tracked')
    param_alert_style   = global_cfg.get('param_change_alert_style', 'inline')
    if param_alert:
        pw.setup(color_map, tag_map, param_alert_scope)

    show_tag             = defaults.get('show_group_tag',       True)
    color_mode           = defaults.get('color_mode',           'tag_only')
    tag_style            = defaults.get('tag_style',            'normal')
    raw_unmatched        = defaults.get('unmatched_color') or None
    if not raw_unmatched and defaults.get('dim_unmatched', False):
        raw_unmatched = '2'
    from lib.colors import _resolve_color
    unmatched_color = _resolve_color(str(raw_unmatched)) if raw_unmatched else None

    if _DEBUG:
        n_groups = len({v for v in color_map.values()})
        n_nodes  = len(color_map)
        unmatched_desc = unmatched_color if unmatched_color else 'passthrough'
        if config_path:
            _dbg(f'package=\033[1m{pkg_name}\033[0m  '
                 f'mode={color_mode}  show_tag={"on" if show_tag else "off"}  '
                 f'unmatched={unmatched_desc}  '
                 f'{n_groups} group{"s" if n_groups != 1 else ""}, {n_nodes} node{"s" if n_nodes != 1 else ""}')
            _dbg(f'config: {config_path}')
            by_group: dict = {}
            for node, code in color_map.items():
                label = tag_map.get(node, '')
                by_group.setdefault((code, label), []).append(node)
            for (code, label), nodes in by_group.items():
                badge = f' [{label}]' if label else ''
                _dbg(f'  \033[{code}m█\033[0m{badge}  {", ".join(nodes)}')
        else:
            _dbg(f'package=\033[1m{pkg_name}\033[0m  no dendROS.yaml found — passthrough mode')

    # teleop_twist_keyboard and similar nodes call tty.setraw() on the shared
    # terminal, which disables OPOST/ONLCR output processing.  In raw mode \n
    # only moves the cursor down (not back to col 0), so each help-text line
    # appears indented by the length of the previous one.
    #
    # Fix: check the ACTUAL terminal mode at emit-time (the mode toggles on
    # every keypress: setraw → read key → tcsetattr restore).  Only add \r
    # when raw mode is active; in cooked mode ONLCR already does this.
    # Never adding \r unconditionally avoids the double-\r (\r\r\n) that
    # cooked-mode terminals produce, which visually erases multi-line output
    # (e.g. tracebacks) by moving the cursor to col 0 mid-line.
    _stdout_tty = sys.stdout.isatty()
    _stdout_fd  = sys.stdout.fileno() if _stdout_tty else -1

    _disable_state = {'passthrough': False, 'last_check': 0.0}

    def _refresh_disabled_state():
        """Poll the system-wide disable flag at most once/sec (cheap stat, rate-limited)."""
        now = time.monotonic()
        if now - _disable_state['last_check'] < 1.0:
            return
        _disable_state['last_check'] = now
        _disable_state['passthrough'] = is_disable_flag_set()

    def _emit(text):
        if _stdout_tty and _termios is not None:
            try:
                if not (_termios.tcgetattr(_stdout_fd)[1] & _OPOST):
                    text = text.replace('\r\n', '\n').replace('\n', '\r\n')
            except Exception:
                pass
        sys.stdout.write(text)
        sys.stdout.flush()

    def _on_maps_changed():
        _save_node_colors(color_map, tag_map, style_map)

    _colorize = make_colorizer(color_map, tag_map, mode_map, style_map, keyword_map, defaults,
                               on_maps_changed=_on_maps_changed)

    def _iter_stdin(raw=None):
        """Yield lines from stdin, treating \\r, \\n, and \\r\\n as line terminators.

        Using the raw binary stream bypasses Python's internal readline buffer so
        \\r-terminated updates (e.g. teleop_twist_keyboard speed display) are
        yielded and passed through immediately, not held until the next \\n.

        `raw` defaults to sys.stdin.buffer.raw. TUI mode passes in a duplicate of the
        original stdin fd instead: curses.wrapper() reopens fd 0/1 against /dev/tty for
        keyboard/screen control (fd 0 here is the piped ros2 launch output, not the
        keyboard), so the reader must keep reading the launch output from a preserved fd
        rather than from sys.stdin, which after that swap points at the terminal instead.

        When Ctrl+C is pressed, SIGINT interrupts the blocking read() syscall and
        Python raises KeyboardInterrupt *inside the generator*.  A generator that
        propagates an unhandled exception is permanently exhausted — the caller's
        except-KeyboardInterrupt handler then has nothing left to drain.  Fix: catch
        the first interrupt and continue so node-shutdown tracebacks still appear.
        A second interrupt (or any I/O error) ends the generator immediately.

        (In TUI mode this KeyboardInterrupt handling never actually triggers here — SIGINT
        is only ever delivered to the main thread, and this generator is driven from a
        background reader thread there. See lib/launch_tui.py's module docstring.)
        """
        buf = b''
        if raw is None:
            raw = sys.stdin.buffer.raw
        _sigint_seen = False
        while True:
            try:
                data = raw.read(4096)
            except KeyboardInterrupt:
                if _sigint_seen:
                    if buf:
                        yield buf.decode('utf-8', errors='replace')
                    return
                _sigint_seen = True
                ca.enter_shutdown_mode()  # cascade deaths after Ctrl+C are expected
                continue  # drain shutdown tracebacks on first Ctrl+C
            except (OSError, IOError):
                break
            if not data:
                if buf:
                    yield buf.decode('utf-8', errors='replace')
                break
            buf += data
            while True:
                r = buf.find(b'\r')
                n = buf.find(b'\n')
                if n < 0 and r < 0:
                    break
                if n >= 0 and (r < 0 or n < r):
                    yield buf[:n+1].decode('utf-8', errors='replace')
                    buf = buf[n+1:]
                else:
                    end = r + 1
                    if end < len(buf) and buf[end] == 10:  # \r\n → single terminator
                        end += 1
                    yield buf[:end].decode('utf-8', errors='replace')
                    buf = buf[end:]

    launch_mode = global_cfg.get('launch_mode', 'tui')
    use_tui = bool(argv) and argv[0] == 'launch' and launch_mode == 'tui' and _stdout_tty

    tui_stdin_raw = None
    if use_tui:
        # curses needs the real controlling terminal for keyboard/screen I/O, but fd 0
        # here is the piped `ros2 launch` output, not the keyboard — reopening /dev/tty
        # onto fds 0/1 (what curses.wrapper() uses by default) would otherwise steal the
        # log stream out from under our own reader. Preserve a duplicate of the original
        # stdin fd first so the reader can keep consuming launch output from it directly.
        preserved_fd = None
        try:
            preserved_fd = os.dup(0)
            tty_fd = os.open('/dev/tty', os.O_RDWR)
            os.dup2(tty_fd, 0)
            os.dup2(tty_fd, 1)
            os.close(tty_fd)
            tui_stdin_raw = os.fdopen(preserved_fd, 'rb', buffering=0)
        except OSError as e:
            if preserved_fd is not None:
                try:
                    os.close(preserved_fd)
                except OSError:
                    pass
            if _DEBUG:
                _dbg(f'TUI unavailable, no controlling terminal ({e}), falling back to classic mode')
            use_tui = False

    stdin_lines = _iter_stdin(tui_stdin_raw)

    if use_tui:
        try:
            from lib.launch_tui_run import run_tui
        except Exception as e:
            _dbg(f'TUI unavailable ({e}), falling back to classic mode')
            use_tui = False

    if use_tui:
        try:
            run_tui(
                stdin_lines, _colorize, ca, pw,
                param_alert, param_alert_style,
                color_map, tag_map, style_map, tag_style, show_tag,
                global_cfg,
                launch_argv=argv,
            )
            return
        except Exception as e:
            # Always say so: a silent switch to classic output looks like the TUI was never on.
            _dbg(f'TUI crashed ({e}), falling back to classic output for the rest of this run')
            # stdin_lines is the same generator — classic loop below picks up where the TUI left off

    try:
        for line in stdin_lines:
            _refresh_disabled_state()
            if _disable_state['passthrough']:
                _emit(line)
                continue

            new_death = False

            if ca._crash_alert_enabled:
                dead_node, exit_code = ca.detect_death(line)
                if dead_node:
                    code, _ = resolve_node(dead_node, color_map, tag_map)
                    ca.record_death(dead_node, exit_code, code)
                    new_death = True
                else:
                    restarted = ca.detect_restart(line)
                    if restarted:
                        ca.handle_restart(restarted)

            colored, _, _ = _colorize(line)
            _emit(colored)

            if param_alert:
                for notif in pw.drain(color_map, tag_map, style_map, tag_style, show_tag,
                                      param_alert_style):
                    _emit(notif)

            if ca._crash_alert_enabled:
                if new_death:
                    ca.print_alert_banner()
                elif (ca._dead_nodes
                      and ca._crash_alert_interval > 0
                      and time.monotonic() - ca._last_alert_time >= ca._crash_alert_interval):
                    ca.print_alert_banner()
    except KeyboardInterrupt:
        try:
            for line in stdin_lines:  # same generator — continues from where interrupted
                if _disable_state['passthrough']:
                    _emit(line)
                else:
                    colored, _, _ = _colorize(line)
                    _emit(colored)
        except Exception:
            pass
    except BrokenPipeError:
        pass


if __name__ == '__main__':
    main()
