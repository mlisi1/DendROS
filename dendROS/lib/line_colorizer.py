"""The per-line colorization pipeline shared by `ros2 launch/run` (dendROS_pipe.py) and
`dendros log` (dendros_log.py): node identity, bidirectional logger-name discovery, color/tag
resolution, metadata stripping, traceback dispatch, keyword highlights.

make_colorizer() returns the `_colorize(line) -> (colored, node_name, logger_name)` closure.
The color/tag/style maps are mutated in place by logger-name discovery; `on_maps_changed` is
called after each such change (the pipe saves node_colors.yaml there, `dendros log` doesn't).
"""

import re

from lib.colors import make_dim, _resolve_color
from lib.colorizers import PREFIX_RE, LAUNCH_RE, _LOG_LEVELS, colorize_line, colorize_launch_msg, strip_log_metadata
from lib.config_loader import resolve_node, resolve_node_mode, resolve_node_style
from lib.keywords import build_keyword_highlights, resolve_node_keywords, apply_keyword_highlights
import lib.crash_alert as ca
import lib.traceback_color as tc

# Extracts the logger name from a ROS 2 log line tail (after the process prefix).
# Format after prefix: " [LEVEL] [timestamp] [logger_name]: message"
# The logger name is the ROS node name as registered in the graph (what ros2 node list shows).
_ANSI_RE   = re.compile(r'\033\[[0-9;]*m')
_LOGGER_RE = re.compile(
    r'^\s*(?:\033\[[0-9;]*m)*'
    r'\[(?:INFO|WARN(?:ING)?|ERROR|DEBUG|FATAL)\]'
    r'(?:\033\[[0-9;]*m)*'
    r'\s*\[\d[^\]]*\]'      # timestamp bracket
    r'\s*\[([^\]]+)\]\s*:'  # [logger_name]:
)


def base_defaults(global_cfg):
    """The display defaults from the global config; a package's `defaults:` overrides them."""
    return {
        'color_mode':           global_cfg.get('color_mode',           'tag_only'),
        'show_group_tag':       global_cfg.get('show_tag_launch',      True),
        'unmatched_color':      global_cfg.get('unmatched_color',      None),
        'tag_position':         global_cfg.get('tag_position',         'after'),
        'colorize_launch_msgs': global_cfg.get('colorize_launch_msgs', True),
        'unmatched_tag':        global_cfg.get('unmatched_tag',        None),
        'dim_unmatched':        global_cfg.get('dim_unmatched',        False),
        'tag_style':            global_cfg.get('tag_style',            'normal'),
        'show_timestamp':       global_cfg.get('show_timestamp',       True),
        'show_logger_name':     global_cfg.get('show_logger_name',     True),
    }


def make_colorizer(color_map, tag_map, mode_map, style_map, keyword_map, defaults,
                   on_maps_changed=None):
    """Build the `_colorize(line)` closure over these maps and resolved `defaults`."""
    if on_maps_changed is None:
        def on_maps_changed():
            pass
    show_tag             = defaults.get('show_group_tag',       True)
    color_mode           = defaults.get('color_mode',           'tag_only')
    tag_position         = defaults.get('tag_position',         'after')
    tag_style            = defaults.get('tag_style',            'normal')
    colorize_launch_msgs = defaults.get('colorize_launch_msgs', True)
    show_timestamp       = defaults.get('show_timestamp',       True)
    show_logger_name     = defaults.get('show_logger_name',     True)
    unmatched_tag        = defaults.get('unmatched_tag') or None
    raw_unmatched        = defaults.get('unmatched_color') or None
    if not raw_unmatched and defaults.get('dim_unmatched', False):
        raw_unmatched = '2'
    unmatched_color = _resolve_color(str(raw_unmatched)) if raw_unmatched else None

    def _colorize(line):
        """Apply full colorization pipeline to one line; return (colored_line, node_name,
        logger_name). node_name/logger_name are the launch process tag / ROS graph logger
        name discovered for this line (both None when neither pattern matches at all) —
        both are captured from the RAW pre-colorization line, so they're authoritative
        regardless of tag_position/show_tag/show_timestamp/show_logger_name (unlike trying
        to reverse-parse them back out of the final colorized+badged text, which is
        ambiguous — e.g. tag_position: before puts the badge in the same leading-bracket
        position a process tag would otherwise occupy). Consumed by the TUI's `\\` console
        (lib/launch_tui_console.py) to filter by node identity without any such guessing."""
        node_name = None
        logger_name = None
        m = PREFIX_RE.match(line)
        if m and m.group(1) not in _LOG_LEVELS:
            node_name = m.group(1)
            code, label = resolve_node(node_name, color_map, tag_map)

            rest = line[m.end():]
            content = rest[1:] if rest.startswith(' ') else rest

            # Bidirectional logger-name discovery.
            # ROS 2 format: "[LEVEL] [timestamp] [logger_name]: msg"
            # logger_name is the ROS node name registered in the graph (what
            # ros2 node list shows). It can differ from node_name (the launch
            # process name) when a node hard-codes its own name in C++ — e.g.
            # slam_toolbox launched as slam_node still logs as slam_toolbox.
            lm = _LOGGER_RE.match(rest)
            logger_name = lm.group(1) if lm else None

            if code is not None:
                # Forward: process name in config → add ROS node name to map.
                # Also propagate tag when the logger is already coloured (e.g. from
                # a previous launch) but lacks a tag because it was discovered before
                # the config had labels.
                if logger_name and logger_name != node_name:
                    if logger_name not in color_map:
                        color_map[logger_name] = code
                        if node_name in tag_map:
                            tag_map[logger_name] = tag_map[node_name]
                        if node_name in style_map:
                            style_map[logger_name] = style_map[node_name]
                        on_maps_changed()
                    elif not tag_map.get(logger_name) and tag_map.get(node_name):
                        tag_map[logger_name] = tag_map[node_name]
                        on_maps_changed()
            elif logger_name:
                # Reverse: ROS node name in config → use its color for the process name
                logger_code, logger_label = resolve_node(logger_name, color_map, tag_map)
                if logger_code is not None:
                    code, label = logger_code, logger_label
                    if node_name not in color_map:
                        color_map[node_name] = logger_code
                        if logger_name in tag_map:
                            tag_map[node_name] = tag_map[logger_name]
                        if logger_name in style_map:
                            style_map[node_name] = style_map[logger_name]
                        on_maps_changed()
                    elif not tag_map.get(node_name) and logger_label:
                        tag_map[node_name] = logger_label
                        on_maps_changed()

            if code is None and unmatched_color:
                code, label = str(unmatched_color), unmatched_tag

            if not show_timestamp or not show_logger_name:
                line = strip_log_metadata(line, m.end(), show_timestamp, show_logger_name)
                rest = line[m.end():]
                content = rest[1:] if rest.startswith(' ') else rest

            if (tc._traceback_color != 'off' and
                    (tc._in_traceback or tc._TB_START_RE.match(content) or tc._TB_DURING_RE.match(content))):
                ca.mark_traceback(node_name)
                dim = make_dim(code) if code else '2'
                tb_prefix = f'\033[{dim}m{m.group(0)}\033[0m '
                return tc.colorize_traceback(content, tb_prefix), node_name, logger_name

            if code:
                effective_mode  = resolve_node_mode(node_name, mode_map) or color_mode
                effective_style = resolve_node_style(node_name, style_map) or tag_style
                colored = colorize_line(line, code, label, show_tag, effective_mode, tag_position, effective_style)
                node_kws = resolve_node_keywords(node_name, keyword_map)
                pkg_kws  = build_keyword_highlights(defaults.get('highlight') or defaults.get('highlights') or [], code)
                all_kws  = node_kws + pkg_kws
                colored = apply_keyword_highlights(colored, all_kws) if all_kws else colored
                return colored, node_name, logger_name
            return line, node_name, logger_name
        elif colorize_launch_msgs:
            # RCUTILS_COLORIZED_OUTPUT=1 (set by dendROS.sh) causes rcutils to embed
            # ANSI codes in the level bracket even when output is piped.  Strip them
            # before matching so LAUNCH_RE (which expects a literal '[INFO]') works.
            bare = _ANSI_RE.sub('', line) if '\033' in line else line
            lm = LAUNCH_RE.match(bare)
            if lm:
                node_name = lm.group(3)
                code, _ = resolve_node(node_name, color_map, tag_map)
                if code is None and unmatched_color:
                    code = str(unmatched_color)
                if code:
                    launch_colored = colorize_launch_msg(bare, code, color_mode)
                    node_kws = resolve_node_keywords(node_name, keyword_map)
                    pkg_kws  = build_keyword_highlights(defaults.get('highlight') or defaults.get('highlights') or [], code)
                    all_kws  = node_kws + pkg_kws
                    launch_colored = apply_keyword_highlights(launch_colored, all_kws) if all_kws else launch_colored
                    return launch_colored, node_name, logger_name
                # falls through: node_name stays set (this line is still identifiable)
                # even though no color was resolved for it
        return tc.colorize_traceback(line), node_name, logger_name

    return _colorize
