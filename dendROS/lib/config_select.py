"""`-c CONFIG` handling shared by `dendros log` and `dendros rosout`: neither knows which
package produced the output, so the user names the config(s), or every installed one is used.
"""

import os
import sys

from lib.colors import DENDROS_TAG
from lib.config_loader import load_config, merge_color_maps
from lib.discovery import find_config, scan_configs
from lib.global_config import get_node_colors_path
from lib.line_colorizer import base_defaults


def _warn(msg):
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
            _warn(f'config error ({path}): {e}')
            continue
        if first:
            maps = (color, tag, mode, style, kw)
            defaults = {**defaults, **pkg_defaults}
            first = False
        else:
            maps = merge_color_maps(*maps, [(color, tag, mode, style, kw)])
    return maps, defaults


def select_configs(config_args, global_cfg):
    """`-c` values (possibly none) -> (maps 5-tuple, defaults). Raises ValueError with the
    message to show: an explicit -c that can't be found or read is an error; without -c every
    config on AMENT_PREFIX_PATH is merged and a broken one is only warned about."""
    if config_args:
        paths = []
        for arg in config_args:
            cfg_path = resolve_config_arg(arg)
            if cfg_path is None:
                raise ValueError(f'config not found: {arg} (a dendROS.yaml, a package directory '
                                 f'or an installed package)')
            paths.append(cfg_path)
    else:
        paths = scan_configs()
    return load_configs(paths, global_cfg, strict=bool(config_args))


def add_shared_colors(color_map, tag_map, style_map, path=None):
    """Fill in names the configs don't cover from node_colors.yaml, which the last
    `ros2 launch` through DendROS wrote: besides its configs' nodes, it holds the ROS node
    names it linked to them from the output (`[slam_node-2] ... [slam_toolbox]:` gives
    slam_toolbox slam_node's color). /rosout and bags only carry the ROS node name, so a
    config that lists executable names still colors them after one launch. Configs win;
    returns how many names were added."""
    try:
        import yaml
        with open(path or get_node_colors_path()) as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        return 0
    added = 0
    for name, code in (data.get('color_map') or {}).items():
        if name in color_map or not code:
            continue
        color_map[name] = str(code)
        if (data.get('tag_map') or {}).get(name):
            tag_map[name] = data['tag_map'][name]
        if (data.get('style_map') or {}).get(name):
            style_map[name] = data['style_map'][name]
        added += 1
    return added
